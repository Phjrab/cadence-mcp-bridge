"""Verify retained materials at the boundaries of a registered, physical workflow."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Any, Literal

from pydantic import Field

from cadence_mcp_bridge.authenticated_provider import NativeResultPayload, verify_native_result
from cadence_mcp_bridge.generic_ade import verify_effective_input
from cadence_mcp_bridge.operator_operations import DurableOperation
from cadence_mcp_bridge.prelayout_campaign import StageRequest
from cadence_mcp_bridge.prelayout_geometry_source import GeometrySource, RetainedGeometryTransport
from cadence_mcp_bridge.prelayout_hypothesis import (
    CandidateHypothesis,
    VerifiedSizingEvidence,
    assess_outcome,
    verify_hypothesis,
)
from cadence_mcp_bridge.prelayout_input_join import ExecutedInputJoin
from cadence_mcp_bridge.prelayout_metrics import compact_report, result_digest
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_retained import leaf_bytes as leaf_bytes
from cadence_mcp_bridge.prelayout_search import (
    SearchDefinition,
    SearchObservation,
    SearchProposal,
    candidate_id,
    dc_screen,
)
from cadence_mcp_bridge.prelayout_workflow import Phase, PhaseReceipt, WorkflowManifest
from cadence_mcp_bridge.research_adapters import DeviceOpMeasurement
from cadence_mcp_bridge.research_measurements import (
    AcGainDefinition,
    DeviceOpRegistration,
    parse_device_op_frame,
    project_device_operating_points,
    sampled_ac_gain,
)
from cadence_mcp_bridge.result_reports import ResultReport, make_report
from cadence_mcp_bridge.runtime_context import validate_runtime_document
from cadence_mcp_bridge.variable_contracts import LogicalId, VariableModel, canonical_digest


def document(leaf: ReportLeaf) -> dict[str, Any]:
    data = json.loads(leaf_bytes(leaf))
    if not isinstance(data, dict):
        raise ValueError("expected a pinned source document")
    return data


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


class StockCapture(VariableModel):
    settings: ReportLeaf
    complete: ReportLeaf
    lookup: ReportLeaf
    durable: ReportLeaf
    payload: ReportLeaf
    report: ReportLeaf
    original_input: ReportLeaf
    join: ExecutedInputJoin


class OperatingPointCapture(VariableModel):
    scope: ReportLeaf
    receipt: ReportLeaf
    original_wire: ReportLeaf
    registration: ReportLeaf
    stdout: ReportLeaf
    frame: ReportLeaf
    projection: ReportLeaf


class RegistrationCapture(VariableModel):
    activation: ReportLeaf
    group: ReportLeaf
    compiled: ReportLeaf


class Measures(VariableModel):
    """Exact observation aliases and scalar selectors fixed by the operator profile."""

    dc_signals: dict[LogicalId, LogicalId] = Field(max_length=64)
    gain: AcGainDefinition
    gain_metric: LogicalId
    bandwidth_metric: LogicalId
    unity_metric: LogicalId


class WorkflowVerifier:
    def __init__(self, manifest: WorkflowManifest, measures: Measures):
        self.manifest = manifest
        self.measures = measures
        self.definition = SearchDefinition.model_validate_json(leaf_bytes(manifest.definition))
        self.proposal = SearchProposal.model_validate_json(leaf_bytes(manifest.proposal))
        self.parent = SearchObservation.model_validate_json(leaf_bytes(manifest.parent))
        require(
            self.proposal.candidate_id
            == manifest.candidate_id
            == candidate_id(self.definition, self.proposal.values)
            and self.proposal.parent_id == self.parent.candidate_id
            and self.parent.candidate_id == candidate_id(self.definition, self.parent.values)
            and self.proposal.evidence_sha256 == self.parent.artifact_sha256
            and self.parent.status == "COMPLETE"
            and self.parent.conditions_sha256 == self.definition.conditions_sha256,
            "incompatible proposal, reference, or conditions",
        )
        self.reports: dict[str, ResultReport] = {}
        self.metrics: dict[str, float] = {}
        self.op: dict[str, float] = {}
        self.psf = ""
        self.runner = ""
        self.geometry: RetainedGeometryTransport | None = None
        self.count = 0
        self.receipt_pins: dict[str, str] = {}
        self.card = None
        if manifest.hypothesis is not None:
            self.card = CandidateHypothesis.model_validate_json(leaf_bytes(manifest.hypothesis))
            require(
                canonical_digest(self.card) == manifest.hypothesis.sha256,
                "workflow must use the exact canonical campaign hypothesis",
            )
            verify_hypothesis(
                self.card, manifest.campaign_id, self.definition, self.proposal, self.parent
            )

    def require_native_hypothesis(self) -> None:
        require(
            self.card is not None and self.card.evidence_mode == "registered_native",
            "new native work requires its original measured pre-execution hypothesis",
        )

    def verify(self, receipt: PhaseReceipt, prior: tuple[PhaseReceipt, ...]) -> None:
        assert receipt.evidence
        p = self.manifest
        if receipt.phase == Phase.COPY:
            owner = document(receipt.evidence)
            require(
                owner["purpose"] == "PRELAYOUT_GEOMETRY_OWNED_COPY_V1"
                and owner["copy_operation_id"] == receipt.operation_id
                and owner["writer_operation_id"] == p.operation_ids[Phase.GEOMETRY],
                "wrong physical copy",
            )
        elif receipt.phase == Phase.GEOMETRY:
            src = GeometrySource.model_validate_json(leaf_bytes(receipt.evidence))
            req = StageRequest.model_validate_json(leaf_bytes(src.request))
            binding = document(src.binding)
            require(
                req.candidate == self.proposal
                and req.hypothesis_sha256 == (p.hypothesis.sha256 if p.hypothesis else None)
                and req.campaign_id == p.campaign_id
                and req.operation_id == receipt.operation_id
                and binding["owned_copy_operation_id"] == p.operation_ids[Phase.COPY],
                "geometry owner or requested edits differ",
            )
            assert prior[0].evidence
            owner = document(prior[0].evidence)
            require(
                owner["owned_library_path"].rsplit("/", 1)[-1] == binding["owned_library"],
                "physical child differs",
            )
            self.geometry = RetainedGeometryTransport(self.definition, {req.operation_id: src})
            for mode in ("dc", "ac"):
                self.geometry.analysis_evidence(req.operation_id, mode)
        elif receipt.phase == Phase.REGISTER:
            reg = RegistrationCapture.model_validate_json(leaf_bytes(receipt.evidence))
            active, group, compiled = (
                document(reg.activation),
                document(reg.group),
                document(reg.compiled),
            )
            require(
                active["group_sha256"] == reg.group.sha256
                and active["successor"] == group["successor"]
                and group["compiled_sha256"] == reg.compiled.sha256,
                "activation or compiled group differs",
            )
            self.runner = active["successor"]
            self.plans = {v["operation_id"]: v["plan_sha256"] for v in group["cases"]}
            self.routes = compiled["routes"]
            require(
                all(p.operation_ids[k] in self.plans for k in (Phase.DC, Phase.AC)),
                "both original simulation plans required",
            )
        elif receipt.phase in (Phase.DC, Phase.AC):
            self._stock(
                "dc" if receipt.phase == Phase.DC else "ac",
                receipt.operation_id,
                StockCapture.model_validate_json(leaf_bytes(receipt.evidence)),
            )
        elif receipt.phase == Phase.OP:
            self._operating_points(
                receipt.operation_id,
                OperatingPointCapture.model_validate_json(leaf_bytes(receipt.evidence)),
            )
        self.receipt_pins[receipt.phase.value] = receipt.evidence.sha256

    def _stock(self, mode: Literal["dc", "ac"], op: str, capture: StockCapture) -> None:
        assert self.geometry
        evidence = self.geometry.analysis_evidence(
            self.manifest.operation_ids[Phase.GEOMETRY], mode
        )
        complete, lookup = document(capture.complete), document(capture.lookup)
        require(
            complete["read_only"] is False
            and lookup["read_only"] is True
            and all(
                complete[key] == lookup[key]
                for key in (
                    "plan_sha256",
                    "operation_id",
                    "terminal_sha256",
                    "execution_input_sha256",
                    "record_sha256",
                    "payload_sha256",
                )
            ),
            "native same-ID terminal mismatch",
        )
        record = DurableOperation.model_validate_json(leaf_bytes(capture.durable))
        payload = NativeResultPayload.model_validate_json(leaf_bytes(capture.payload))
        report = ResultReport.model_validate_json(leaf_bytes(capture.report))
        plan = record.plan
        require(
            (
                capture.durable.sha256,
                capture.payload.sha256,
                capture.report.sha256,
                capture.original_input.sha256,
            )
            == tuple(
                complete[k]
                for k in (
                    "record_sha256",
                    "payload_sha256",
                    "report_sha256",
                    "execution_input_sha256",
                )
            )
            and record.operation_id == complete["operation_id"] == op
            and plan.plan_sha256 == complete["plan_sha256"] == self.plans[op]
            and plan.runner_sha256 == self.runner
            and plan.analysis == mode
            and record.progress.phase == "SUCCEEDED"
            and record.progress.provider_receipt_sha256 == complete["terminal_sha256"],
            "wrong native terminal or archived report",
        )
        require(
            capture.join.executed_path == capture.original_input.path
            and evidence.diagnostic_input_sha256 == capture.join.diagnostic_sha256,
            "original diagnostic differs",
        )
        capture.join.verify(mode, capture.original_input.sha256, evidence.saved_revision_sha256)
        (route,) = (
            r
            for r in self.routes
            if r["analysis_id"] == plan.request.analysis_id
            and r["design_id"] == plan.request.design_id
        )
        require(
            route["ade"]["source_tree_sha256"]
            == payload.ade.source_tree_sha256
            == evidence.testbench_revision_sha256
            and route["ade"]["ade_state_tree_sha256"] == payload.ade.ade_state_tree_sha256,
            "registered physical source differs",
        )
        (ctx,) = validate_runtime_document(capture.settings.path, leaf_bytes(capture.settings))
        verify_effective_input(ctx, plan, payload.ade, op, leaf_bytes(capture.original_input))
        observed, data = verify_native_result(
            ctx, plan, op, payload, include_report_conditions=True, include_ac_spectrum=mode == "ac"
        )
        observed.check(record)
        require(
            observed.progress == record.progress
            and result_digest(make_report(record, data)) == result_digest(report),
            "reported scalars differ from authenticated native frame",
        )
        self.reports[mode] = report
        if mode == "dc":
            self.psf = payload.receipt.psf_tree_fingerprint
            self.dc_terminal = complete["terminal_sha256"]
            rows = compact_report(report)["metrics"]
            for name, signal in self.measures.dc_signals.items():
                (metric,) = (r for r in rows if r["signal_id"] == signal and r["value"] is not None)
                self.metrics[name] = metric["value"]
        else:
            spectrum = data["ac_spectrum"]
            if not isinstance(spectrum, list):
                raise ValueError("verified spectrum is missing")
            gains = sampled_ac_gain(spectrum, self.measures.gain)
            self.metrics[self.measures.gain_metric] = gains["reference"]["gain_db"]
            for source, name in (
                ("bandwidth", self.measures.bandwidth_metric),
                ("unity_gain_frequency", self.measures.unity_metric),
            ):
                value = gains[source]["value"]
                if value is not None:
                    self.metrics[name] = value

    def _operating_points(self, op: str, data: OperatingPointCapture) -> None:
        receipt, scope, wire = (
            document(data.receipt),
            document(data.scope),
            document(data.original_wire),
        )
        dc = self.reports["dc"]
        require(
            receipt["operation_id"] == scope["operation_id"] == op
            and receipt["dc_operation_id"] == dc.operation_id
            and scope["plan_sha256"] == dc.plan.plan_sha256
            and scope["execution_input_sha256"] == dc.execution_input_sha256
            and scope["terminal_sha256"] == self.dc_terminal
            and receipt["psf_tree_sha256"] == scope["psf_tree_sha256"] == self.psf
            and receipt["scope_sha256"] == data.scope.sha256
            and scope["registration_op_sha256"] == data.registration.sha256,
            "OP source differs from the retained DC",
        )
        raw = leaf_bytes(data.stdout)
        require(
            receipt["stdout_sha256"] == data.stdout.sha256
            and wire["receipt_sha256"] == data.receipt.sha256
            and base64.b64decode(wire["stdout_base64"], validate=True) == raw
            and base64.b64decode(wire["receipt_base64"], validate=True) == leaf_bytes(data.receipt),
            "OP frame or receipt custody differs",
        )
        registration = DeviceOpRegistration.model_validate_json(leaf_bytes(data.registration))
        markers = [s for s in raw.splitlines() if s.startswith(b"OP|") or s in (b"BEGIN", b"END")]
        frame = leaf_bytes(data.frame)
        require(frame == b"\n".join(markers) + b"\n", "OP frame changed")
        parsed = parse_device_op_frame(
            dc, registration, frame, expected_frame_sha256=data.frame.sha256
        )
        derived = project_device_operating_points(dc, registration, parsed)
        actual = DeviceOpMeasurement.model_validate_json(leaf_bytes(data.projection))
        require(
            DeviceOpMeasurement.model_validate(derived) == actual
            and {v.rsplit("/", 1)[-1] for v in registration.instance_paths}
            == set(self.definition.devices),
            "OP projection or covered devices differ",
        )
        self.count = len(actual.measurements)
        self.op = {
            v.instance_path.rsplit("/", 1)[-1].lower() + "-" + v.field: v.value
            for v in actual.measurements
            if v.value is not None
        }

    def dc_screen(self) -> tuple[str, ...]:
        return dc_screen(self.definition, self.metrics, self.op)

    def result(self, screened: tuple[str, ...]) -> dict[str, Any]:
        result: dict[str, Any] = {
            "metrics": self.metrics,
            "delta_from_parent": {
                k: v - self.parent.metrics[k]
                for k, v in self.metrics.items()
                if k in self.parent.metrics
            },
            "parent_id": self.parent.candidate_id,
            "parent_artifact_sha256": self.parent.artifact_sha256,
            "op_rows": self.count,
            "operating_points": {
                v.op_key: self.op[v.op_key]
                for v in self.definition.variables
                if v.op_key in self.op
            },
            "source_execution_ids": {mode: r.operation_id for mode, r in self.reports.items()},
        }
        if self.card and self.geometry:
            op = self.manifest.operation_ids[Phase.GEOMETRY]
            dc = self.geometry.analysis_evidence(op, "dc")
            ac = self.geometry.analysis_evidence(op, "ac")
            geometry = VerifiedSizingEvidence(
                physical_revision_sha256=dc.saved_revision_sha256,
                original_save_sha256=dc.save_receipt_sha256,
                independent_reopen_sha256=dc.reopen_receipt_sha256,
                observed_device_values_sha256=dc.applied_device_values_sha256,
                diagnostic_dc_input_sha256=dc.diagnostic_input_sha256,
                diagnostic_ac_input_sha256=ac.diagnostic_input_sha256,
            )
            child = SearchObservation(
                candidate_id=self.manifest.candidate_id,
                round_index=self.card.round_index,
                values=self.proposal.values,
                conditions_sha256=self.definition.conditions_sha256,
                status="DC_REJECTED" if screened else "COMPLETE",
                metrics=self.metrics,
                op=self.op,
                execution_ids=tuple(
                    self.manifest.operation_ids[p] for p in Phase if p.value in self.receipt_pins
                ),
                artifact_sha256=hashlib.sha256(
                    json.dumps(self.receipt_pins, sort_keys=True).encode()
                ).hexdigest(),
            )
            result["outcome"] = assess_outcome(
                self.card, child, dc.geometry_artifact_sha256, geometry
            ).model_dump(mode="json")
        return result
