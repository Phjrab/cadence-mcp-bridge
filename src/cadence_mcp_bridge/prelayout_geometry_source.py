"""Verify an operator-pinned, already completed geometry operation from local originals.

The catalog belongs to the operator. Campaign requests carry no paths or runner
code. This transport only reads existing files, including at its submit entry.

Each physical receipt contains the corresponding PrelayoutObservation or
PrelayoutNetlistReceipt fields, excluding its own digest, plus SUCCEEDED
status and previous_receipt_sha256. Baseline starts with a null predecessor,
saved points to baseline, reopen to saved, and both netlists to reopen. The
terminal carries digests of the original five receipts and the owned binding.
The loader hashes original bytes before constructing the native verifier's
typed projections. Historical writers with a different receipt format require
their own authenticated reader.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel

from cadence_mcp_bridge._native_rendering import partition_input
from cadence_mcp_bridge.domain_provisioning import _closed_document
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.parameter_changes import _width_options
from cadence_mcp_bridge.prelayout_campaign import StageRequest, StageResult
from cadence_mcp_bridge.prelayout_hypothesis import VerifiedSizingEvidence
from cadence_mcp_bridge.prelayout_native import (
    Analysis,
    PrelayoutNativeRegistration,
    PrelayoutNetlistReceipt,
    PrelayoutObservation,
    PrelayoutOwnedBinding,
    PrelayoutStageEnrollment,
    Properties,
    _mask_one_device,
    compile_search_candidate,
    verify_prelayout_candidate,
)
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_search import SearchDefinition
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest


class GeometryModeSource(VariableModel):
    original_input: ReportLeaf
    candidate_input: ReportLeaf
    receipt: ReportLeaf


class GeometrySource(VariableModel):
    schema_version: Literal[1] = 1
    request: ReportLeaf
    enrollment: ReportLeaf
    registration: ReportLeaf
    child: ReportLeaf
    binding: ReportLeaf
    preservation: ReportLeaf
    baseline: ReportLeaf
    saved: ReportLeaf
    reopened: ReportLeaf
    dc: GeometryModeSource
    ac: GeometryModeSource
    terminal: ReportLeaf


class GeometryTerminal(VariableModel):
    """Successful physical operation witness. Receipt references address original bytes."""

    status: Literal["VERIFIED"]
    operation_id: OperationId
    owned_copy_operation_id: OperationId
    request_sha256: Digest
    scope_sha256: Digest
    plan_sha256: Digest
    runner_sha256: Digest
    registration_sha256: Digest
    child_sha256: Digest
    binding_sha256: Digest
    source_preservation_sha256: Digest
    baseline_receipt_sha256: Digest
    saved_receipt_sha256: Digest
    reopened_receipt_sha256: Digest
    dc_receipt_sha256: Digest
    ac_receipt_sha256: Digest


class GeometryAnalysisEvidence(VariableModel):
    operation_id: OperationId
    candidate_id: LogicalId
    conditions_sha256: Digest
    saved_revision_sha256: Digest
    testbench_revision_sha256: Digest
    save_receipt_sha256: Digest
    reopen_receipt_sha256: Digest
    netlist_receipt_sha256: Digest
    analysis: Analysis
    diagnostic_input_sha256: Digest
    geometry_artifact_sha256: Digest
    electrical_topology_sha256: Digest
    applied_device_values_sha256: Digest


class _StaticTopology(VariableModel):
    version: Literal[1] = 1
    statements: tuple[str, ...]


class _AppliedValues(VariableModel):
    version: Literal[1] = 1
    devices: dict[str, Properties]


def _static_topology(registration: PrelayoutNativeRegistration, actual: bytes) -> str:
    """Hash ordered static statements with only registered MOS options masked.

    The stock parser preserves scope and port order. The verified deck's source/load
    and DUT calls remain in this projection. Full directives and unmasked MOS options
    are independently retained through the raw effective-input SHA.
    """
    _, _, _, static = partition_input(actual)  # type: ignore[no-untyped-call]
    projected: list[str] | None = None
    for route in registration.devices:
        path = route.target.netlist_path
        rows, _ = _width_options(static, path, registered=route.target)
        if projected is None:
            projected = rows
        else:
            _mask_one_device(projected, rows, path)
    assert projected is not None
    return canonical_digest(_StaticTopology(statements=tuple(projected)))


def _json_leaf[T: BaseModel](model: type[T], ref: ReportLeaf) -> T:
    raw = _read_op_artifact(ref.path, ref.sha256, limit=1 << 20)
    _closed_document(raw, max_bytes=1 << 20)
    return model.model_validate_json(raw)


def _physical_receipt[T: (PrelayoutObservation, PrelayoutNetlistReceipt)](
    model: type[T], ref: ReportLeaf, predecessor: str | None
) -> T:
    # The native receipt cannot contain its own SHA. Supply only that derived field
    # after validating the original bytes and the producer's positive completion edge.
    raw = _read_op_artifact(ref.path, ref.sha256, limit=1 << 19)
    _closed_document(raw, max_bytes=1 << 19)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.pop("status", None) != "SUCCEEDED":
        raise ValueError("missing successful geometry receipt")
    if "previous_receipt_sha256" not in data or data.pop("previous_receipt_sha256") != predecessor:
        raise ValueError("geometry receipt predecessor mismatch")
    if "receipt_sha256" in data:
        raise ValueError("geometry receipt cannot self-assert its digest")
    data["receipt_sha256"] = ref.sha256
    return model.model_validate_json(json.dumps(data, allow_nan=False))


class _VerifiedGeometry(VariableModel):
    enrollment: PrelayoutStageEnrollment
    result: StageResult
    dc: GeometryAnalysisEvidence
    ac: GeometryAnalysisEvidence


class RetainedGeometryTransport:
    """Cache verified immutable geometry evidence within the current process."""

    def __init__(self, definition: SearchDefinition, sources: Mapping[str, GeometrySource]):
        if len(sources) > 16:
            raise ValueError("retained geometry catalog exceeds bounded campaign")
        self._definition = SearchDefinition.model_validate_json(definition.model_dump_json())
        self._sources = {
            key: GeometrySource.model_validate_json(source.model_dump_json())
            for key, source in sources.items()
        }
        self._verified: dict[str, _VerifiedGeometry] = {}

    def _verify(self, operation_id: str) -> _VerifiedGeometry:
        if operation_id in self._verified:
            return self._verified[operation_id]
        source = self._sources.get(operation_id)
        if source is None:
            raise ValueError("no retained geometry for the requested operation")
        request = _json_leaf(StageRequest, source.request)
        enrolled = _json_leaf(PrelayoutStageEnrollment, source.enrollment)
        registration = _json_leaf(PrelayoutNativeRegistration, source.registration)
        child = _json_leaf(RevisionBinding, source.child)
        binding = _json_leaf(PrelayoutOwnedBinding, source.binding)
        plan = compile_search_candidate(registration, child, self._definition, request.candidate)
        if (
            request.phase != "geometry"
            or request.predecessors
            or (
                enrolled.phase,
                enrolled.operation_id,
                enrolled.campaign_id,
                enrolled.request_sha256,
            )
            != (request.phase, request.operation_id, request.campaign_id, canonical_digest(request))
            or request.definition_sha256 != canonical_digest(self._definition)
            or request.conditions_sha256 != self._definition.conditions_sha256
            or (operation_id, enrolled.scope_sha256, enrolled.plan_sha256)
            != (binding.operation_id, binding.scope_sha256, plan.plan_sha256)
            or request.operation_id != operation_id
            or binding.source_preservation_sha256 != source.preservation.sha256
        ):
            raise ValueError("geometry source, plan or stage identity mismatch")
        terminal = _json_leaf(GeometryTerminal, source.terminal)
        expected = GeometryTerminal(
            status="VERIFIED",
            operation_id=request.operation_id,
            owned_copy_operation_id=binding.owned_copy_operation_id,
            request_sha256=enrolled.request_sha256,
            scope_sha256=binding.scope_sha256,
            plan_sha256=plan.plan_sha256,
            runner_sha256=enrolled.runner_sha256,
            registration_sha256=canonical_digest(registration),
            child_sha256=canonical_digest(child),
            binding_sha256=canonical_digest(binding),
            source_preservation_sha256=binding.source_preservation_sha256,
            baseline_receipt_sha256=source.baseline.sha256,
            saved_receipt_sha256=source.saved.sha256,
            reopened_receipt_sha256=source.reopened.sha256,
            dc_receipt_sha256=source.dc.receipt.sha256,
            ac_receipt_sha256=source.ac.receipt.sha256,
        )
        if terminal != expected:
            raise ValueError("original geometry terminal differs from enrolled custody")
        if not _read_op_artifact(
            source.preservation.path, source.preservation.sha256, limit=1 << 20
        ):
            raise ValueError("empty source preservation evidence")
        baseline = _physical_receipt(PrelayoutObservation, source.baseline, None)
        saved = _physical_receipt(PrelayoutObservation, source.saved, source.baseline.sha256)
        reopened = _physical_receipt(PrelayoutObservation, source.reopened, source.saved.sha256)

        def netlist(
            mode: Analysis, leaf: GeometryModeSource
        ) -> tuple[PrelayoutNetlistReceipt, bytes, bytes]:
            receipt = _physical_receipt(
                PrelayoutNetlistReceipt, leaf.receipt, source.reopened.sha256
            )
            if receipt.analysis != mode:
                raise ValueError("geometry analysis source modes exchanged")
            reader = _read_op_artifact
            return (
                receipt,
                reader(leaf.original_input.path, leaf.original_input.sha256, limit=1 << 18),
                reader(leaf.candidate_input.path, leaf.candidate_input.sha256, limit=1 << 18),
            )

        dc, ac = netlist("dc", source.dc), netlist("ac", source.ac)
        verify_prelayout_candidate(registration, plan, binding, baseline, saved, reopened, (dc, ac))
        artifact = canonical_digest(source)
        applied = canonical_digest(_AppliedValues(devices=reopened.devices))

        def evidence(receipt: PrelayoutNetlistReceipt, actual: bytes) -> GeometryAnalysisEvidence:
            return GeometryAnalysisEvidence(
                operation_id=request.operation_id,
                candidate_id=request.candidate.candidate_id,
                conditions_sha256=request.conditions_sha256,
                saved_revision_sha256=saved.revision_sha256,
                testbench_revision_sha256=reopened.testbench_revision_sha256,
                save_receipt_sha256=saved.receipt_sha256,
                reopen_receipt_sha256=reopened.receipt_sha256,
                netlist_receipt_sha256=receipt.receipt_sha256,
                analysis=receipt.analysis,
                diagnostic_input_sha256=receipt.input_sha256,
                geometry_artifact_sha256=artifact,
                electrical_topology_sha256=_static_topology(registration, actual),
                applied_device_values_sha256=applied,
            )

        result = StageResult(
            operation_id=request.operation_id,
            request_sha256=enrolled.request_sha256,
            status="SUCCEEDED",
            artifact_sha256=artifact,
            source_execution_id=binding.operation_id,
            verified_geometry=(
                VerifiedSizingEvidence(
                    physical_revision_sha256=saved.revision_sha256,
                    original_save_sha256=saved.receipt_sha256,
                    independent_reopen_sha256=reopened.receipt_sha256,
                    observed_device_values_sha256=applied,
                    diagnostic_dc_input_sha256=dc[0].input_sha256,
                    diagnostic_ac_input_sha256=ac[0].input_sha256,
                )
                if request.hypothesis_sha256
                else None
            ),
        )
        verified = _VerifiedGeometry(
            enrollment=enrolled, result=result, dc=evidence(dc[0], dc[2]), ac=evidence(ac[0], ac[2])
        )
        self._verified[operation_id] = verified
        return verified

    def lookup(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult | None:
        if request.operation_id not in self._sources:
            return None
        original = self._verify(request.operation_id)
        if (
            original.enrollment != enrollment
            or canonical_digest(request) != original.result.request_sha256
        ):
            raise ValueError("retained physical geometry belongs to another enrolled request")
        return original.result.model_copy(deep=True)

    def preflight(self, enrollment: PrelayoutStageEnrollment, request: StageRequest) -> bool:
        return self.lookup(enrollment, request) is not None

    def submit_once(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult:
        original = self.lookup(enrollment, request)
        if original is None:
            raise ValueError("no retained physical operation; geometry import cannot execute")
        return original

    def analysis_evidence(
        self, geometry_op_id: str, phase: Literal["dc", "dc_op", "ac"]
    ) -> GeometryAnalysisEvidence:
        if phase not in ("dc", "dc_op", "ac"):
            raise ValueError("geometry analysis evidence requires DC or AC")
        verified = self._verify(geometry_op_id)
        return verified.ac if phase == "ac" else verified.dc
