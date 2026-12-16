"""Use the installed stock operator and a separately pinned PSF collection endpoint."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from cadence_mcp_bridge._native_rendering import effective_input
from cadence_mcp_bridge.generic_schematic_collector_site import (
    CollectorEnrollment,
    collect_enrolled,
)
from cadence_mcp_bridge.generic_schematic_netlist import verify_generic_netlist
from cadence_mcp_bridge.generic_schematic_site import SchematicSite
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase
from cadence_mcp_bridge.native_service import (
    NativeOperationQuery,
    NativeOperationService,
    NativeOperationSubmission,
)
from cadence_mcp_bridge.prelayout_operator import ContextPin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_workflow_evidence import document, leaf_bytes
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class SolveEnrollment(VariableModel):
    case_sha256: Digest
    context: ContextPin
    submission: NativeOperationSubmission
    runtime_manifest: ReportLeaf
    compiled_registration: ReportLeaf
    diagnostic_input: ReportLeaf
    source_tree_sha256: Digest
    collector: ReportLeaf


class RegisteredSolveSite:
    def __init__(
        self,
        source: SchematicSite,
        enrollments: dict[str, ReportLeaf],
        dc_recovery: ReportLeaf | None = None,
    ) -> None:
        self.source = source
        self.enrollments = enrollments
        self.evidence_root = source.evidence_root
        self.identity_sha256 = source.identity_sha256
        self.model_include = source.model_include
        self.dc_recovery = dc_recovery

    @property
    def design_library(self) -> str | None:
        return self.source.design_library

    def exchange(self, action: str, request: dict[str, Any]) -> dict[str, Any]:
        stage = request["stage"]
        if not stage.startswith("solve_") or stage not in self.enrollments:
            return self.source.exchange(action, request)
        enrollment = SolveEnrollment.model_validate_json(leaf_bytes(self.enrollments[stage]))
        return asyncio.run(self._observe(enrollment, action, request))

    async def _observe(
        self, entry: SolveEnrollment, action: str, request: dict[str, Any]
    ) -> dict[str, Any]:
        case = GenericSchematicCase.model_validate_json(json.dumps(request["case"]))
        kind = request["stage"].removeprefix("solve_")
        sub = entry.submission
        raw = leaf_bytes(entry.diagnostic_input)
        expected_sha = request["diagnostic_input_sha256"]
        if (
            entry.case_sha256 != case.acquisition_sha256
            or entry.diagnostic_input.sha256 != expected_sha
        ):
            raise ValueError("stock submission must use the verified candidate netlist")
        verify_generic_netlist(
            case.definition,
            case.ground_net,
            raw,
            analysis_kind=kind,
            expected_include=self.model_include,
            expected_section=case.corner,
        )
        ctx = entry.context.resolve()
        route_doc = document(entry.compiled_registration)
        bundle = document(entry.runtime_manifest)
        (route,) = (
            r
            for r in route_doc["routes"]
            if (r["design_id"], r["analysis_id"])
            == (sub.request.design_id, sub.request.analysis_id)
        )
        ade = route["ade"]
        includes = [(m["path"], m["section"]) for m in ade["model_includes"]]
        if (
            bundle["registration_sha256"] != entry.compiled_registration.sha256
            or ctx.binding.runner_sha256 != entry.runtime_manifest.sha256
            or route["analysis"] != kind
            or Path(route["source_cell"]).name != case.definition.bench
            or route["ade"]["source_tree_sha256"] != entry.source_tree_sha256
            or route["variables"]
            or sub.request.values
            or includes != [(self.model_include, case.corner)]
        ):
            raise ValueError("installed operator route does not describe this acquisition")
        effective_input(raw, {}, includes, ade["inputs"], ade["static_statements_sha256"])  # type: ignore[no-untyped-call]
        # Verify the operator-provided reader before spending an analysis grant.
        collector = CollectorEnrollment.model_validate_json(leaf_bytes(entry.collector))
        if (
            collector.context != entry.context
            or collector.case_sha256 != entry.case_sha256
            or collector.native_operation_id != sub.operation_id
            or collector.plan_sha256 != sub.expected_plan_sha256
            or collector.analysis_id != sub.request.analysis_id
            or collector.runtime_sha256 != entry.runtime_manifest.sha256
            or collector.source_cell_sha256 != entry.source_tree_sha256
            or collector.state_sha256 != ade["ade_state_tree_sha256"]
        ):
            raise ValueError("collector enrollment differs from the stock source or operation")
        leaf_bytes(collector.runtime_loader)
        native = NativeOperationService(ctx)
        query = NativeOperationQuery(
            operation_id=sub.operation_id, expected_plan_sha256=sub.expected_plan_sha256
        )
        journal = native.lifecycle.store
        admitted = False
        if journal.path.exists():
            with journal.connection(create=False, read_only=True) as db:
                admitted = (
                    db.execute(
                        "SELECT 1 FROM admissions WHERE operation_id=?", (sub.operation_id,)
                    ).fetchone()
                    is not None
                )
        response = {
            k: request[k]
            for k in ("case_sha256", "site_sha256", "stage", "operation_id", "predecessor_sha256")
        }
        if kind == "dc" and self.dc_recovery is not None:
            # Verify the lifecycle's chained, original paid record locally. An
            # operator-supplied recovery must never dispatch a new native analysis.
            from cadence_mcp_bridge.generic_schematic_recovery import (
                DcExtractionRecovery,
                verify_recovery,
            )

            record = journal.operation(sub.operation_id)
            if (
                record.progress.phase != "EXTRACTION_FAILED"
                or record.plan.plan_sha256 != sub.expected_plan_sha256
            ):
                raise ValueError("DC recovery requires the original failed extraction record")
            packet = DcExtractionRecovery.model_validate_json(leaf_bytes(self.dc_recovery))
            return verify_recovery(packet, collector, case, request, self.evidence_root)
        if not admitted:
            plan = await native.plan(sub.request)
            if plan.plan_sha256 != query.expected_plan_sha256 or plan.plan.analysis != kind:
                raise ValueError("current native plan differs from enrolled solve")
            if action != "run":
                return dict(response, status="absent")
        state = await native.observe(query, None if admitted else sub.request)
        phase = state.progress.phase
        if phase != "SUCCEEDED":
            if phase in {"FAILED", "CANCELLED", "EXTRACTION_FAILED"}:
                return dict(response, status="failed", detail=phase)
            if phase == "UNKNOWN_OUTCOME":
                return dict(response, status="unknown", detail=phase)
            return dict(response, status="running", detail=phase)
        terminal = await native.result(query)
        extraction = dict(
            request,
            stock_result=terminal.model_dump(mode="json"),
            native_operation_id=sub.operation_id,
            plan_sha256=query.expected_plan_sha256,
        )
        capture = collect_enrolled(
            dict(
                request=extraction,
                action="run" if action == "collect" else "status",
                evidence_root=str(self.evidence_root),
            ),
            collector,
        )
        if capture["status"] == "absent":
            return dict(response, status="running", detail="stock_result_ready_for_collection")
        if capture["status"] == "succeeded":
            # The verified trace must be linked to this paid operation, independently
            # of its stable outer workflow stage ID.
            from cadence_mcp_bridge.generic_schematic_workflow import EvidenceFile

            source = EvidenceFile.model_validate(capture["artifacts"]["psf"]).read(
                self.evidence_root
            )
            custody = json.loads(source)
            if (custody["native_operation_id"], custody["plan_sha256"]) != (
                sub.operation_id,
                query.expected_plan_sha256,
            ):
                raise ValueError("collector returned a result for another paid operation")
        return dict(capture, site_sha256=self.identity_sha256)
