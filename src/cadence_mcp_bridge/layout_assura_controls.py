"""Operator-only comparison of two independent readings of retained control pairs.

There is no launcher, export fallback, MCP input, registration or authorization here.
The operator supplies a precommitted plan and an authenticated, append-only source
of sealed evidence. A comparison can never stand in for a job result.
"""

from __future__ import annotations

import hashlib
import time
from collections import Counter
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_analog import audit
from cadence_mcp_bridge.layout_assura import Custody, Extent, _result
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_owned import Device, Layout, Rect, Via, apply_edits, segments
from cadence_mcp_bridge.layout_owned import Path as Wire
from cadence_mcp_bridge.layout_repair import Approval
from cadence_mcp_bridge.layout_verification import LayoutCheckRequest
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest

# The two clean controls for LVS always follow DRC on their exact first copy.
_ORDER = ((0, "drc"), (0, "lvs"), (1, "drc"), (2, "drc"), (2, "lvs"))
_RAW_LIMIT = 16 << 20
_READING_LIMIT = 700 << 10


class ControlSeries(VariableModel):
    """Seal before placement. The expected defect cannot come from a reader."""

    clean: Approval
    spacing: Approval
    disconnected: Approval
    operations: tuple[OperationId, OperationId, OperationId, OperationId, OperationId]
    campaign_sha256: Digest
    installation_sha256: Digest
    reference_sha256: Digest

    @property
    def cases(self) -> tuple[Approval, Approval, Approval]:
        return self.clean, self.spacing, self.disconnected

    @model_validator(mode="after")
    def validate_series(self) -> Self:
        cases = self.cases
        base = self.clean
        if (
            ZERO_DIGEST in self.model_dump().values()
            or len(set(self.operations)) != len(_ORDER)
            or len({a.workspace_id for a in cases}) != 3
            or len({a.grant_id for a in cases}) != 3
            or tuple(a.control.kind if a.control else None for a in cases)
            != ("clean", "violation", "disconnected")
        ):
            raise ValueError("control_series_identity")
        spacing, disconnected = self.spacing.control, self.disconnected.control
        if (
            not spacing
            or not spacing.marker
            or len(spacing.marker.object_ids) < 2
            or not disconnected
            or not (disconnected.nets or disconnected.pins)
            or any(
                len(group) != len(set(group))
                for group in (disconnected.nets, disconnected.pins, disconnected.devices)
            )
        ):
            raise ValueError("control_series_expectation")
        designs = set()
        placements = set()
        routes = {r.object_id: r for r in base.analog.routes}
        for case in cases:
            if (
                case.design_id != base.design_id
                or case.source_sha256 != base.source_sha256
                or case.analog.block != "inverter"
                or case.analog.model_dump(exclude={"routes"})
                != base.analog.model_dump(exclude={"routes"})
                or any(
                    routes.setdefault(route.object_id, route) != route
                    for route in case.analog.routes
                )
                or case.evidence != base.evidence
                or case.limits != base.limits
                or case.limits_sha256 != base.limits_sha256
                or case.catalog != base.catalog
                or case.drc != base.drc
                or case.lvs != base.lvs
                or case.allow_placement_changes
                or case.check_bytes < 4
                or case.max_checks < (1 if case == self.spacing else 2)
            ):
                raise ValueError("control_series_inconsistent_scope")
            layout = apply_edits(Layout(), case.placement, case.catalog, repair=False)
            if audit(layout, case.catalog, case.analog, case.limits).mandatory_failures:
                raise ValueError("control_series_analog_failure")
            designs.add(tuple(obj for obj in layout.objects if isinstance(obj, Device)))
            placements.add(canonical_digest(layout))
            if case == self.spacing and not set(spacing.marker.object_ids).issubset(
                obj.object_id for obj in layout.objects
            ):
                raise ValueError("control_series_marker")
        if len(placements) != 3 or len(designs) != 1 or not all(designs):
            raise ValueError("control_series_layouts")
        return self


class CaptureSeal(VariableModel):
    """Metadata from the protected operator journal. No client-supplied verdict."""

    series_sha256: Digest
    receipt_sha256: Digest
    prior_capture_sha256: Digest | None
    request: LayoutCheckRequest
    installation_sha256: Digest
    reference_sha256: Digest
    roles: tuple[Literal["err"], Literal["sum"]] | tuple[Literal["cls"], Literal["csm"]]
    detail_sha256: Digest
    totals_sha256: Digest
    reference_reading_sha256: Digest
    extents: Annotated[tuple[Extent, ...], Field(min_length=1, max_length=16384)]


@dataclass(frozen=True)
class Capture:
    """Private bytes. Never serialize the payloads into a report or exception."""

    seal: CaptureSeal
    detail: bytes
    totals: bytes
    reference: bytes


class UnreadablePair(ValueError):
    """Explicit format rejection by the isolated, offline candidate reader."""


class Reader(Protocol):
    """A pinned offline reader. No control intent or reference reading is passed."""

    def pin(self) -> str: ...
    def decode(self, request: LayoutCheckRequest, detail: bytes, totals: bytes) -> bytes: ...


class JournalEntry(VariableModel):
    """Independent site attestation of completion and reopened extent inventory."""

    operation_id: OperationId
    receipt_sha256: Digest
    capture_sha256: Digest
    reopened_sha256: Digest
    completed: bool
    hard_quota_bytes: Annotated[int, Field(gt=0)]
    used_bytes: Annotated[int, Field(gt=0)]


class Reopened(VariableModel):
    layout_sha256: Digest
    extents: tuple[Extent, ...]


class ReplayPlan(VariableModel):
    """Commit a candidate against an already closed series without changing any capture."""

    series_sha256: Digest
    captures: Annotated[tuple[Digest, ...], Field(min_length=5, max_length=5)]
    candidate_sha256: Digest


class Archive(Protocol):
    """Pins come from protected records independent of the retained files."""

    def series_pin(self) -> str: ...
    def replay_pin(self) -> str: ...
    def completion(self, operation_id: str) -> JournalEntry: ...
    def read(self, operation_id: str) -> Capture: ...


class Comparison(VariableModel):
    scope: Literal["SYNTHETIC", "ASSURA"]
    series_sha256: Digest
    capture_sha256: tuple[Digest, ...]
    candidate_sha256: Digest | None
    readings_sha256: tuple[Digest, ...]
    coverage: Literal["PARTIAL", "REFERENCE_ONLY", "FIVE_PAIRS_AGREE"]
    admission: Literal[False] = False
    signoff: Literal[False] = False


def _payload(raw: bytes, pin: str, limit: int) -> None:
    if (
        type(raw) is not bytes
        or not 0 < len(raw) <= limit
        or not raw.strip(b" \r\n\t\0")
        or hashlib.sha256(raw).hexdigest() != pin
    ):
        raise ValueError("control_pair_incomplete")


def _compare(
    series: ControlSeries,
    index: int,
    pair: Capture,
    previous: str | None,
    seal: CaptureSeal,
    entry: JournalEntry,
    reader: Reader | None,
    reader_pin: str | None,
    same_kind: Capture | None,
) -> str | None:
    position, kind = _ORDER[index]
    case = series.cases[position]
    profile = case.drc if kind == "drc" else case.lvs
    layout = apply_edits(Layout(), case.placement, case.catalog, repair=False)
    initial = RevisionBinding(
        workspace_id=case.workspace_id,
        design_id=case.design_id,
        revision_id="r0001",
        parent_revision_id="source",
        parent_revision_sha256=case.source_sha256,
        source_baseline_sha256=case.source_sha256,
    )
    ids = {obj.object_id for obj in layout.objects}
    geometry = {o.object_id for o in layout.objects if isinstance(o, Rect | Wire)}
    expected = Counter(
        (o.object_id, o.layer, box)
        for o in layout.objects
        if isinstance(o, Rect | Wire)
        for box in segments(o)
    )
    measured = Counter(
        (e.object_id, e.layer, e.box) for e in seal.extents if e.object_id in geometry
    )
    physical = {o.object_id for o in layout.objects if isinstance(o, Via | Device)}
    request = seal.request
    if (
        seal.series_sha256 != canonical_digest(series)
        or seal.prior_capture_sha256 != previous
        or seal.installation_sha256 != series.installation_sha256
        or seal.reference_sha256 != series.reference_sha256
        or request.operation_id != series.operations[index]
        or request.kind != kind
        or request.binding != initial
        or request.expected_profile_sha256 != profile.sha256
        or request.expected_layout_sha256 != canonical_digest(layout)
        or seal.roles != (("err", "sum") if kind == "drc" else ("cls", "csm"))
        or any(extent.object_id not in ids for extent in seal.extents)
        or expected != measured
        or (case.evidence == "ASSURA" and not physical.issubset(e.object_id for e in seal.extents))
    ):
        raise ValueError("control_evidence_scope")
    _payload(pair.detail, seal.detail_sha256, _RAW_LIMIT)
    _payload(pair.totals, seal.totals_sha256, _RAW_LIMIT)
    _payload(pair.reference, seal.reference_reading_sha256, _READING_LIMIT)
    if pair.detail == pair.totals:
        raise ValueError("control_duplicate_roles")

    # Reuse the strict worker decoder, including marker attribution, without
    # constructing a job, launching a child or returning a native CheckResult.
    live = Custody(
        binding=initial,
        layout_sha256=request.expected_layout_sha256,
        profile=profile,
        extents=seal.extents,
        hard_quota_bytes=entry.hard_quota_bytes,
        used_bytes=entry.used_bytes,
    )
    raw_size = sum(map(len, (pair.detail, pair.totals, pair.reference)))
    # Session reserves a quarter for each independent reopen.
    worker_share = case.check_bytes - 2 * (case.check_bytes // 4)
    if not raw_size <= live.used_bytes <= live.hard_quota_bytes <= worker_share:
        raise ValueError("control_capture_exceeds_budget")
    deadline = time.monotonic() + 5
    witness = _result(request, live, pair.reference, deadline)
    if time.monotonic() >= deadline or not case.control or not case.control.accepts(witness):
        raise ValueError("control_unexpected_reference")
    if reader is None:
        return None
    # Blind replay is strictly offline. Reject readers that ignore either role.
    detail, totals = pair.detail, pair.totals
    candidate = reader.decode(request, detail, totals)
    if type(candidate) is not bytes or not 0 < len(candidate) <= _READING_LIMIT:
        raise ValueError("control_invalid_reading")
    damaged = [
        (b"", totals),
        (detail, b""),
        (totals, detail),
        (detail[: len(detail) // 2], totals),
        (detail, totals[: len(totals) // 2]),
    ]
    if same_kind is not None:
        if detail != same_kind.detail:
            damaged.append((same_kind.detail, totals))
        if totals != same_kind.totals:
            damaged.append((detail, same_kind.totals))
    for left, right in damaged:
        try:
            reader.decode(request, left, right)
        except UnreadablePair:
            continue
        raise ValueError("control_reader_accepted_bad_pair")
    if reader.pin() != reader_pin:
        raise ValueError("control_reader_drift")

    result = _result(request, live, candidate, deadline)
    if time.monotonic() >= deadline or not case.control.accepts(result):
        raise ValueError("control_unexpected_observation")
    return hashlib.sha256(candidate).hexdigest()


def check_reference(series: ControlSeries, archive: Archive, count: int) -> Comparison:
    """Check an ordered prefix while the candidate reader does not yet exist."""
    return _review(series, archive, None, count)


def compare_controls(series: ControlSeries, archive: Archive, reader: Reader) -> Comparison:
    """Replay the entire retained set with a separately pinned candidate."""
    if reader is None:
        raise ValueError("control_reader_required")
    return _review(series, archive, reader, len(_ORDER))


def _review(
    series: ControlSeries, archive: Archive, reader: Reader | None, count: int
) -> Comparison:
    """Revalidate a prefix, always from the clean DRC. Never accept a missing job.

    Hold the operator lock over this call. The archive must authenticate the
    independent site and reader receipts and must not invoke a worker on a miss.
    """
    if type(count) is not int or not 1 <= count <= len(_ORDER):
        raise ValueError("control_prefix_length")
    try:
        series = ControlSeries.model_validate_json(series.model_dump_json())
        pin = canonical_digest(series)
        if archive.series_pin() != pin:
            raise ValueError
        # Validate the whole series before releasing even the first pair to the candidate.
        closed = check_reference(series, archive, count) if reader is not None else None
        reader_pin = reader.pin() if reader is not None else None
        if reader is not None and (
            not reader_pin or reader_pin in (series.reference_sha256, ZERO_DIGEST)
        ):
            raise ValueError
        operations = series.operations[:count]
        entries = tuple(
            JournalEntry.model_validate_json(archive.completion(op).model_dump_json())
            for op in operations
        )
        if any(
            not row.completed or row.operation_id != op or ZERO_DIGEST in row.model_dump().values()
            for row, op in zip(entries, operations, strict=True)
        ):
            raise ValueError
        replay = None
        if closed is not None and (
            closed.series_sha256 != pin
            or closed.capture_sha256 != tuple(row.capture_sha256 for row in entries)
        ):
            raise ValueError
        if reader_pin is not None:
            replay = canonical_digest(
                ReplayPlan(
                    series_sha256=pin,
                    captures=tuple(e.capture_sha256 for e in entries),
                    candidate_sha256=reader_pin,
                )
            )
            if replay != archive.replay_pin():
                raise ValueError
        prior: dict[str, Capture] = {}
        pins: list[str] = []
        readings: list[str] = []
        receipts: set[str] = set()
        raw_pairs: set[tuple[str, str]] = set()
        reopened: dict[int, tuple[Extent, ...]] = {}
        for index, operation in enumerate(operations):
            entry = entries[index]
            sealed = entry.capture_sha256
            pair = archive.read(operation)
            seal = CaptureSeal.model_validate_json(pair.seal.model_dump_json())
            position = _ORDER[index][0]
            raw_ids = seal.detail_sha256, seal.totals_sha256
            if (
                canonical_digest(seal) != sealed
                or seal.receipt_sha256 != entry.receipt_sha256
                or canonical_digest(
                    Reopened(
                        layout_sha256=seal.request.expected_layout_sha256, extents=seal.extents
                    )
                )
                != entry.reopened_sha256
                or ZERO_DIGEST in seal.model_dump().values()
                or seal.receipt_sha256 in receipts
                or raw_ids in raw_pairs
                or reopened.setdefault(position, seal.extents) != seal.extents
            ):
                raise ValueError
            item = _compare(
                series,
                index,
                pair,
                pins[-1] if pins else None,
                seal,
                entry,
                reader,
                reader_pin,
                prior.get(seal.request.kind),
            )
            if item is not None:
                readings.append(item)
                prior[seal.request.kind] = pair
            receipts.add(seal.receipt_sha256)
            raw_pairs.add(raw_ids)
            pins.append(sealed)
        if reader is not None and (archive.replay_pin() != replay or reader.pin() != reader_pin):
            raise ValueError
        if archive.series_pin() != pin or any(
            archive.completion(op) != row for op, row in zip(operations, entries, strict=True)
        ):
            raise ValueError
    except Exception:
        raise ValueError("control_comparison_unverified") from None
    return Comparison(
        scope=series.clean.evidence,
        series_sha256=pin,
        capture_sha256=tuple(pins),
        candidate_sha256=reader_pin,
        readings_sha256=tuple(readings),
        coverage=(
            "FIVE_PAIRS_AGREE"
            if reader is not None
            else "REFERENCE_ONLY"
            if count == len(_ORDER)
            else "PARTIAL"
        ),
    )
