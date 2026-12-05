"""Measure campaign work and reuse content-verified terminal reports within one journal."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import perf_counter_ns
from typing import Any, Literal, Self

from pydantic import TypeAdapter, model_validator

from cadence_mcp_bridge.analysis_store import MAX_RECORDS, AnalysisStore
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.native_service import NativeOperationService
from cadence_mcp_bridge.operator_operations import OperationRejected
from cadence_mcp_bridge.result_reports import ResultReport, capture, conditions_digest
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest

Phase = Literal[
    "plan",
    "remote",
    "source",
    "copy",
    "netlist",
    "simulate",
    "extract",
    "report",
    "orchestration",
    "lookup",
    "geometry",
    "dc_op",
    "ac",
]


def _wire(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def response_size(
    payload: object,
    *,
    actual_output_tokens: int | None = None,
) -> dict[str, int | None]:
    """Canonical JSON body size, excluding framing. Token proxy uses four UTF-8 bytes/token."""
    if actual_output_tokens is not None and (
        type(actual_output_tokens) is not int or actual_output_tokens < 0
    ):
        raise ValueError("provider token counts must be nonnegative integers")
    encoded = _wire(payload)
    return {
        "response_utf8_bytes": len(encoded),
        "response_characters": len(encoded.decode("utf-8")),
        "estimated_output_tokens_4_bytes_each": math.ceil(len(encoded) / 4),
        "actual_output_tokens": actual_output_tokens,
    }


@dataclass
class CostMeter:
    """Per request. Nested phases are inclusive and should not be summed for wall time."""

    started_ns: int = field(default_factory=perf_counter_ns)
    elapsed_ns: Counter[str] = field(default_factory=Counter)
    counts: Counter[str] = field(default_factory=Counter)
    retry_reasons: Counter[str] = field(default_factory=Counter)

    @contextmanager
    def phase(self, name: Phase) -> Iterator[None]:
        start = perf_counter_ns()
        try:
            yield
        finally:
            self.elapsed_ns[name] += perf_counter_ns() - start

    def charge(
        self,
        *,
        remote_calls: int = 0,
        ocean_starts: int = 0,
        spectre_starts: int = 0,
        reservations: int = 0,
        hashed_bytes: int = 0,
        cache_hits: int = 0,
        cache_misses: int = 0,
        retry_reason: str | None = None,
    ) -> None:
        increments = {
            "remote_calls": remote_calls,
            "ocean_starts": ocean_starts,
            "spectre_starts": spectre_starts,
            "reservations": reservations,
            "hashed_bytes": hashed_bytes,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
        }
        if any(type(value) is not int or value < 0 for value in increments.values()):
            raise ValueError("cost increments must be nonnegative integers")
        self.counts.update(increments)
        if retry_reason is not None:
            self.retry_reasons[retry_reason] += 1

    def snapshot(self) -> dict[str, Any]:
        return {
            "wall_ns": perf_counter_ns() - self.started_ns,
            "phase_ns": dict(self.elapsed_ns),
            "counts": dict(self.counts),
            "retry_reasons": dict(self.retry_reasons),
        }


def compact_report(
    report: ResultReport,
    *,
    baseline: ResultReport | None = None,
) -> dict[str, Any]:
    """Path-free, retained scalar read. Compact deltas require exact report conditions."""
    if baseline is not None and conditions_digest(baseline) != conditions_digest(report):
        raise OperationRejected("report_conditions_mismatch")
    rows = []
    for i, metric in enumerate(report.metrics):
        row = metric.model_dump(mode="json", exclude_none=True)
        if baseline is not None:
            before = baseline.metrics[i].value
            row["delta"] = (
                metric.value - before if metric.value is not None and before is not None else None
            )
        rows.append(row)
    return {
        "status": "SUCCEEDED",
        "execution_id": report.operation_id,
        "plan_sha256": report.plan.plan_sha256,
        "metrics": rows,
        "artifact": {
            "execution_input_sha256": report.execution_input_sha256,
            "extraction_receipt_sha256": report.extraction_receipt_sha256,
            "frame_sha256": report.frame_sha256,
        },
        "new_simulations": 0,
        "new_reservations": 0,
    }


def result_digest(report: ResultReport) -> str:
    """The reader's original authenticated content, independent of report capture time."""
    payload = _wire(report.model_dump(mode="json", exclude={"captured_at_utc"}))
    return hashlib.sha256(payload).hexdigest()


class ExperimentEvidence(VariableModel):
    """Produced after physical verification by the trusted adapter, never an execution grant.

    The netlisted DUT revision and the original, detached and effective input identities
    come from the verified native handoff. Raw effective-input equality is intentionally
    conservative. A display-only plan cannot supply these fields.
    """

    schema_version: Literal[1] = 1
    saved_dut_sha256: Digest
    reopened_dut_sha256: Digest
    netlisted_dut_sha256: Digest
    save_receipt_sha256: Digest
    reopen_receipt_sha256: Digest
    netlist_receipt_sha256: Digest
    effective_input_sha256: Digest
    electrical_topology_sha256: Digest
    applied_device_values_sha256: Digest
    model_closure_corner_sha256: Digest
    simulator_version_sha256: Digest
    solver_options_sha256: Digest
    metric_definitions_sha256: Digest
    report_conditions_sha256: Digest
    resource_domain_sha256: Digest
    ledger_ref: LogicalId

    @model_validator(mode="after")
    def verified_revision(self) -> Self:
        if len({self.saved_dut_sha256, self.reopened_dut_sha256, self.netlisted_dut_sha256}) != 1:
            raise ValueError("saved, reopened, and netlisted physical revisions differ")
        return self

    @property
    def experiment_key(self) -> str:
        # Keep distinct physical receipts for each verification. Only after the three
        # physical revision checks may identical complete inputs/conditions share results.
        fields = self.model_dump(
            exclude={
                "save_receipt_sha256",
                "reopen_receipt_sha256",
                "netlist_receipt_sha256",
                "saved_dut_sha256",
                "reopened_dut_sha256",
                "netlisted_dut_sha256",
            }
        )
        return hashlib.sha256(_wire(fields)).hexdigest()


_CACHE = "prelayout_retained_reports_v1"


class ExperimentCache:
    """Index verified reports beside their original immutable, successful native admissions.

    Keep instance private to the operator-bound context. Same-ID replay never falls
    back to a different execution. Cross-experiment lookup does not admit the caller ID.
    """

    def __init__(self, store: AnalysisStore):
        self.store = store

    async def capture_result(
        self,
        native: NativeOperationService,
        operation_id: str,
        plan_sha256: str,
        evidence: ExperimentEvidence,
    ) -> ResultReport:
        """Authenticate the original terminal and result through the ordinary retained reader."""
        if self.store.path != native.lifecycle.store.path:
            raise OperationRejected("experiment_journal_mismatch")
        report = await capture(native, operation_id, plan_sha256)
        self._record_verified(report, evidence)
        return report

    def _record_verified(self, report: ResultReport, evidence: ExperimentEvidence) -> None:
        """Called only by the operator adapter on a verified ResultReport from capture()."""
        if (
            report.execution_input_sha256,
            conditions_digest(report),
            report.plan.resource_domain_sha256,
            report.plan.ledger_ref,
        ) != (
            evidence.effective_input_sha256,
            evidence.report_conditions_sha256,
            evidence.resource_domain_sha256,
            evidence.ledger_ref,
        ):
            raise OperationRejected("experiment_report_evidence_mismatch")
        # Capture time is metadata. The original authenticated result content is immutable.
        entry = (
            report.operation_id,
            report.plan.plan_sha256,
            evidence.experiment_key,
            canonical_digest(evidence),
            result_digest(report),
        )
        with self.store.connection(create=False) as conn:
            record = self.store._read_operation(conn, report.operation_id)
            if record.progress.phase != "SUCCEEDED" or record.plan != report.plan:
                raise OperationRejected("experiment_requires_successful_admission")
            self.store._lifecycle_capacity(conn)
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {_CACHE} "
                "(operation_id TEXT PRIMARY KEY, plan TEXT NOT NULL, "
                "experiment TEXT NOT NULL, proof TEXT NOT NULL, result TEXT NOT NULL)"
            )
            conn.execute(f"CREATE INDEX IF NOT EXISTS prelayout_experiment ON {_CACHE}(experiment)")
            prior = conn.execute(
                f"SELECT * FROM {_CACHE} WHERE operation_id=?",
                (report.operation_id,),
            ).fetchone()
            if prior is not None:
                if prior != entry:
                    raise OperationRejected("experiment_immutable_result_conflict")
                return
            if conn.execute(f"SELECT count(*) FROM {_CACHE}").fetchone()[0] >= MAX_RECORDS:
                raise OperationRejected("experiment_index_capacity")
            conn.execute(f"INSERT INTO {_CACHE} VALUES(?,?,?,?,?)", entry)

    def lookup(
        self,
        operation_id: str,
        evidence: ExperimentEvidence,
        *,
        expected_plan_sha256: str,
    ) -> dict[str, Any] | None:
        """Only returns a provenance pointer; original contents use the authenticated read path."""
        TypeAdapter(OperationId).validate_python(operation_id)
        TypeAdapter(Digest).validate_python(expected_plan_sha256)
        if not self.store.path.exists():
            return None
        with self.store.connection(create=False, read_only=True) as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (_CACHE,),
            ).fetchone():
                return None
            admission = conn.execute(
                "SELECT plan_hash FROM admissions WHERE operation_id=?",
                (operation_id,),
            ).fetchone()
            if admission and admission[0] != expected_plan_sha256:
                raise OperationRejected("experiment_operation_plan_conflict")
            if admission:
                row = conn.execute(
                    f"SELECT * FROM {_CACHE} WHERE operation_id=?",
                    (operation_id,),
                ).fetchone()
                if row and (row[2], row[3]) != (
                    evidence.experiment_key,
                    canonical_digest(evidence),
                ):
                    raise OperationRejected("experiment_operation_proof_conflict")
                reuse = "same_id"
            else:
                if not self.store.native_sweep_identity_available(conn, operation_id):
                    return None
                row = conn.execute(
                    f"SELECT * FROM {_CACHE} WHERE experiment=? ORDER BY rowid LIMIT 1",
                    (evidence.experiment_key,),
                ).fetchone()
                reuse = "identical_experiment"
            if not row:
                return None
            source = self.store._read_operation(conn, row[0])
            if source.progress.phase != "SUCCEEDED" or source.plan.plan_sha256 != row[1]:
                raise OperationRejected("experiment_index_source_invalid")
            return {
                "reuse": reuse,
                "execution_id": row[0],
                "plan_sha256": row[1],
                "terminal_receipt_sha256": source.progress.provider_receipt_sha256,
                "result_content_sha256": row[4],
                "experiment_sha256": row[2],
                "original_evidence_sha256": row[3],
                "requested_evidence_sha256": canonical_digest(
                    evidence,
                ),
                "new_simulations": 0,
                "new_reservations": 0,
            }
