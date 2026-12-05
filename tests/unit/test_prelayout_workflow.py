"""Durable one-process workflow against a transport fixture with no VM or native authority."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest

from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_workflow import (
    Phase,
    PhaseReceipt,
    WorkflowJournal,
    WorkflowManifest,
    evaluate,
)


def manifest(tmp_path):
    leaf = ReportLeaf(path=tmp_path / "original.json", sha256="1" * 64)
    return WorkflowManifest(
        schema_version=1,
        campaign_id=str(uuid4()),
        candidate_id="point-fixture",
        definition=leaf,
        proposal=leaf,
        parent=leaf,
        measurement_profile=leaf,
        hypothesis=leaf,
        enrollment=leaf,
        provider_record_sha256="2" * 64,
        operation_ids={phase: str(uuid4()) for phase in Phase},
    )


class Fixture:
    def __init__(self, config):
        self.config = config
        self.spent = []
        self.ready = {}
        self.verified = []
        self.stop = None
        self.screen = ()
        self.block = None
        self.entered = Event()
        self.release = Event()

    def lookup(self, phase, prior):
        return self.ready.get(phase)

    def execute_once(self, phase, prior):
        assert phase not in self.spent
        self.spent.append(phase)
        receipt = PhaseReceipt(
            phase=phase,
            operation_id=self.config.operation_ids[phase],
            parents=tuple(v.evidence.sha256 for v in prior),
            evidence=self.config.definition,
            status="SUCCEEDED",
        )
        if phase == self.block:
            self.entered.set()
            assert self.release.wait(15)
        if phase == self.stop:
            self.ready[phase] = receipt
            raise OSError("original response lost")
        self.ready[phase] = receipt
        return receipt

    def verify(self, receipt, prior):
        assert receipt == self.ready[receipt.phase]
        self.verified.append(receipt.phase)

    def dc_screen(self):
        return self.screen

    def result(self, screened):
        return {"metrics": {"vout": 0.5}, "source": "test fixture"}


def run(config, root, driver):
    return evaluate(
        config, WorkflowJournal(root / "journal.sqlite", config), driver, driver, execute=True
    )


def test_complete_then_reopen_reuses_original_snapshot(tmp_path):
    cfg = manifest(tmp_path)
    fixture = Fixture(cfg)
    result = run(cfg, tmp_path, fixture)
    assert result["status"] == "COMPLETE" and fixture.spent == list(Phase)
    cached = run(cfg, tmp_path, fixture)
    assert cached["cache_hit"] and cached["snapshot_sha256"] == result["snapshot_sha256"]
    got = evaluate(
        cfg,
        WorkflowJournal(tmp_path / "journal.sqlite", cfg),
        fixture,
        fixture,
        execute=True,
        if_snapshot=result["snapshot_sha256"],
    )
    assert got["status"] == "UNCHANGED" and fixture.spent == list(Phase)


def test_lost_response_after_native_claim_is_only_read(tmp_path):
    cfg = manifest(tmp_path)
    fixture = Fixture(cfg)
    fixture.stop = Phase.DC
    with pytest.raises(OSError, match="response lost"):
        run(cfg, tmp_path, fixture)
    original = fixture.ready.pop(Phase.DC)
    assert run(cfg, tmp_path, fixture)["status"] == "UNKNOWN"
    fixture.ready[Phase.DC] = original
    assert run(cfg, tmp_path, fixture)["status"] == "COMPLETE"
    assert fixture.spent == list(Phase)


def test_dc_screen_stops_before_ac(tmp_path):
    cfg = manifest(tmp_path)
    fixture = Fixture(cfg)
    fixture.screen = ("power",)
    result = run(cfg, tmp_path, fixture)
    assert result["status"] == "DC_REJECTED" and fixture.spent == list(Phase)[:-1]


def test_mutex_claims_one_writer(tmp_path):
    cfg = manifest(tmp_path)
    first = Fixture(cfg)
    second = Fixture(cfg)
    first.block = Phase.COPY
    with ThreadPoolExecutor(max_workers=1) as t:
        started = t.submit(run, cfg, tmp_path, first)
        try:
            assert first.entered.wait(10)
            assert run(cfg, tmp_path, second)["status"] == "UNKNOWN" and not second.spent
        finally:
            first.release.set()
        assert started.result()["status"] == "COMPLETE"


def test_other_manifest_or_terminal_receipt_refused(tmp_path):
    cfg = manifest(tmp_path)
    fixture = Fixture(cfg)
    got = PhaseReceipt(
        phase=Phase.COPY, operation_id=cfg.operation_ids[Phase.COPY], status="FAILED", parents=()
    )
    fixture.ready[Phase.COPY] = got
    assert run(cfg, tmp_path, fixture)["status"] == "FAILED"
    fixture.ready.clear()
    assert run(cfg, tmp_path, fixture)["status"] == "FAILED" and not fixture.spent
    with pytest.raises(ValueError, match="different manifest"):
        run(cfg.model_copy(update={"deadline_seconds": 7}), tmp_path, fixture)
