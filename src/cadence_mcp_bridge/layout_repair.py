"""One private operator grant, one immutable lineage, two independent final checks."""

from __future__ import annotations

import math
import sqlite3
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Protocol, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_analog import AnalogFloorplan, Audit, Limits, audit, read_limits
from cadence_mcp_bridge.layout_assura import CheckResult, Marker
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_owned import Catalog, Device, Edit, Layout, apply_edits
from cadence_mcp_bridge.layout_repair_disk import (
    DiskGuard,
    DiskRejected,
    DiskTicket,
    synthetic_disk,
)
from cadence_mcp_bridge.layout_verification import FixedCheckProfile, LayoutCheckRequest, Mismatches
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)

Phase = Literal["place", "repair", "drc", "lvs", "final_drc", "final_lvs", "passed", "stopped"]
Budget = Annotated[int, Field(ge=1, le=2**50)]
Edits = Annotated[tuple[Edit, ...], Field(min_length=1, max_length=64)]


class Control(VariableModel):
    """Only the original control copy has a prescribed finding. A match never waives it."""

    kind: Literal["clean", "violation", "disconnected"]
    marker: Marker | None = None
    nets: Mismatches = ()
    devices: Mismatches = ()
    pins: Mismatches = ()

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if (self.kind == "violation") != (self.marker is not None) or (
            (self.kind == "disconnected") != bool(self.nets or self.devices or self.pins)
        ):
            raise ValueError("control_expectation_incomplete")
        return self

    def accepts(self, check: CheckResult) -> bool:
        if check.request.kind == "drc":
            return (
                not check.count
                if not self.marker
                else len(check.markers) == 1
                and check.markers[0].rule_id == self.marker.rule_id
                and check.markers[0].layer == self.marker.layer
                and check.markers[0].box == self.marker.box
                and set(check.markers[0].object_ids) == set(self.marker.object_ids)
            )
        return (
            set(check.mismatched_nets) == set(self.nets)
            and set(check.mismatched_devices) == set(self.devices)
            and set(check.mismatched_pins) == set(self.pins)
        )


class Approval(VariableModel):
    """Operator-only, out of band. Never accepted from a tool call."""

    grant_id: LogicalId
    control: Control | None = None
    workspace_id: LogicalId
    design_id: LogicalId
    cell: BindingName
    source_sha256: Digest
    catalog: Catalog
    placement: Edits
    analog: AnalogFloorplan
    limits: Limits
    drc: FixedCheckProfile
    lvs: FixedCheckProfile
    evidence: Literal["SYNTHETIC", "ASSURA"]
    max_iterations: Annotated[int, Field(ge=1, le=100)]
    seconds: Annotated[int, Field(ge=1, le=604800)]
    limits_sha256: Digest | None = None
    allow_placement_changes: bool = False
    max_checks: Annotated[int, Field(ge=1, le=400)] = 400
    disk_bytes: Budget
    copy_bytes: Budget
    check_bytes: Budget

    @model_validator(mode="after")
    def pinned(self) -> Self:
        if (
            self.source_sha256 == ZERO_DIGEST
            or ((self.evidence == "ASSURA") != bool(self.limits_sha256))
            or self.limits_sha256 == ZERO_DIGEST
            or self.limits.rule_pack_sha256 != self.drc.rule_pack_sha256
            or (self.evidence == "ASSURA") != (self.limits.provenance == "operator_transcribed")
            or self.drc.kind != "drc"
            or self.lvs.kind != "lvs"
            or self.drc.rule_pack_sha256 != self.lvs.rule_pack_sha256
            or self.lvs.schematic is None
            or self.lvs.schematic.top != self.cell
            or any(
                p.engine != "assura"
                or p.layout_top != self.cell
                or p.dbu_per_um != self.catalog.dbu_per_um
                for p in (self.drc, self.lvs)
            )
        ):
            raise ValueError("repair_scope_mismatch")
        apply_edits(Layout(objects=()), self.placement, self.catalog, repair=False)
        return self


class Copies(Protocol):
    @property
    def evidence(self) -> str: ...
    def validate_scope(
        self,
        cell: str,
        catalog: Catalog,
        source_sha256: str,
        schematic_sha256: str,
        rule_pack_sha256: str,
    ) -> None: ...
    def save(
        self, revision_id: str, layout: Layout, *, timeout_seconds: int, disk_bytes: int
    ) -> Layout: ...
    def reopen(
        self, revision_id: str, expected: Layout, *, timeout_seconds: int, disk_bytes: int
    ) -> Layout: ...


class Runner(Protocol):
    @property
    def evidence(self) -> str: ...
    def run(
        self, request: LayoutCheckRequest, *, timeout_seconds: int, disk_bytes: int
    ) -> CheckResult: ...


class Target(VariableModel):
    revision_id: LogicalId
    layout_sha256: Digest
    phase: Phase


class PlanInput(Target):
    edits: Edits


class Plan(VariableModel):
    request: PlanInput
    scope_sha256: Digest
    next_revision: LogicalId
    predicted: Layout
    analog: Audit


class Apply(VariableModel):
    operation_id: OperationId
    plan: PlanInput
    expected_plan_sha256: Digest


class Submit(VariableModel):
    operation_id: OperationId
    revision_id: LogicalId
    layout_sha256: Digest
    phase: Literal["drc", "lvs", "final_drc", "final_lvs"]


class Stop(Target):
    reason: Literal["analog_conflict", "unsupported_repair", "input_required"]


class Lookup(VariableModel):
    operation_id: OperationId


class Receipt(VariableModel):
    operation_id: OperationId
    phase: Phase
    revision_id: LogicalId
    status: Literal["pending", "complete", "unresolved"]
    max_bytes: Budget
    used_bytes: Annotated[int, Field(ge=0, le=2**50)] | None = None


class Evidence(VariableModel):
    receipt: Receipt
    revision: RevisionBinding
    layout_sha256: Digest
    layout: Layout | None = None
    check: CheckResult | None = None
    analog: Audit


class View(VariableModel):
    scope: Approval
    scope_sha256: Digest
    target: Target
    layout: Layout
    iterations: int
    remaining_seconds: int
    measured_bytes: int
    history: tuple[Receipt, ...]
    stop_reason: str | None = None


class Rejected(ValueError):
    """Only fixed reason codes may leave the service."""


def _keys(check: CheckResult) -> set[tuple[str, ...]]:
    # Follow the same objects when they move and the same box when IDs change.
    keys = set()
    for marker in check.markers:
        prefix = ("marker", marker.rule_id, marker.layer)
        keys.add((*prefix, "bounds", *map(str, marker.box)))
        if marker.object_ids:
            keys.add((*prefix, "objects", *sorted(marker.object_ids)))
    for tag, names in (
        ("net", check.mismatched_nets),
        ("device", check.mismatched_devices),
        ("pin", check.mismatched_pins),
    ):
        keys.update((tag, name) for name in names)
    return keys


def stop_reason(reports: list[CheckResult]) -> str | None:
    if not reports:
        return None
    last = reports[-1]
    if not last.count:
        return None
    same = [r for r in reports if r.request.kind == last.request.kind][-3:]
    if len(same) == 3:
        a, b, c = same
        if _keys(a) & _keys(b) & _keys(c):
            return "same_violation_three_times"
        if a.count < b.count < c.count:
            return "violations_increasing"
    return None


def _next(phase: Phase, check: CheckResult | None) -> Phase:
    if check is None:
        return "drc"
    if check.count:
        return "repair"
    transitions: dict[Phase, Phase] = {
        "drc": "lvs",
        "lvs": "final_drc",
        "final_drc": "final_lvs",
        "final_lvs": "passed",
    }
    return transitions[phase]


@dataclass(frozen=True)
class _Job:
    receipt: Receipt
    binding: RevisionBinding
    layout: Layout
    deadline: float
    observation: LayoutCheckRequest | None


class Session:
    """Dispatch only after a committed intent. A pending row never causes a retry."""

    def __init__(
        self,
        journal: Path,
        approval: Approval,
        copies: Copies,
        runner: Runner,
        *,
        clock: Callable[[], float] = time.time,
        limits_file: Path | None = None,
        disk: DiskGuard | None = None,
    ) -> None:
        self.path = journal
        self.limits_file = limits_file
        self.scope = Approval.model_validate_json(approval.model_dump_json())
        self.digest = canonical_digest(self.scope)
        self.copies = copies
        self.runner = runner
        self.clock = clock
        self._validate()
        if self.scope.evidence == "ASSURA" and disk is None:
            raise Rejected("disk_guard_required")
        self.disk = disk if disk is not None else synthetic_disk(journal.parent)
        self._workers = ThreadPoolExecutor(max_workers=1)

    def _validate(self) -> None:
        a = self.scope
        if self.copies.evidence != a.evidence or self.runner.evidence != a.evidence:
            raise Rejected("adapter_mode_mismatch")
        if a.evidence == "ASSURA" and (
            self.limits_file is None
            or a.limits_sha256 is None
            or read_limits(self.limits_file, a.limits_sha256, a.drc.rule_pack_sha256) != a.limits
        ):
            raise Rejected("analog_pack_changed")
        assert a.lvs.schematic is not None
        self.copies.validate_scope(
            a.cell,
            a.catalog,
            a.source_sha256,
            a.lvs.schematic.semantic_sha256,
            a.drc.rule_pack_sha256,
        )

    def close(self) -> None:
        self._workers.shutdown(wait=True)

    def enroll(self) -> None:
        """Offline operator action once, in an exclusive directory keyed by the grant."""
        self.path.touch(mode=0o600, exist_ok=False)
        with self._transaction() as db:
            db.execute("CREATE TABLE scope(pin TEXT PRIMARY KEY, start REAL, latest REAL)")
            db.execute("CREATE TABLE halt(reason TEXT NOT NULL)")
            now = self.clock()
            db.execute("INSERT INTO scope VALUES (?,?,?)", (self.digest, now, now))
            db.execute("""CREATE TABLE jobs (
                id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, receipt TEXT NOT NULL,
                result TEXT, digest TEXT, failure TEXT)""")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        if (
            any(p.is_symlink() or p.is_junction() for p in (self.path, *self.path.parents))
            or not self.path.is_file()
        ):
            raise Rejected("approval_required")
        uri = self.path.absolute().as_uri() + "?mode=rw"
        with closing(sqlite3.connect(uri, uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _load(self, db: sqlite3.Connection) -> tuple[View, RevisionBinding]:
        row = db.execute("SELECT * FROM scope").fetchone()
        if row is None or row["pin"] != self.digest:
            raise Rejected("approval_changed")
        a = self.scope
        now = self.clock()
        remaining = max(0, math.floor(row["start"] + a.seconds - now))
        phase: Phase = "place"
        layout = Layout(objects=())
        binding = RevisionBinding(
            workspace_id=a.workspace_id,
            design_id=a.design_id,
            revision_id="source",
            source_baseline_sha256=a.source_sha256,
        )
        attempts = 0
        measured = 0
        history = []
        reports = []
        reason = None
        for record in db.execute("SELECT * FROM jobs ORDER BY rowid"):
            receipt = Receipt.model_validate_json(record["receipt"])
            history.append(receipt)
            measured += receipt.used_bytes or 0
            if record["failure"]:
                reason = record["failure"]
                break
            if not record["result"]:
                reason = "pending_or_interrupted"
                break
            data = Evidence.model_validate_json(record["result"])
            expected_charge = a.copy_bytes if data.layout is not None else a.check_bytes
            if (
                canonical_digest(data) != record["digest"]
                or data.receipt != receipt
                or record["id"] != receipt.operation_id
                or receipt.phase != phase
                or data.receipt.status != "complete"
                or data.revision.workspace_id != a.workspace_id
                or data.revision.design_id != a.design_id
                or data.analog.mandatory_failures
                or receipt.max_bytes != expected_charge
                or receipt.used_bytes is None
                or receipt.used_bytes > receipt.max_bytes
                or (data.layout is None) == (data.check is None)
                or (data.layout is not None) != (phase in ("place", "repair"))
                or data.revision.revision_id != receipt.revision_id
            ):
                raise Rejected("journal_invalid")
            if data.layout is not None:
                if (
                    data.layout_sha256 != canonical_digest(data.layout)
                    or data.revision.parent_revision_id != binding.revision_id
                    or data.revision.parent_revision_sha256
                    != (canonical_digest(layout) if attempts else a.source_sha256)
                    or data.revision.source_baseline_sha256 != a.source_sha256
                    or data.revision.revision_id != f"r{attempts + 1:04}"
                ):
                    raise Rejected("journal_revision_mismatch")
                attempts += 1
                binding = data.revision
                layout = data.layout
            if data.check is not None:
                check = data.check
                profile = a.drc if phase in ("drc", "final_drc") else a.lvs
                if (
                    check.request.operation_id != receipt.operation_id
                    or check.profile != profile
                    or data.revision != binding
                    or check.request.binding != binding
                    or data.layout_sha256 != canonical_digest(layout)
                    or check.request.expected_layout_sha256 != data.layout_sha256
                    or check.evidence != a.evidence
                ):
                    raise Rejected("journal_evidence_mismatch")
                reports.append(check)
            phase = _next(receipt.phase, data.check)
        if attempts == 1 and a.control and any(not a.control.accepts(rep) for rep in reports):
            reason = "unexpected_control_result"
        if phase == "repair":
            reason = reason or stop_reason(reports)
            if attempts >= a.max_iterations:
                reason = reason or "iteration_limit"
        if phase != "passed":
            if now < row["latest"]:
                reason = reason or "clock_reversed"
            if not remaining:
                reason = reason or "time_limit"
            needed = a.copy_bytes if phase in ("repair", "place") else a.check_bytes
            if phase not in ("place", "repair") and len(reports) >= a.max_checks:
                reason = reason or "check_limit"
            if measured + needed > a.disk_bytes:
                reason = reason or "disk_limit"
        halt = db.execute("SELECT reason FROM halt").fetchone()
        if halt:
            reason = halt["reason"]
        if reason and reason != "pending_or_interrupted":
            phase = "stopped"
        target = Target(
            revision_id=binding.revision_id,
            layout_sha256=canonical_digest(layout) if attempts else a.source_sha256,
            phase=phase,
        )
        return View(
            scope=a,
            scope_sha256=self.digest,
            target=target,
            layout=layout,
            iterations=attempts,
            remaining_seconds=remaining,
            measured_bytes=measured,
            history=tuple(history),
            stop_reason=reason,
        ), binding

    def inspect(self) -> View:
        with self._transaction() as db:
            return self._load(db)[0]

    def stop(self, request: Stop) -> View:
        with self._transaction() as db:
            view, _ = self._load(db)
            if view.target.phase == "stopped" and view.stop_reason == request.reason:
                return view
            if (
                view.stop_reason
                or view.target.phase == "passed"
                or view.target.model_dump() != request.model_dump(exclude={"reason"})
            ):
                raise Rejected("wrong_revision_or_phase")
            db.execute("INSERT INTO halt VALUES (?)", (request.reason,))
            return self._load(db)[0]

    def _plan(self, view: View, req: PlanInput) -> Plan:
        repair = view.target.phase == "repair"
        if (
            view.stop_reason
            or view.target.phase not in ("place", "repair")
            or req.model_dump(exclude={"edits"}) != view.target.model_dump()
        ):
            raise Rejected("editing_not_permitted")
        if (
            not repair
            and not self.scope.allow_placement_changes
            and req.edits != self.scope.placement
        ):
            raise Rejected("floorplan_changed")
        after = apply_edits(view.layout, req.edits, self.scope.catalog, repair=repair)
        if after == view.layout:
            raise Rejected("unchanged_revision")

        def sizes(layout: Layout) -> dict[str, str]:
            return {obj.object_id: obj.variant for obj in layout.objects if isinstance(obj, Device)}

        baseline = (
            view.layout
            if repair
            else apply_edits(Layout(), self.scope.placement, self.scope.catalog, repair=False)
        )
        if sizes(after) != sizes(baseline):
            raise Rejected("device_change_forbidden")
        return Plan(
            request=req,
            scope_sha256=self.digest,
            next_revision=f"r{view.iterations + 1:04}",
            predicted=after,
            analog=audit(after, self.scope.catalog, self.scope.analog, self.scope.limits),
        )

    def plan(self, req: PlanInput) -> Plan:
        return self._plan(self.inspect(), req)

    def start(self, req: Apply | Submit) -> Receipt:
        """Same-ID retries only look up an earlier receipt, even after expiry."""
        req = type(req).model_validate_json(req.model_dump_json())
        with self._transaction() as db:
            view, binding = self._load(db)
            old = db.execute("SELECT * FROM jobs WHERE id=?", (req.operation_id,)).fetchone()
            if old:
                if old["fingerprint"] != canonical_digest(req):
                    raise Rejected("operation_id_conflict")
                return Receipt.model_validate_json(old["receipt"])
            if view.stop_reason or view.target.phase in ("passed", "stopped"):
                if view.stop_reason in {"clock_reversed", "time_limit"}:
                    db.execute(
                        "INSERT INTO halt SELECT ? WHERE NOT EXISTS(SELECT 1 FROM halt)",
                        (view.stop_reason,),
                    )
                    db.commit()
                raise Rejected("session_blocked")
            a = self.scope
            phase = view.target.phase
            observation = None
            if isinstance(req, Apply):
                plan = self._plan(view, req.plan)
                if req.expected_plan_sha256 != canonical_digest(plan):
                    raise Rejected("plan_mismatch")
                if plan.analog.mandatory_failures:
                    db.execute("INSERT INTO halt VALUES ('analog_conflict')")
                    db.commit()
                    raise Rejected("analog_conflict")
                layout = plan.predicted
                binding = RevisionBinding(
                    workspace_id=a.workspace_id,
                    design_id=a.design_id,
                    revision_id=plan.next_revision,
                    parent_revision_id=binding.revision_id,
                    parent_revision_sha256=view.target.layout_sha256,
                    source_baseline_sha256=a.source_sha256,
                )
                charge = a.copy_bytes
            else:
                if req.model_dump(exclude={"operation_id"}) != view.target.model_dump():
                    raise Rejected("wrong_revision_or_phase")
                profile = a.drc if phase in ("drc", "final_drc") else a.lvs
                observation = LayoutCheckRequest(
                    operation_id=req.operation_id,
                    kind=profile.kind,
                    binding=binding,
                    expected_layout_sha256=view.target.layout_sha256,
                    expected_profile_sha256=profile.sha256,
                )
                layout = view.layout
                charge = a.check_bytes
            receipt = Receipt(
                operation_id=req.operation_id,
                phase=phase,
                revision_id=binding.revision_id,
                status="pending",
                max_bytes=charge,
            )
            db.execute(
                "INSERT INTO jobs(id,fingerprint,receipt) VALUES(?,?,?)",
                (req.operation_id, canonical_digest(req), receipt.model_dump_json()),
            )
            db.execute("UPDATE scope SET latest=?", (self.clock(),))
            start = db.execute("SELECT start FROM scope").fetchone()[0]
            job = _Job(receipt, binding, layout, start + a.seconds, observation)
        self._workers.submit(self._dispatch, job)
        return receipt

    def _dispatch(self, job: _Job) -> None:
        receipt = job.receipt
        failure = None
        evidence = None
        limit = time.monotonic() + max(0.0, job.deadline - self.clock())

        def seconds() -> int:
            left = math.floor(min(job.deadline - self.clock(), limit - time.monotonic()))
            if left <= 0:
                raise TimeoutError
            return left

        usage: DiskTicket | None = None
        try:
            with self.disk.claim(
                receipt.operation_id,
                receipt.max_bytes,
                self.scope.disk_bytes,
                require_inventory=self.scope.evidence == "ASSURA",
            ) as claim:
                usage = claim
                self._validate()
                rev = receipt.revision_id
                check = None
                budget = receipt.max_bytes

                def readback(n: int) -> Layout:
                    return self.copies.reopen(
                        rev, job.layout, timeout_seconds=seconds(), disk_bytes=n
                    )

                if job.observation is None:
                    saved = self.copies.save(
                        rev, job.layout, timeout_seconds=seconds(), disk_bytes=budget
                    )
                    if saved != job.layout:
                        raise ValueError
                else:
                    # Reserve room for independent custody checks on both sides of dispatch.
                    part = budget // 4
                    if part <= 0 or readback(part) != job.layout:
                        raise ValueError
                    request = job.observation
                    check = self.runner.run(
                        request, timeout_seconds=seconds(), disk_bytes=budget - 2 * part
                    )
                    check = CheckResult.model_validate_json(check.model_dump_json())
                    profile = self.scope.drc if request.kind == "drc" else self.scope.lvs
                    ids = {obj.object_id for obj in job.layout.objects}
                    if (
                        check.request != request
                        or check.profile != profile
                        or check.evidence != self.scope.evidence
                        or readback(part) != job.layout
                        or any(set(m.object_ids) - ids for m in check.markers)
                    ):
                        raise ValueError
                self._validate()
                seconds()
                audit_result = audit(
                    job.layout, self.scope.catalog, self.scope.analog, self.scope.limits
                )
                seconds()
                if audit_result.mandatory_failures:
                    raise ValueError
            if usage is None or usage.used_bytes is None:
                raise DiskRejected("disk_observation_unavailable")
            seconds()
            receipt = receipt.model_copy(
                update={"status": "complete", "used_bytes": usage.used_bytes}
            )
            evidence = Evidence(
                receipt=receipt,
                revision=job.binding,
                layout_sha256=canonical_digest(job.layout),
                layout=job.layout if check is None else None,
                check=check,
                analog=audit_result,
            )
        except Exception as exc:
            failure = (
                "time_limit" if isinstance(exc, TimeoutError) else "dispatch_or_evidence_failed"
            )
            if isinstance(exc, DiskRejected):
                failure = "disk_limit" if str(exc) == "disk_limit" else "disk_unverified"
            receipt = receipt.model_copy(
                update={"status": "unresolved", "used_bytes": usage.used_bytes if usage else None}
            )
        with self._transaction() as db:
            db.execute(
                """UPDATE jobs SET receipt=?,result=?,digest=?,failure=?
                WHERE id=? AND result IS NULL AND failure IS NULL""",
                (
                    receipt.model_dump_json(),
                    evidence.model_dump_json() if evidence else None,
                    canonical_digest(evidence) if evidence else None,
                    failure,
                    receipt.operation_id,
                ),
            )
            db.execute("UPDATE scope SET latest=max(latest,?)", (self.clock(),))

    def status(self, query: Lookup) -> Receipt:
        for receipt in self.inspect().history:
            if receipt.operation_id == query.operation_id:
                return receipt
        raise Rejected("unknown_operation")

    def result(self, query: Lookup) -> Evidence:
        with self._transaction() as db:
            self._load(db)
            row = db.execute("SELECT result FROM jobs WHERE id=?", (query.operation_id,)).fetchone()
            if not row or not row["result"]:
                raise Rejected("no_complete_evidence")
            return Evidence.model_validate_json(row["result"])
