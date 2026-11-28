"""Load an isolated operator campaign from a content-pinned local catalog."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.candidate_cli import read_candidate_document
from cadence_mcp_bridge.config import BridgeConfig
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.native_service import NativeOperationService
from cadence_mcp_bridge.prelayout_analysis import (
    AnalysisSlot,
    CandidateLocalFailure,
    NativeAnalysisTransport,
)
from cadence_mcp_bridge.prelayout_campaign import CampaignInput, StageRequest
from cadence_mcp_bridge.prelayout_geometry_source import GeometrySource, RetainedGeometryTransport
from cadence_mcp_bridge.prelayout_native import (
    PrelayoutNativeBackend,
    PrelayoutNativeBackendIdentity,
    PrelayoutStageEnrollment,
)
from cadence_mcp_bridge.research_measurements import DeviceOpSourceBinding
from cadence_mcp_bridge.runtime_context import ExecutionContext, select_context
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest


class ContextPin(VariableModel):
    settings: Path
    context_id: LogicalId
    context_sha256: Digest

    def resolve(self) -> ExecutionContext:
        context = select_context(
            BridgeConfig(
                runtime_mode="operator",
                runtime_settings_path=self.settings,
                runtime_context_id=self.context_id,
            )
        )
        if context is None or context.context_sha256 != self.context_sha256:
            raise ValueError("operator context changed; start a new isolated client")
        return context


class RegisteredPointAnalysis(VariableModel):
    context: ContextPin
    geometry_operation_id: OperationId
    slot: AnalysisSlot


class CampaignCatalog(VariableModel):
    candidate_failures: dict[OperationId, CandidateLocalFailure] = Field(
        default_factory=dict, max_length=32
    )
    anchor: ContextPin
    campaign_policy_sha256: Digest
    enrollments: dict[OperationId, PrelayoutStageEnrollment] = Field(max_length=48)
    geometry: dict[OperationId, GeometrySource] = Field(max_length=16)
    analyses: dict[OperationId, RegisteredPointAnalysis] = Field(max_length=32)
    op_sources: dict[OperationId, DeviceOpSourceBinding] = Field(
        default_factory=dict, max_length=32
    )


def operator_backend(
    location: Path,
    pin: str,
    inputs: CampaignInput,
    store: AnalysisStore,
) -> tuple[PrelayoutNativeBackend, CampaignCatalog]:
    catalog = CampaignCatalog.model_validate_json(
        read_candidate_document(location, expected_sha256=pin)
    )
    anchor = catalog.anchor.resolve()
    if catalog.campaign_policy_sha256 != canonical_digest(inputs) or (
        anchor.binding.analysis_journal.resolve() != store.path.resolve()
    ):
        raise ValueError("campaign requires its pinned policy and registered durable journal")
    geometry = RetainedGeometryTransport(inputs.definition, catalog.geometry)
    slots = {}
    for key, item in catalog.analyses.items():
        slot = item.slot
        context = item.context.resolve()
        native = NativeOperationService(context)
        if not (
            context.resource_domain_sha256
            == slot.plan.resource_domain_sha256
            == anchor.resource_domain_sha256
            and context.binding.ledger_ref == slot.plan.ledger_ref == anchor.binding.ledger_ref
        ):
            raise ValueError("analysis scope belongs to another resource domain")
        if slot.plan.analysis == "tran":
            raise ValueError("prelayout campaign supports DC/OP and AC")
        handoff = geometry.analysis_evidence(item.geometry_operation_id, slot.plan.analysis)
        if (
            handoff.conditions_sha256,
            handoff.geometry_artifact_sha256,
            handoff.saved_revision_sha256,
            handoff.diagnostic_input_sha256,
            handoff.save_receipt_sha256,
            handoff.reopen_receipt_sha256,
            handoff.netlist_receipt_sha256,
            handoff.electrical_topology_sha256,
            handoff.applied_device_values_sha256,
        ) != (
            inputs.definition.conditions_sha256,
            slot.geometry_receipt_sha256,
            slot.evidence.netlisted_dut_sha256,
            slot.evidence.effective_input_sha256,
            slot.evidence.save_receipt_sha256,
            slot.evidence.reopen_receipt_sha256,
            slot.evidence.netlist_receipt_sha256,
            slot.evidence.electrical_topology_sha256,
            slot.evidence.applied_device_values_sha256,
        ):
            raise ValueError("registered experiment differs from verified geometry inputs")
        slots[key] = (slot, native)
    backend = PrelayoutNativeBackend(
        PrelayoutNativeBackendIdentity(
            campaign_policy_sha256=catalog.campaign_policy_sha256,
            resource_domain_sha256=anchor.resource_domain_sha256,
            operator_context_sha256=anchor.context_sha256,
        ),
        store,
        NativeAnalysisTransport(geometry, slots, catalog.op_sources, catalog.candidate_failures),
    )
    return backend, catalog


def enroll_next(
    backend: PrelayoutNativeBackend, catalog: CampaignCatalog, request: StageRequest
) -> None:
    entry = catalog.enrollments.get(request.operation_id)
    if entry is None:
        raise ValueError("no operator-reviewed enrollment for the current request")
    backend.enroll(request, entry)
