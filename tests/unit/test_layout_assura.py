"""Fictional registrations and captured subprocess requests. Never dispatch a tool."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from pydantic import ValidationError

from cadence_mcp_bridge import layout_assura as adapter
from cadence_mcp_bridge.layout_assura import (
    AssuraJob,
    AssuraRunner,
    CheckResult,
    Custody,
    Extent,
    Marker,
    PinnedFile,
)
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_verification import LayoutCheckRequest, LayoutReportContext

_EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples" / "layout" / "reports"


def _pin(root: Path, name: str) -> PinnedFile:
    path = root / name
    raw = f"fictional asset {name}".encode()
    path.write_bytes(raw)
    return PinnedFile(path, hashlib.sha256(raw).hexdigest())


class Rig:
    def __init__(
        self,
        root: Path,
        patch: pytest.MonkeyPatch,
        kind: Literal["drc", "lvs"] = "drc",
    ) -> None:
        root = root.resolve()
        example = _EXAMPLES / f"synthetic-assura-{kind}.json"
        ctx = LayoutReportContext.model_validate_json(example.read_bytes())
        deck = _pin(root, "mock-deck")
        options = _pin(root, "mock-options")
        profile = ctx.profile.model_copy(
            update={"deck_sha256": deck.sha256, "options_sha256": options.sha256}
        )
        self.request = ctx.request.model_copy(update={"expected_profile_sha256": profile.sha256})
        self.job = AssuraJob(
            root=root,
            profile=profile,
            engine=_pin(root, "assura"),
            run_file=_pin(root, "fake.rsf"),
            deck=deck.path,
            options=options.path,
            exporter=_pin(root, "assura-export"),
            observe=lambda: self.live,
        )
        self.live = Custody(
            binding=self.request.binding,
            layout_sha256=self.request.expected_layout_sha256,
            profile=profile,
            hard_quota_bytes=8192,
            used_bytes=0,
            extents=(
                Extent(object_id="right", layer="MockA", box=(20, 10, 24, 20)),
                Extent(object_id="left", layer="MockA", box=(-5, 10, 10, 20)),
                Extent(object_id="left", layer="MockA", box=(7, 6, 10, 12)),
                Extent(object_id="other", layer="MockB", box=(9, 9, 22, 20)),
                Extent(object_id="distant", layer="MockA", box=(29, 10, 49, 20)),
            ),
        )
        self.summary: dict[str, Any] = {
            "request": self.request.model_dump(mode="json"),
            "layout_top": profile.layout_top,
            "schematic_top": profile.schematic.top if profile.schematic else None,
            "dbu_per_um": profile.dbu_per_um,
            "complete": True,
            "truncated": False,
            "waived": 0,
            "verdict": "CLEAN" if kind == "drc" else "MATCH",
            "counts": [0, 0, 0, 0],
            "markers": [],
            "mismatched_nets": [],
            "mismatched_devices": [],
            "mismatched_pins": [],
        }
        self.calls: list[bool] = []
        self.raw: bytes | None = None
        self.failure = ""
        patch.setattr(adapter, "_dispatch", self.dispatch)

    @contextmanager
    def admit(
        self, request: LayoutCheckRequest, deadline: float, budget: int
    ) -> Iterator[AssuraJob]:
        assert request == self.request and deadline > 0 and budget > 0
        yield self.job

    def dispatch(self, job: AssuraJob, cwd: Path, deadline: float, *, export: bool) -> None:
        assert job == self.job and cwd == self.job.root / self.request.operation_id
        assert deadline > 0
        self.calls.append(export)
        if self.failure == "timeout":
            raise subprocess.TimeoutExpired("private", 1)
        if self.failure == "failure":
            raise RuntimeError("private")
        if self.failure == "deck_changed":
            self.job.deck.write_bytes(b"changed")
        if self.failure == "layout_changed":
            self.live = self.live.model_copy(update={"layout_sha256": "3" * 64})
        if self.failure == "inventory_changed":
            self.live = self.live.model_copy(update={"extents": ()})
        if self.failure == "over_budget":
            self.live = self.live.model_copy(update={"used_bytes": 8193})
        if export or self.failure == "premature_export":
            raw = self.raw if self.raw is not None else json.dumps(self.summary).encode()
            (cwd / "summary.json").write_bytes(raw)
            self.live = self.live.model_copy(update={"used_bytes": len(raw)})

    def run(self, seconds: int = 10, budget: int = 8192) -> CheckResult:
        return AssuraRunner(self.admit).run(
            self.request, timeout_seconds=seconds, disk_bytes=budget
        )


@pytest.mark.parametrize("kind", ["drc", "lvs"])
def test_complete_zero_only_and_exclusive_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: Literal["drc", "lvs"]
) -> None:
    rig = Rig(tmp_path, monkeypatch, kind)
    result = rig.run()
    assert result.count == 0
    assert result.request == rig.request and result.profile == rig.job.profile
    assert result.report_sha256 == hashlib.sha256(json.dumps(rig.summary).encode()).hexdigest()
    rig.live = rig.live.model_copy(update={"used_bytes": 0})
    with pytest.raises(LayoutRejected):
        rig.run()
    assert rig.calls == [False, True]


def test_markers_use_layer_touch_and_reopened_identities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path, monkeypatch)
    rig.summary.update(
        verdict="VIOLATIONS",
        counts=[2, 0, 0, 0],
        markers=[
            {"rule_id": "Mock.Space", "layer": "MockA", "box": [10, 10, 20, 20]},
            {"rule_id": "Mock.Other", "layer": "MockA", "box": [-4, 25, 0, 26]},
        ],
    )
    result = rig.run()
    assert result.count == 2
    assert result.markers[0] == Marker(
        rule_id="Mock.Space", layer="MockA", box=(10, 10, 20, 20), object_ids=("left", "right")
    )
    assert result.markers[1].object_ids == ()


def test_lvs_all_name_groups(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = Rig(tmp_path, monkeypatch, "lvs")
    rig.summary.update(
        verdict="MISMATCH",
        counts=[0, 1, 1, 1],
        mismatched_nets=["MockNet"],
        mismatched_devices=["MockDevice"],
        mismatched_pins=["MockPin"],
    )
    result = rig.run()
    assert result.count == 3
    assert result.mismatched_pins == ("MockPin",)
    assert result.mismatched_devices == ("MockDevice",)
    assert result.mismatched_nets == ("MockNet",)
    with pytest.raises(ValidationError, match="missing_result_inventory"):
        CheckResult.model_validate(result.model_dump(exclude={"mismatched_pins"}))
    for changes in (
        {"mismatched_pins": ("MockPin", "MockPin")},
        {"report_sha256": "0" * 64},
        {"profile": result.profile.model_copy(update={"deck_sha256": "1" * 64})},
        {"command": "denied"},
    ):
        with pytest.raises(ValidationError):
            CheckResult.model_validate({**result.model_dump(), **changes})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("complete", False),
        ("complete", 1),
        ("truncated", True),
        ("waived", 1),
        ("counts", [1, 0, 0, 0]),
        ("counts", [0, 0, 0]),
        ("request", {}),
        ("layout_top", "Different"),
        ("schematic_top", "Different"),
        ("dbu_per_um", 17),
        ("verdict", "MATCH"),
        ("verdict", "VIOLATIONS"),
        ("mismatched_pins", ["private/path"]),
        ("log", "private"),
    ],
)
def test_partial_or_wrong_report_never_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, value: object
) -> None:
    rig = Rig(tmp_path, monkeypatch)
    rig.summary[key] = value
    with pytest.raises(LayoutRejected, match="^assura_unverified$"):
        rig.run()


@pytest.mark.parametrize("bad", ["duplicate", "wrong_id", "offline", "unbound", "missing"])
def test_reject_sidecar_stale_and_ambiguous(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    rig = Rig(tmp_path, monkeypatch)
    if bad == "duplicate":
        rig.raw = b'{"complete":false,' + json.dumps(rig.summary).encode()[1:]
    if bad == "wrong_id":
        rig.summary["request"]["operation_id"] = "12345678-1234-4123-a123-000000000001"
    if bad == "offline":
        rig.raw = (_EXAMPLES / "synthetic-assura-drc.json").read_bytes()
    if bad == "unbound":
        rig.summary.update(
            verdict="VIOLATIONS",
            counts=[1, 0, 0, 0],
            markers=[{"rule_id": "A", "box": [1, 2, 3, 4], "layer": "MockA", "object_ids": []}],
        )
    if bad == "missing":
        del rig.summary["mismatched_pins"]
    with pytest.raises(LayoutRejected):
        rig.run()


@pytest.mark.parametrize("asset", ["engine", "run_file", "exporter", "deck", "options"])
def test_assets_pinned_before_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asset: str
) -> None:
    rig = Rig(tmp_path, monkeypatch)
    pin = getattr(rig.job, asset)
    path = pin.path if isinstance(pin, PinnedFile) else pin
    path.write_bytes(b"changed")
    with pytest.raises(LayoutRejected):
        rig.run()
    assert not rig.calls


@pytest.mark.parametrize(
    "failure",
    [
        "timeout",
        "failure",
        "deck_changed",
        "layout_changed",
        "inventory_changed",
        "over_budget",
        "premature_export",
    ],
)
def test_failures_stop_before_export_and_keep_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    rig = Rig(tmp_path, monkeypatch)
    rig.failure = failure
    reason = "assura_timeout" if failure == "timeout" else "assura_unverified"
    with pytest.raises(LayoutRejected, match=f"^{reason}$"):
        rig.run()
    assert rig.calls == [False]
    assert (tmp_path / rig.request.operation_id).is_dir()


def test_budget_and_binding_checks_precede_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = Rig(tmp_path, monkeypatch)
    for seconds, budget in ((0, 8192), (1, 0), (1, 8191)):
        with pytest.raises(LayoutRejected):
            rig.run(seconds, budget)
    baseline = rig.live
    for field, value in (
        ("layout_sha256", "5" * 64),
        ("binding", rig.request.binding.model_copy(update={"revision_id": "other"})),
        ("profile", rig.job.profile.model_copy(update={"options_sha256": "4" * 64})),
    ):
        rig.live = baseline.model_copy(update={field: value})
        with pytest.raises(LayoutRejected):
            rig.run()
    assert not rig.calls


def test_exact_program_and_timeout_without_starting_processes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispatch = adapter._dispatch
    rig = Rig(tmp_path, monkeypatch)
    called: list[list[Path]] = []
    killed: list[int] = []

    class FakeProcess:
        pid = 88
        returncode = None

        def __init__(self, args: list[Path], **kwargs: Any) -> None:
            called.append(args)
            assert kwargs["cwd"] == tmp_path
            assert kwargs["start_new_session"] and not kwargs.get("shell")
            assert kwargs["stdin"] == kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL

        def wait(self, timeout: float) -> int:
            if len(called) == 2 and not killed:
                raise subprocess.TimeoutExpired("fake", timeout)
            return 0

    monkeypatch.setattr(subprocess, "Popen", FakeProcess)
    fake_os = SimpleNamespace(name="posix", killpg=lambda pid, sig: killed.append(pid))
    monkeypatch.setattr(adapter, "os", fake_os)
    monkeypatch.setattr(adapter, "signal", SimpleNamespace(SIGKILL=9))
    end = time.monotonic() + 20
    dispatch(rig.job, tmp_path, end, export=False)
    with pytest.raises(subprocess.TimeoutExpired):
        dispatch(rig.job, tmp_path, end, export=True)
    assert called == [[rig.job.engine.path, rig.job.run_file.path], [rig.job.exporter.path]]
    assert killed == [88]
