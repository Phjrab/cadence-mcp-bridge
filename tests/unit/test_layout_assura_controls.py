"""Two invented report roles. No native process, license check or vendor grammar."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest

from cadence_mcp_bridge.layout_assura import Extent, Marker
from cadence_mcp_bridge.layout_assura_controls import (
    Capture,
    CaptureSeal,
    ControlSeries,
    JournalEntry,
    Reopened,
    ReplayPlan,
    UnreadablePair,
    check_reference,
    compare_controls,
)
from cadence_mcp_bridge.layout_owned import Layout, Rect, apply_edits, segments
from cadence_mcp_bridge.layout_owned import Path as Wire
from cadence_mcp_bridge.layout_repair import Approval, Control
from cadence_mcp_bridge.layout_repair_fixture import compare, drc, sample
from cadence_mcp_bridge.layout_verification import LayoutCheckRequest
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import canonical_digest


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(data: object) -> bytes:
    return json.dumps(data, sort_keys=True).encode("ascii")


def _case(name: str, expected: Control) -> Approval:
    grant = sample(faults=frozenset() if name == "clean" else frozenset({name}))
    return Approval.model_validate(
        {**grant.model_dump(), "grant_id": name, "workspace_id": name, "control": expected}
    )


def series() -> ControlSeries:
    return ControlSeries(
        clean=_case("clean", Control(kind="clean")),
        spacing=_case(
            "spacing",
            Control(
                kind="violation",
                marker=Marker(
                    rule_id="TOY.SPACE",
                    layer="Track",
                    box=(48, 18, 52, 19),
                    object_ids=("lead", "spur"),
                ),
            ),
        ),
        disconnected=_case("open", Control(kind="disconnected", nets=("A",), devices=("Q2",))),
        operations=(str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())),
        campaign_sha256="9" * 64,
        installation_sha256="8" * 64,
        reference_sha256="6" * 64,
    )


def _capture(plan: ControlSeries, step: int, previous: str | None) -> Capture:
    case = plan.cases[(0, 0, 1, 2, 2)[step]]
    profile = case.lvs if step in (1, 4) else case.drc
    layout = apply_edits(Layout(), case.placement, case.catalog, repair=False)
    request = LayoutCheckRequest(
        binding=RevisionBinding(
            design_id=case.design_id,
            workspace_id=case.workspace_id,
            revision_id="r0001",
            parent_revision_id="source",
            parent_revision_sha256=case.source_sha256,
            source_baseline_sha256=case.source_sha256,
        ),
        kind=profile.kind,
        operation_id=plan.operations[step],
        expected_layout_sha256=canonical_digest(layout),
        expected_profile_sha256=profile.sha256,
    )
    extents = tuple(
        Extent(object_id=obj.object_id, layer=obj.layer, box=box)
        for obj in layout.objects
        if isinstance(obj, Wire | Rect)
        for box in segments(obj)
    )
    markers = [m.model_dump(exclude={"object_ids"}) for m in drc(layout)]
    nets, devices, pins = compare(layout) if profile.kind == "lvs" else ((), (), ())
    fields = dict(
        markers=markers,
        mismatched_nets=nets,
        mismatched_devices=devices,
        mismatched_pins=pins,
    )
    counts = [len(group) for group in (markers, nets, devices, pins)]
    verdict = (
        ("MATCH" if not any(counts) else "MISMATCH")
        if profile.schematic
        else ("CLEAN" if not any(counts) else "VIOLATIONS")
    )
    info = dict(
        counts=counts,
        complete=True,
        truncated=False,
        waived=0,
        verdict=verdict,
        layout_top=profile.layout_top,
        schematic_top=profile.schematic.top if profile.schematic else None,
        dbu_per_um=profile.dbu_per_um,
    )
    detail = _json(["fictional-detail", request.operation_id, fields])
    totals = _json(["fictional-counts", request.operation_id, info])
    reference = _json(dict(request=request.model_dump(), **fields, **info))
    seal = CaptureSeal(
        series_sha256=canonical_digest(plan),
        prior_capture_sha256=previous,
        receipt_sha256=_hash(request.operation_id.encode()),
        request=request,
        installation_sha256=plan.installation_sha256,
        reference_sha256=plan.reference_sha256,
        roles=("cls", "csm") if profile.schematic else ("err", "sum"),
        detail_sha256=_hash(detail),
        totals_sha256=_hash(totals),
        reference_reading_sha256=_hash(reference),
        extents=extents,
    )
    return Capture(seal, detail, totals, reference)


class Store:
    def __init__(self, plan: ControlSeries):
        self.plan = plan
        self.rows: dict[str, Capture] = {}
        self.pins: dict[str, str] = {}
        self.entries: dict[str, JournalEntry] = {}
        previous = None
        for step, operation in enumerate(plan.operations):
            pair = _capture(plan, step, previous)
            self.rows[operation] = pair
            previous = self.pins[operation] = canonical_digest(pair.seal)
            self.entries[operation] = JournalEntry(
                operation_id=operation,
                receipt_sha256=pair.seal.receipt_sha256,
                capture_sha256=previous,
                completed=True,
                used_bytes=sum(map(len, (pair.detail, pair.totals, pair.reference))),
                hard_quota_bytes=plan.clean.check_bytes // 2,
                reopened_sha256=canonical_digest(
                    Reopened(
                        layout_sha256=pair.seal.request.expected_layout_sha256,
                        extents=pair.seal.extents,
                    )
                ),
            )
        self.commit_reader("7" * 64)

    def commit_reader(self, digest: str) -> None:
        self.replay = canonical_digest(
            ReplayPlan(
                series_sha256=canonical_digest(self.plan),
                captures=tuple(self.pins.values()),
                candidate_sha256=digest,
            )
        )

    def read(self, operation_id: str) -> Capture:
        return self.rows[operation_id]

    def completion(self, operation_id: str) -> JournalEntry:
        return self.entries[operation_id].model_copy(
            update={"capture_sha256": self.pins[operation_id]}
        )

    def replay_pin(self) -> str:
        return self.replay

    def series_pin(self) -> str:
        return canonical_digest(self.plan)


class Decoder:
    def __init__(self) -> None:
        self.good = self.refused = 0

    def pin(self) -> str:
        return "7" * 64

    def decode(self, request: LayoutCheckRequest, detail: bytes, totals: bytes) -> bytes:
        try:
            left, op, fields = json.loads(detail)
            right, job, info = json.loads(totals)
            if (
                left != "fictional-detail"
                or right != "fictional-counts"
                or op != job
                or op != request.operation_id
            ):
                raise ValueError
        except ValueError:
            self.refused += 1
            raise UnreadablePair from None
        self.good += 1
        return _json(dict(request=request.model_dump(), **fields, **info))


def test_blind_prefix_and_complete_comparison_never_authorize() -> None:
    plan = series()
    archive = Store(plan)
    original = dict(archive.rows)
    archive.replay = ""
    for count in range(1, 6):
        report = check_reference(plan, archive, count)
        assert report.coverage == ("REFERENCE_ONLY" if count == 5 else "PARTIAL")
        assert not report.admission and not report.signoff
        assert report.candidate_sha256 is None and not report.readings_sha256
    with pytest.raises(ValueError):
        compare_controls(plan, archive, Decoder())
    archive.commit_reader("7" * 64)
    reader = Decoder()
    report = compare_controls(plan, archive, reader)
    assert (reader.good, reader.refused) == (5, 31)
    assert not report.admission and not report.signoff
    assert report.coverage == "FIVE_PAIRS_AGREE"
    assert len(report.capture_sha256) == len(report.readings_sha256) == 5
    assert report.scope == "SYNTHETIC" and "fictional-" not in report.model_dump_json()
    assert archive.rows == original


@pytest.mark.parametrize(
    "problem",
    [
        "detail",
        "totals",
        "reference",
        "missing",
        "seal",
        "other_revision",
        "stale_profile",
        "wrong_role",
        "wrong_install",
        "out_of_order",
        "extent_drift",
        "unmatched",
        "replayed_pair",
        "drift",
        "receipt",
    ],
)
def test_wrong_capture_never_counts(problem: str) -> None:
    plan = series()
    archive = Store(plan)
    op = plan.operations[-1]
    row = archive.rows[op]
    seal = row.seal
    changes: dict[str, Any] = {}
    if problem == "detail":
        row = replace(row, detail=b"stale")
    if problem == "totals":
        row = replace(row, totals=b"stale")
    if problem == "reference":
        row = replace(row, reference=b"stale")
    if problem == "missing":
        del archive.pins[op]
    if problem == "seal":
        archive.pins[op] = "2" * 64
    if problem == "other_revision":
        b = seal.request.binding.model_copy(update={"revision_id": "r0002"})
        changes["request"] = seal.request.model_copy(update={"binding": b})
    if problem == "stale_profile":
        changes["request"] = seal.request.model_copy(update={"expected_profile_sha256": "2" * 64})
    if problem == "wrong_role":
        changes["roles"] = ("err", "sum")
    if problem == "wrong_install":
        changes["installation_sha256"] = "b" * 64
    if problem == "out_of_order":
        changes["prior_capture_sha256"] = None
    if problem == "extent_drift":
        changes["extents"] = seal.extents[:-1]
    if problem == "unmatched":
        data = json.loads(row.reference)
        data["mismatched_devices"] = ["Unrelated"]
        row = replace(row, reference=_json(data))
        changes["reference_reading_sha256"] = _hash(row.reference)
    if problem == "replayed_pair":
        old = archive.rows[plan.operations[1]]
        row = replace(row, detail=old.detail, totals=old.totals)
        changes.update(detail_sha256=old.seal.detail_sha256, totals_sha256=old.seal.totals_sha256)
    if problem == "receipt":
        changes["receipt_sha256"] = archive.rows[plan.operations[0]].seal.receipt_sha256
    if problem == "drift":

        class Changing(Store):
            def read(self, operation_id: str) -> Capture:
                self.pins[operation_id] = "e" * 64
                return super().read(operation_id)

        archive = Changing(plan)
    if changes:
        row = replace(row, seal=seal.model_copy(update=changes))
        archive.pins[op] = canonical_digest(row.seal)
    archive.rows[op] = row
    with pytest.raises(ValueError, match="^control_comparison_unverified$"):
        check_reference(plan, archive, 5)


@pytest.mark.parametrize(
    "problem", ["ignores_damage", "leak", "zero", "waiver", "truncation", "pin"]
)
def test_bad_reader_never_clears_expected_defects(problem: str) -> None:
    class Wrong(Decoder):
        def pin(self) -> str:
            return "1" * 64 if problem == "pin" else super().pin()

        def decode(self, request: LayoutCheckRequest, detail: bytes, totals: bytes) -> bytes:
            if problem == "leak":
                raise RuntimeError("private data")
            try:
                data = json.loads(super().decode(request, detail, totals))
            except UnreadablePair:
                if problem == "ignores_damage":
                    return b"{}"
                raise
            if problem == "zero" and data["markers"]:
                data.update(markers=[], verdict="CLEAN", counts=[0, 0, 0, 0])
            if problem == "waiver":
                data.update(waived=1)
            if problem == "truncation":
                data.update(truncated=True)
            return _json(data)

    plan = series()
    with pytest.raises(ValueError, match="^control_comparison_unverified$"):
        compare_controls(plan, Store(plan), Wrong())


@pytest.mark.parametrize("problem", ["source", "clone", "missing_defect", "duplicate", "reader"])
def test_precommitment_must_be_specific_and_independent(problem: str) -> None:
    fields = series().model_dump()
    if problem == "source":
        fields["spacing"]["source_sha256"] = "5" * 64
    if problem == "clone":
        fields["spacing"]["placement"] = fields["clean"]["placement"]
    if problem == "missing_defect":
        fields["spacing"]["control"]["marker"]["object_ids"] = ()
    if problem == "duplicate":
        fields["operations"] = (fields["operations"][0],) * 5
    if problem == "reader":
        fields["reference_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        ControlSeries.model_validate(fields)


def test_journal_and_reference_must_precede_candidate() -> None:
    plan = series()
    archive = Store(plan)
    op = plan.operations[2]
    archive.entries[op] = archive.entries[op].model_copy(update={"completed": False})
    with pytest.raises(ValueError):
        check_reference(plan, archive, 3)
    candidate = Decoder()
    with pytest.raises(ValueError):
        compare_controls(plan, archive, candidate)
    assert candidate.good == 0
    for count in (0, -1, 6, True):
        with pytest.raises(ValueError):
            check_reference(plan, archive, count)


def test_bad_extent_rejected_even_when_capture_and_reopen_are_consistent() -> None:
    plan = series()
    archive = Store(plan)
    op = plan.operations[2]
    row = archive.rows[op]
    extents = tuple(e for e in row.seal.extents if e.object_id != "well")
    assert len(extents) < len(row.seal.extents)
    seal = row.seal.model_copy(update={"extents": extents})
    archive.rows[op] = replace(row, seal=seal)
    archive.pins[op] = canonical_digest(seal)
    archive.entries[op] = archive.entries[op].model_copy(
        update={
            "reopened_sha256": canonical_digest(
                Reopened(layout_sha256=seal.request.expected_layout_sha256, extents=extents)
            ),
        }
    )
    with pytest.raises(ValueError):
        check_reference(plan, archive, 3)


def test_reference_and_candidate_cannot_be_the_same_reader() -> None:
    plan = series()
    store = Store(plan)
    store.commit_reader(plan.reference_sha256)

    class Same(Decoder):
        def pin(self) -> str:
            return plan.reference_sha256

    with pytest.raises(ValueError):
        compare_controls(plan, store, Same())


def test_changed_design_intent_fails_even_before_capture() -> None:
    d = series().model_dump()
    d["disconnected"]["analog"]["routes"][0]["current_na"] = 1
    with pytest.raises(ValueError):
        ControlSeries.model_validate(d)


@pytest.mark.parametrize(
    "change",
    [{"used_bytes": 1}, {"used_bytes": 1 << 20}, {"hard_quota_bytes": 1 << 20}],
)
def test_quota_and_measurement_verified_from_journal(change: dict[str, int]) -> None:
    plan = series()
    archive = Store(plan)
    op = plan.operations[-1]
    archive.entries[op] = archive.entries[op].model_copy(update=change)
    reader = Decoder()
    with pytest.raises(ValueError):
        compare_controls(plan, archive, reader)
    assert reader.good == reader.refused == 0


def test_candidate_never_sees_early_jobs_if_last_reference_is_damaged() -> None:
    plan = series()
    archive = Store(plan)
    op = plan.operations[-1]
    archive.rows[op] = replace(archive.rows[op], reference=b"damaged")
    reader = Decoder()
    with pytest.raises(ValueError):
        compare_controls(plan, archive, reader)
    assert reader.good == reader.refused == 0


def test_new_reader_reuses_seals_without_editing_originals() -> None:
    plan = series()
    archive = Store(plan)
    first = compare_controls(plan, archive, Decoder())

    class Second(Decoder):
        def pin(self) -> str:
            return "4" * 64

    reader = Second()
    with pytest.raises(ValueError):
        compare_controls(plan, archive, reader)
    assert reader.good == 0
    archive.commit_reader(reader.pin())
    next_reading = compare_controls(plan, archive, reader)
    assert next_reading.capture_sha256 == first.capture_sha256
    assert next_reading.candidate_sha256 != first.candidate_sha256
    assert next_reading.readings_sha256 == first.readings_sha256
