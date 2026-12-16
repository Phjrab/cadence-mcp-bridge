"""Load an isolated operator campaign from a content-pinned local catalog."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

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
from cadence_mcp_bridge.prelayout_campaign import CampaignInput, StageRequest, StageResult
from cadence_mcp_bridge.prelayout_geometry_executor import MultiGeometryProvider, OwnedGeometryJob
from cadence_mcp_bridge.prelayout_geometry_runner import InstalledGeometryRunner
from cadence_mcp_bridge.prelayout_geometry_source import (
    GeometryAnalysisEvidence,
    GeometrySource,
    RetainedGeometryTransport,
)
from cadence_mcp_bridge.prelayout_native import (
    PrelayoutNativeBackend,
    PrelayoutNativeBackendIdentity,
    PrelayoutStageEnrollment,
)
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.research_measurements import DeviceOpSourceBinding
from cadence_mcp_bridge.runtime_context import ExecutionContext, select_context
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest


class ContextPin(VariableModel):
    settings: Path
    context_id: LogicalId
    context_sha256: Digest
    geometry_provider: ReportLeaf | None = None

    @model_serializer(mode="wrap")
    def preserve_existing_context_pin(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        document: dict[str, Any] = handler(self)
        if self.geometry_provider is None:
            document.pop("geometry_provider", None)
        return document

    def geometry_runner(self) -> InstalledGeometryRunner:
        return InstalledGeometryRunner(self.resolve(), self.geometry_provider)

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

    @model_validator(mode="after")
    def separate_geometry_endpoint(self) -> Self:
        if self.context.geometry_provider is not None:
            raise ValueError("a geometry provider cannot enroll a simulation")
        return self

    @property
    def diagnostic_sha256(self) -> str:
        join = self.slot.input_join
        return join.diagnostic_sha256 if join else self.slot.evidence.effective_input_sha256


class CampaignCatalog(VariableModel):
    candidate_failures: dict[OperationId, CandidateLocalFailure] = Field(
        default_factory=dict, max_length=32
    )
    anchor: ContextPin
    campaign_policy_sha256: Digest
    enrollments: dict[OperationId, PrelayoutStageEnrollment] = Field(max_length=48)
    geometry: dict[OperationId, GeometrySource] = Field(max_length=16)
    geometry_writers: dict[OperationId, OwnedGeometryJob] = Field(
        default_factory=dict, max_length=16
    )
    analyses: dict[OperationId, RegisteredPointAnalysis] = Field(max_length=32)
    op_sources: dict[OperationId, DeviceOpSourceBinding] = Field(
        default_factory=dict, max_length=32
    )

    @model_validator(mode="after")
    def distinct_jobs(self) -> Self:
        if (
            self.geometry.keys() & self.geometry_writers.keys()
            or len(self.geometry) + len(self.geometry_writers) > 16
        ):
            raise ValueError("each geometry operation requires one source and one provider")
        for key in self.geometry_writers:
            enrollment = self.enrollments.get(key)
            if (
                enrollment is None
                or enrollment.operation_id != key
                or enrollment.phase != "geometry"
            ):
                raise ValueError("geometry writer requires an exact operator geometry enrollment")
        return self


class RegisteredGeometry:
    def __init__(
        self,
        retained: RetainedGeometryTransport,
        owned: MultiGeometryProvider | None,
        jobs: set[str],
    ) -> None:
        self.retained = retained
        self.owned = owned
        self.jobs = jobs

    def _provider(self, key: str) -> RetainedGeometryTransport | MultiGeometryProvider:
        if key in self.jobs and self.owned is not None:
            return self.owned
        return self.retained

    def preflight(self, enrollment: PrelayoutStageEnrollment, request: StageRequest) -> bool:
        return self._provider(request.operation_id).preflight(enrollment, request)

    def lookup(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult | None:
        provider = self._provider(request.operation_id)
        result = provider.lookup(enrollment, request)
        if (
            result is not None
            and result.status == "UNKNOWN"
            and isinstance(provider, MultiGeometryProvider)
        ):
            return provider.reconcile(enrollment, request)
        return result

    def submit_once(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult:
        return self._provider(request.operation_id).submit_once(enrollment, request)

    def analysis_evidence(self, key: str, mode: Literal["dc", "ac"]) -> GeometryAnalysisEvidence:
        return self._provider(key).analysis_evidence(key, mode)


class OperatorCampaignBackend(PrelayoutNativeBackend):
    geometry: RegisteredGeometry

    def resume_geometry(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult:
        if (
            request.phase != "geometry"
            or self._resolved(request) != enrollment
            or request.operation_id not in self.geometry.jobs
        ):
            raise ValueError(
                "detached continuation requires the original enrolled geometry request"
            )
        assert self.geometry.owned is not None
        return self.geometry.owned.resume_reopen(enrollment, request)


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
    owned = None
    if catalog.geometry_writers:
        if any(
            catalog.enrollments[key].runner_sha256 != anchor.binding.runner_sha256
            for key in catalog.geometry_writers
        ):
            raise ValueError("geometry enrollment belongs to a different installed runner")
        owned = MultiGeometryProvider(
            inputs.definition,
            catalog.geometry_writers,
            InstalledGeometryRunner(anchor, catalog.anchor.geometry_provider),
            store,
            store.path.with_suffix(".geometry"),
            managed_root=anchor.contracts.environment.paths.managed_root,
        )
    geometry = RegisteredGeometry(
        RetainedGeometryTransport(inputs.definition, catalog.geometry),
        owned,
        set(catalog.geometry_writers),
    )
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
        if (
            item.geometry_operation_id not in catalog.geometry
            and item.geometry_operation_id not in catalog.geometry_writers
        ):
            raise ValueError("analysis refers to an unregistered geometry operation")
        slots[key] = (slot, native)

    def verify_geometry(key: str) -> None:
        item = catalog.analyses[key]
        slot = item.slot
        assert slot.plan.analysis in ("dc", "ac")
        handoff = geometry.analysis_evidence(item.geometry_operation_id, slot.plan.analysis)
        if slot.input_join:
            slot.input_join.verified_diagnostic(slot.plan.analysis, handoff.saved_revision_sha256)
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
            item.diagnostic_sha256,
            slot.evidence.save_receipt_sha256,
            slot.evidence.reopen_receipt_sha256,
            slot.evidence.netlist_receipt_sha256,
            slot.evidence.electrical_topology_sha256,
            slot.evidence.applied_device_values_sha256,
        ):
            raise ValueError("registered experiment differs from verified geometry inputs")

    backend = OperatorCampaignBackend(
        PrelayoutNativeBackendIdentity(
            campaign_policy_sha256=catalog.campaign_policy_sha256,
            resource_domain_sha256=anchor.resource_domain_sha256,
            operator_context_sha256=anchor.context_sha256,
        ),
        store,
        NativeAnalysisTransport(
            geometry,
            slots,
            catalog.op_sources,
            catalog.candidate_failures,
            verify_geometry=verify_geometry,
        ),
        reviewed=catalog.enrollments,
    )
    backend.geometry = geometry
    return backend, catalog


def resume_geometry(
    backend: PrelayoutNativeBackend, catalog: CampaignCatalog, request: StageRequest
) -> StageResult:
    entry = catalog.enrollments.get(request.operation_id)
    if entry is None or not isinstance(backend, OperatorCampaignBackend):
        raise ValueError("no reviewed owned geometry continuation for this request")
    return backend.resume_geometry(entry, request)


def enroll_next(
    backend: PrelayoutNativeBackend, catalog: CampaignCatalog, request: StageRequest
) -> None:
    entry = catalog.enrollments.get(request.operation_id)
    if entry is None:
        raise ValueError("no operator-reviewed enrollment for the current request")
    backend.enroll(request, entry)
