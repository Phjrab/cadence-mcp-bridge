"""Analysis-stage transport over the registered native lifecycle and retained readers."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Mapping
from hashlib import sha256
from typing import Literal

from pydantic import Field, model_validator

from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.native_service import NativeOperationQuery, NativeOperationService
from cadence_mcp_bridge.operator_operations import OperationPlan, OperationProgress
from cadence_mcp_bridge.prelayout_campaign import StageRequest, StageResult
from cadence_mcp_bridge.prelayout_input_join import ExecutedInputJoin
from cadence_mcp_bridge.prelayout_metrics import ExperimentCache, ExperimentEvidence, result_digest
from cadence_mcp_bridge.prelayout_native import (
    PrelayoutNativeStageTransport,
    PrelayoutStageEnrollment,
)
from cadence_mcp_bridge.prelayout_timing import active_fixed_trace
from cadence_mcp_bridge.research_measurements import (
    AcGainDefinition,
    DeviceOpQuery,
    DeviceOpSourceBinding,
    OpField,
    capture_ac_gain,
    capture_device_operating_points,
)
from cadence_mcp_bridge.result_reports import ResultReport, conditions_digest
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest


class ScalarSelector(VariableModel):
    kind: Literal["node_voltage", "delivered_power", "voltage_gain_db"]
    signal: LogicalId | None = None
    frequency_hz: float | None = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def coordinates(self) -> ScalarSelector:
        ac = self.kind == "voltage_gain_db"
        if (self.frequency_hz is not None) != ac or (self.signal is None) != ac:
            raise ValueError("DC selectors need a signal; AC selectors need a frequency")
        return self


class FailureCause(VariableModel):
    failure: Literal["solver_nonconvergence"]
    execution_input_sha256: Digest
    solver_diagnostic_sha256: Digest


class FailedTerminalEvent(VariableModel):
    schema_version: Literal[1]
    operation_id: OperationId
    plan_sha256: Digest
    revision: int = Field(ge=1, le=64)
    previous_sha256: Digest
    phase: Literal["FAILED"]
    evidence_sha256: Digest


class CandidateLocalFailure(VariableModel):
    """Separate original evidence. The stock generic failure event cannot satisfy this join."""

    event: FailedTerminalEvent
    cause: FailureCause

    @model_validator(mode="after")
    def event_commits_cause(self) -> CandidateLocalFailure:
        if self.event.evidence_sha256 != canonical_digest(self.cause):
            raise ValueError("native terminal event does not commit this solver diagnostic")
        return self

    def matches(self, operation_id: str, slot: AnalysisSlot, progress: OperationProgress) -> bool:
        return (
            self.event.operation_id,
            self.event.plan_sha256,
            self.event.phase,
            self.event.revision,
            canonical_digest(self.event),
            self.cause.execution_input_sha256,
        ) == (
            operation_id,
            slot.plan.plan_sha256,
            progress.phase,
            progress.remote_revision,
            progress.provider_receipt_sha256,
            slot.evidence.effective_input_sha256,
        )


class OpSelector(VariableModel):
    instance_path: str = Field(min_length=1, max_length=160)
    field: OpField


class AnalysisSlot(VariableModel):
    """Operator-side slot created after an independently verified geometry handoff."""

    request_sha256: Digest
    geometry_receipt_sha256: Digest
    plan: OperationPlan
    evidence: ExperimentEvidence
    input_join: ExecutedInputJoin | None = None
    scalars: dict[LogicalId, ScalarSelector] = Field(default_factory=dict, max_length=64)
    op_fields: dict[LogicalId, OpSelector] = Field(default_factory=dict, max_length=448)
    op_registration: LogicalId | None = None
    ac: AcGainDefinition | None = None
    crossings: dict[LogicalId, Literal["bandwidth", "unity_gain_frequency"]] = Field(
        default_factory=dict, max_length=2
    )

    @model_validator(mode="after")
    def consistent(self) -> AnalysisSlot:
        if self.input_join and self.evidence.effective_input_sha256 != (
            self.input_join.executed_sha256 or self.input_join.normalized.sha256
        ):
            raise ValueError("experiment input differs from enrolled native input evidence")
        if self.plan.analysis not in ("dc", "ac") or (
            self.plan.resource_domain_sha256,
            self.plan.ledger_ref,
        ) != (self.evidence.resource_domain_sha256, self.evidence.ledger_ref):
            raise ValueError("analysis slot resource domain mismatch")
        if (
            self.plan.analysis != "dc"
            and self.op_fields
            or self.op_fields
            and not self.op_registration
        ):
            raise ValueError("OP selectors need a registered DC reader")
        if self.crossings and (self.ac is None or self.plan.analysis != "ac"):
            raise ValueError("crossings need a registered AC spectrum")
        if self.scalars.keys() & self.crossings.keys():
            raise ValueError("metric names must be unique")
        if any(
            (s.kind == "voltage_gain_db") != (self.plan.analysis == "ac")
            for s in self.scalars.values()
        ):
            raise ValueError("scalar selectors differ from the fixed analysis")
        return self


def _scalars(slot: AnalysisSlot, report: ResultReport) -> dict[str, float]:
    values: dict[str, float] = {}
    for name, selector in slot.scalars.items():
        rows = [
            r
            for r in report.metrics
            if (r.kind, r.signal_id) == (selector.kind, selector.signal)
            and (
                r.frequency_hz == selector.frequency_hz
                or (
                    r.frequency_hz is not None
                    and selector.frequency_hz is not None
                    and math.isclose(r.frequency_hz, selector.frequency_hz, rel_tol=1e-12)
                )
            )
        ]
        if len(rows) != 1 or rows[0].value is None:
            continue
        values[name] = rows[0].value
    return values


def _scientific_plan(plan: OperationPlan) -> tuple[object, ...]:
    return (
        plan.analysis,
        plan.request.design_id,
        plan.request.analysis_id,
        plan.request.values,
        plan.pdk_sha256,
        plan.design_sha256,
        plan.runner_sha256,
        plan.environment_sha256,
        plan.resource_domain_sha256,
        plan.ledger_ref,
    )


class NativeAnalysisTransport:
    """Geometry uses the sole writer. DC/AC use its certified owned revision's normal grant."""

    def __init__(
        self,
        geometry: PrelayoutNativeStageTransport,
        slots: Mapping[str, tuple[AnalysisSlot, NativeOperationService]],
        op_sources: Mapping[str, DeviceOpSourceBinding],
        candidate_failures: Mapping[str, CandidateLocalFailure] | None = None,
        verify_geometry: Callable[[str], None] | None = None,
    ) -> None:
        self.geometry = geometry
        self.slots = slots
        self.op_sources = op_sources
        self.candidate_failures = candidate_failures or {}
        self.verify_geometry = verify_geometry

    def _slot(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> tuple[AnalysisSlot, NativeOperationService]:
        slot, native = self.slots[request.operation_id]
        if (
            (
                enrollment.scope_sha256,
                enrollment.plan_sha256,
                enrollment.runner_sha256,
                enrollment.request_sha256,
                slot.request_sha256,
                enrollment.operation_id,
                enrollment.phase,
            )
            != (
                canonical_digest(slot),
                slot.plan.plan_sha256,
                slot.plan.runner_sha256,
                canonical_digest(request),
                canonical_digest(request),
                request.operation_id,
                request.phase,
            )
            or enrollment.campaign_id != request.campaign_id
            or len(request.predecessors) != (1 if request.phase == "dc_op" else 2)
            or request.predecessors[0] != slot.geometry_receipt_sha256
        ):
            raise ValueError("analysis does not bind this candidate and original geometry receipt")
        if (request.phase, slot.plan.analysis) not in (("dc_op", "dc"), ("ac", "ac")):
            raise ValueError("analysis phase does not match fixed plan")
        if self.verify_geometry is not None:
            self.verify_geometry(request.operation_id)
        native.current()
        return slot, native

    def preflight(self, enrollment: PrelayoutStageEnrollment, request: StageRequest) -> bool:
        if request.phase == "geometry":
            return self.geometry.preflight(enrollment, request)
        if request.operation_id not in self.slots:
            return False
        slot, native = self._slot(enrollment, request)
        return asyncio.run(native.plan(slot.plan.request)).plan == slot.plan

    def lookup(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult | None:
        if request.phase == "geometry":
            return self.geometry.lookup(enrollment, request)
        slot, native = self._slot(enrollment, request)
        return asyncio.run(self._observe(slot, native, request, submit=False))

    def submit_once(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult:
        if request.phase == "geometry":
            return self.geometry.submit_once(enrollment, request)
        slot, native = self._slot(enrollment, request)
        result = asyncio.run(self._observe(slot, native, request, submit=True))
        assert result is not None
        return result

    async def _observe(
        self,
        slot: AnalysisSlot,
        native: NativeOperationService,
        request: StageRequest,
        *,
        submit: bool,
    ) -> StageResult | None:
        journal = native.lifecycle.store
        cache = ExperimentCache(journal)
        join = slot.input_join
        prospective = join is not None and join.executed_sha256 is None
        match = (
            None
            if prospective
            else cache.lookup(
                request.operation_id, slot.evidence, expected_plan_sha256=slot.plan.plan_sha256
            )
        )
        trace = active_fixed_trace()
        if trace is not None and not prospective:
            trace.cache_lookup(match is not None)
        rid = request.operation_id if match is None else str(match["execution_id"])
        plan = slot.plan.plan_sha256 if match is None else str(match["plan_sha256"])
        query = NativeOperationQuery(operation_id=rid, expected_plan_sha256=plan)
        if match is None:
            admitted = False
            if journal.path.exists():
                with journal.connection(create=False, read_only=True) as db:
                    admitted = (
                        db.execute(
                            "SELECT 1 FROM admissions WHERE operation_id=?", (rid,)
                        ).fetchone()
                        is not None
                    )
            if not admitted and not submit:
                return None
            status = await native.observe(query, None if admitted else slot.plan.request)
            phase = status.progress.phase
            if phase != "SUCCEEDED":
                cause = self.candidate_failures.get(rid)
                if (
                    phase == "FAILED"
                    and cause is not None
                    and cause.matches(rid, slot, status.progress)
                ):
                    return StageResult(
                        operation_id=rid,
                        request_sha256=slot.request_sha256,
                        status="CANDIDATE_FAILED",
                        reason=cause.cause.failure,
                        artifact_sha256=status.progress.provider_receipt_sha256,
                    )
                disposition: Literal["PENDING", "UNKNOWN", "EXTRACTION_FAILED"] = "PENDING"
                if phase == "EXTRACTION_FAILED":
                    disposition = "EXTRACTION_FAILED"
                elif phase in ("UNKNOWN_OUTCOME", "FAILED", "CANCELLED"):
                    # Generic FAILED has no authenticated candidate-local cause. Keep the ID.
                    disposition = "UNKNOWN"
                return StageResult(
                    operation_id=rid,
                    request_sha256=slot.request_sha256,
                    status=disposition,
                    reason=phase,
                    artifact_sha256=status.progress.provider_receipt_sha256,
                )
            from cadence_mcp_bridge.result_reports import capture

            report = await capture(native, rid, plan)
        else:
            from cadence_mcp_bridge.result_reports import capture

            report = await capture(native, rid, plan)
            if result_digest(report) != match["result_content_sha256"]:
                raise ValueError("recaptured result differs from original indexed content")
        evidence = slot.evidence
        if join is not None:
            if report.plan.analysis not in ("dc", "ac"):
                raise ValueError("native input join requires a DC or AC report")
            try:
                join.verify(
                    report.plan.analysis, report.execution_input_sha256, evidence.saved_dut_sha256
                )
            except FileNotFoundError:
                return StageResult(
                    operation_id=request.operation_id,
                    request_sha256=slot.request_sha256,
                    status="EXTRACTION_FAILED",
                    artifact_sha256=report.extraction_receipt_sha256,
                    reason="awaiting retained execution input witness",
                )
            projected = report.model_copy(
                update={"execution_input_sha256": evidence.effective_input_sha256}
            )
            if conditions_digest(projected) != evidence.report_conditions_sha256:
                raise ValueError("execution differs from enrolled measurement conditions")
            evidence = evidence.model_copy(
                update={
                    "effective_input_sha256": report.execution_input_sha256,
                    "report_conditions_sha256": conditions_digest(report),
                }
            )
        if _scientific_plan(report.plan) != _scientific_plan(slot.plan) or (
            report.execution_input_sha256,
            conditions_digest(report),
        ) != (
            evidence.effective_input_sha256,
            evidence.report_conditions_sha256,
        ):
            raise ValueError("authenticated result differs from the verified input and conditions")
        if match is None:
            cache._record_verified(report, evidence)
        metrics = _scalars(slot, report)
        missing = sorted(slot.scalars.keys() - metrics.keys())
        op: dict[str, float] = {}
        proofs = [report.extraction_receipt_sha256, report.frame_sha256]
        if slot.op_fields and slot.op_registration:
            observed = capture_device_operating_points(
                native,
                DeviceOpQuery(
                    operation_id=rid,
                    expected_plan_sha256=plan,
                    registration_id=slot.op_registration,
                ),
                source=self.op_sources.get(rid),
            )
            if observed["status"] == "AVAILABLE":
                data = observed["measurement"]
                if (data["operation_id"], data["plan_sha256"], data["execution_input_sha256"]) != (
                    rid,
                    plan,
                    report.execution_input_sha256,
                ):
                    raise ValueError("retained OP evidence does not match DC")
                cells = {(r["instance_path"], r["field"]): r["value"] for r in data["measurements"]}
                for name, target in slot.op_fields.items():
                    value = cells.get((target.instance_path, target.field))
                    if value is not None:
                        op[name] = value
                proofs.append(data["op_frame_sha256"])
            missing.extend(sorted(slot.op_fields.keys() - op.keys()))
        if slot.crossings and slot.ac:
            gain = await capture_ac_gain(native, rid, plan, slot.ac)
            if gain["conditions_sha256"] != conditions_digest(report):
                raise ValueError("retained spectrum conditions do not match AC")
            for name, crossing in slot.crossings.items():
                value = gain["measurement"].get(crossing, {}).get("value")
                if value is not None:
                    metrics[name] = value
            proofs.append(gain["spectrum_sha256"])
        return StageResult(
            operation_id=request.operation_id,
            source_execution_id=rid,
            request_sha256=slot.request_sha256,
            status="EXTRACTION_FAILED" if missing else "SUCCEEDED",
            artifact_sha256=sha256("".join(proofs).encode("ascii")).hexdigest(),
            metrics=metrics,
            op=op,
            reason=(
                ("missing retained selectors: " + ", ".join(missing))[:512]
                if missing
                else str(match["reuse"])
                if match
                else "measured"
            ),
        )
