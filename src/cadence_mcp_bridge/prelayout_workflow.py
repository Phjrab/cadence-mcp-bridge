"""One fenced operator workflow per immutable candidate. No shell or source in requests."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.analysis_store import MAX_RECORDS, AnalysisStore
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.prelayout_metrics import _wire
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_timing import workflow_stage
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest


class Phase(StrEnum):
    COPY = "copy"
    GEOMETRY = "geometry"
    REGISTER = "registration"
    DC = "dc"
    OP = "op"
    AC = "ac"


class WorkflowManifest(VariableModel):
    schema_version: Literal[1]
    campaign_id: OperationId
    candidate_id: LogicalId
    definition: ReportLeaf
    proposal: ReportLeaf
    parent: ReportLeaf
    measurement_profile: ReportLeaf
    hypothesis: ReportLeaf | None = None
    operation_ids: dict[Phase, OperationId]
    archive: dict[Phase, ReportLeaf] = Field(default_factory=dict)
    provider_record_sha256: Digest | None = None
    enrollment: ReportLeaf | None = None
    deadline_seconds: int = Field(default=3600, ge=1, le=86400)

    @model_validator(mode="after")
    def exact_stages(self) -> Self:
        if set(self.operation_ids) != set(Phase) or len(set(self.operation_ids.values())) != len(
            Phase
        ):
            raise ValueError("six fixed, distinct workflow operation IDs required")
        if (self.enrollment is None) != (self.provider_record_sha256 is None):
            raise ValueError("operator enrollment and installed provider must be supplied together")
        if self.enrollment is None and set(self.archive) != set(Phase):
            raise ValueError("replay requires a sealed archive for each phase")
        return self


class PhaseReceipt(VariableModel):
    phase: Phase
    operation_id: OperationId
    parents: tuple[Digest, ...] = Field(max_length=len(Phase))
    status: Literal["SUCCEEDED", "PENDING", "UNKNOWN", "FAILED", "UNAVAILABLE"]
    evidence: ReportLeaf | None = None

    @model_validator(mode="after")
    def successful_evidence(self) -> Self:
        if (self.status == "SUCCEEDED") != (self.evidence is not None):
            raise ValueError("only successful phases can carry a verified result")
        return self


class StageDriver(Protocol):
    """Installed operator service. Native authorization and mutable guards remain at the writer."""

    def lookup(self, phase: Phase, prior: tuple[PhaseReceipt, ...]) -> PhaseReceipt | None: ...
    def execute_once(self, phase: Phase, prior: tuple[PhaseReceipt, ...]) -> PhaseReceipt: ...


class EvidenceVerifier(Protocol):
    def verify(self, receipt: PhaseReceipt, prior: tuple[PhaseReceipt, ...]) -> None: ...
    def dc_screen(self) -> tuple[str, ...]: ...
    def result(self, screened: tuple[str, ...]) -> dict[str, Any]: ...


class WorkflowJournal:
    def __init__(self, path: Path, manifest: WorkflowManifest):
        self.store = AnalysisStore(path)
        self.run_id = manifest.campaign_id + "/" + manifest.candidate_id
        self.identity = canonical_digest(manifest)
        with self.store.connection(create=True) as db:
            self.store._lifecycle_capacity(db)
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_workflow_runs "
                "(run TEXT PRIMARY KEY, identity TEXT NOT NULL, result TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_workflow_phases "
                "(operation TEXT PRIMARY KEY, run TEXT NOT NULL, phase TEXT NOT NULL, receipt TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_workflow_deadlines "
                "(run TEXT PRIMARY KEY, deadline REAL NOT NULL)"
            )
            row = db.execute(
                "SELECT identity FROM prelayout_workflow_runs WHERE run=?", (self.run_id,)
            ).fetchone()
            if row and row[0] != self.identity:
                raise ValueError("workflow candidate already binds a different manifest")
            if row is None:
                if (
                    db.execute("SELECT COUNT(*) FROM prelayout_workflow_runs").fetchone()[0]
                    >= MAX_RECORDS
                ):
                    raise ValueError("workflow journal capacity reached")
                db.execute(
                    "INSERT INTO prelayout_workflow_runs VALUES (?,?,NULL)",
                    (self.run_id, self.identity),
                )
            db.execute(
                "INSERT OR IGNORE INTO prelayout_workflow_deadlines VALUES (?,?)",
                (self.run_id, time.time() + manifest.deadline_seconds),
            )
            (self.deadline,) = db.execute(
                "SELECT deadline FROM prelayout_workflow_deadlines WHERE run=?", (self.run_id,)
            ).fetchone()

    def phase(
        self, phase: Phase, op: str, *, claim: bool = False
    ) -> tuple[bool, PhaseReceipt | None]:
        with self.store.connection(create=False, read_only=not claim) as db:
            row = db.execute(
                "SELECT run,phase,receipt FROM prelayout_workflow_phases WHERE operation=?", (op,)
            ).fetchone()
            if row is not None:
                if row[:2] != (self.run_id, phase.value):
                    raise ValueError(
                        "workflow operation ID already owned by another candidate or phase"
                    )
                return False, PhaseReceipt.model_validate_json(row[2]) if row[2] else None
            if claim:
                db.execute(
                    "INSERT INTO prelayout_workflow_phases VALUES (?,?,?,NULL)",
                    (op, self.run_id, phase.value),
                )
            return True, None

    def save(self, receipt: PhaseReceipt) -> None:
        with self.store.connection(create=False) as db:
            args = (receipt.operation_id, self.run_id, receipt.phase.value)
            row = db.execute(
                "SELECT receipt FROM prelayout_workflow_phases WHERE "
                "operation=? AND run=? AND phase=?",
                args,
            ).fetchone()
            if row is None:
                raise ValueError("missing durable phase intent")
            old = PhaseReceipt.model_validate_json(row[0]) if row[0] else None
            if old and old.status in ("SUCCEEDED", "FAILED"):
                if old != receipt:
                    raise ValueError("terminal phase changed")
                return
            db.execute(
                "UPDATE prelayout_workflow_phases SET receipt=? "
                "WHERE operation=? AND run=? AND phase=?",
                (receipt.model_dump_json(), *args),
            )

    def result(self, result: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
        with self.store.connection(create=False, read_only=result is None) as db:
            row = db.execute(
                "SELECT result FROM prelayout_workflow_runs WHERE run=? AND identity=?",
                (self.run_id, self.identity),
            ).fetchone()
            if row is None:
                raise ValueError("workflow identity changed")
            if row[0] is not None:
                original: dict[str, Any] = json.loads(row[0])
                if hashlib.sha256(
                    _wire({k: v for k, v in original.items() if k != "snapshot_sha256"})
                ).hexdigest() != original.get("snapshot_sha256"):
                    raise ValueError("corrupt compact workflow result")
                if result is not None and original != result:
                    raise ValueError("different candidate result under the same original manifest")
                return original
            if result is not None:
                encoded = json.dumps(result, allow_nan=False, sort_keys=True, separators=(",", ":"))
                if len(encoded) > 65536:
                    raise ValueError("compact workflow result too large")
                db.execute(
                    "UPDATE prelayout_workflow_runs SET result=? WHERE run=?",
                    (encoded, self.run_id),
                )
            return None

    def record_timing(self, sample: Mapping[str, Any]) -> None:
        """Keep bounded invocation traces outside the immutable electrical result."""
        encoded = json.dumps(sample, separators=(",", ":"), allow_nan=False)
        with self.store.connection(create=False) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_workflow_timing "
                "(run TEXT NOT NULL, sample TEXT NOT NULL)"
            )
            db.execute(
                "INSERT INTO prelayout_workflow_timing SELECT ?,? "
                "WHERE (SELECT count(*) FROM prelayout_workflow_timing WHERE run=?) < 128",
                (self.run_id, encoded, self.run_id),
            )


def evaluate(
    manifest: WorkflowManifest,
    journal: WorkflowJournal,
    driver: StageDriver,
    verifier: EvidenceVerifier,
    *,
    execute: bool,
    if_snapshot: str | None = None,
) -> dict[str, Any]:
    """Claim each live action before transport. A lost response leaves a lookup-only phase."""
    original = journal.result()
    if original is not None:
        if if_snapshot == original["snapshot_sha256"]:
            return {"status": "UNCHANGED", "snapshot_sha256": if_snapshot, "cache_hit": True}
        return {**original, "cache_hit": True}
    prior: tuple[PhaseReceipt, ...] = ()
    screened: tuple[str, ...] = ()
    until = time.monotonic() + max(0.0, journal.deadline - time.time())
    for phase, op in ((p, manifest.operation_ids[p]) for p in Phase):
        if phase == Phase.AC:
            screened = verifier.dc_screen()
            if screened:
                break
        absent, saved = journal.phase(phase, op)
        parents = tuple(r.evidence.sha256 for r in prior if r.evidence)
        receipt = saved
        if receipt is None or receipt.status not in ("SUCCEEDED", "FAILED"):
            with workflow_stage(phase.value + ".lookup"):
                receipt = driver.lookup(phase, prior)
            if receipt is None and absent and execute:
                if time.monotonic() >= until:
                    return {"status": "DEADLINE", "phase": phase.value, "operation_id": op}
                fresh, receipt = journal.phase(phase, op, claim=True)
                if fresh:
                    with workflow_stage(phase.value + ".execute"):
                        receipt = driver.execute_once(phase, prior)
            if receipt is None:
                return {
                    "status": "UNAVAILABLE" if absent and not execute else "UNKNOWN",
                    "phase": phase.value,
                    "operation_id": op,
                }
            delay = 1.0
            while receipt.status == "PENDING" and time.monotonic() < until:
                if (receipt.phase, receipt.operation_id, receipt.parents) != (phase, op, parents):
                    raise ValueError("pending response belongs to another request")
                with workflow_stage(phase.value + ".wait"):
                    time.sleep(min(delay, max(0.0, until - time.monotonic())))
                with workflow_stage(phase.value + ".lookup"):
                    receipt = driver.lookup(phase, prior) or receipt
                delay = min(30.0, delay * 2)
        if (receipt.phase, receipt.operation_id, receipt.parents) != (phase, op, parents):
            raise ValueError("response does not bind the exact phase and predecessor receipts")
        if receipt.status == "UNAVAILABLE" and absent:
            return {"status": receipt.status, "phase": phase.value, "operation_id": op}
        if receipt.status == "SUCCEEDED":
            with workflow_stage(phase.value + ".verify"):
                verifier.verify(receipt, prior)
        journal.phase(phase, op, claim=True)
        journal.save(receipt)
        if receipt.status != "SUCCEEDED":
            return {"status": receipt.status, "phase": phase.value, "operation_id": op}
        prior += (receipt,)
    with workflow_stage("compare"):
        result = verifier.result(screened)
    result.update(
        status="DC_REJECTED" if screened else "COMPLETE",
        campaign_id=manifest.campaign_id,
        candidate_id=manifest.candidate_id,
        receipts={r.phase.value: r.evidence.sha256 for r in prior if r.evidence},
        operations={r.phase.value: r.operation_id for r in prior},
        screen=list(screened),
    )
    result["snapshot_sha256"] = hashlib.sha256(_wire(result)).hexdigest()
    journal.result(result)
    return {**result, "cache_hit": False}
