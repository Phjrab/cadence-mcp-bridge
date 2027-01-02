"""Explicit operator candidate workflow; importing or planning never dispatches."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import Field, TypeAdapter, model_validator

from cadence_mcp_bridge.candidate_contracts import (
    CandidateBatchPlan,
    CandidateBatchRequest,
    prepare_candidate_plan,
)
from cadence_mcp_bridge.candidate_reports import (
    CandidateComparison,
    CandidateObservation,
    candidate_metric_delta,
    compare_candidate_reports,
    render_candidate_csv,
)
from cadence_mcp_bridge.domain_provisioning import _closed_document
from cadence_mcp_bridge.errors import BridgeError, InvalidInputError
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.native_service import NativeOperationQuery
from cadence_mcp_bridge.onboarding import _local_path
from cadence_mcp_bridge.operator_operations import OperationRejected, load_grant
from cadence_mcp_bridge.parameter_changes import AmplifierPm0InputEvidence, ChangeValue
from cadence_mcp_bridge.result_reports import _publish_report
from cadence_mcp_bridge.result_reports import capture as capture_report
from cadence_mcp_bridge.runtime_context import (
    ExecutionContext,
    load_runtime,
    validate_runtime_document,
)
from cadence_mcp_bridge.schematic_defaults import RoutingError
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest

if TYPE_CHECKING:
    from cadence_mcp_bridge.candidate_execution import (
        FreshAmplifierWidthAnalysis,
        FreshAmplifierWidthPair,
        PmosDcOperation,
        PmosDefaultChangeResult,
        PmosDefaultChangeService,
    )

DOCUMENT_LIMIT = 1048576
AMPLIFIER_EVIDENCE = ("dc-result", "dc-intent", "ac-result", "ac-intent", "specification")
CHANGE_READBACK_STAGES = ("baseline", "reopened", "netlist")
OBSERVATIONS: TypeAdapter[tuple[CandidateObservation, ...]] = TypeAdapter(
    Annotated[tuple[CandidateObservation, ...], Field(max_length=16)]
)


class _PinnedComparisonFile(VariableModel):
    path: Path
    sha256: Digest


class _RetainedAnalysisOperation(VariableModel):
    operation_id: OperationId
    plan_sha256: Digest
    terminal_sha256: Digest | None = None
    journal: _PinnedComparisonFile | None = None
    runtime_manifest: _PinnedComparisonFile
    runtime_registration: _PinnedComparisonFile
    design_registry: _PinnedComparisonFile
    report: _PinnedComparisonFile | None = None


class _PmosDcSide(_RetainedAnalysisOperation):
    journal: _PinnedComparisonFile = Field()
    terminal_sha256: Digest = Field()
    report: _PinnedComparisonFile = Field()


class _PmosDcComparisonRequest(VariableModel):
    change_plan: _PinnedComparisonFile
    change_plan_sha256: Digest
    readback: _PinnedComparisonFile
    baseline_input: _PinnedComparisonFile
    candidate_input: _PinnedComparisonFile
    copy_receipt: _PinnedComparisonFile
    copy_scope_sha256: Digest
    copy_id: OperationId
    reopen_receipt_sha256: Digest
    baseline: _PmosDcSide
    candidate: _PmosDcSide


class _AmplifierAnalysisOperation(_RetainedAnalysisOperation):
    execution_plan: _PinnedComparisonFile | None = None

    @model_validator(mode="after")
    def retained_source(self) -> _AmplifierAnalysisOperation:
        if (self.journal is None) == (self.execution_plan is None):
            raise ValueError("provide one retained journal or unobserved execution plan")
        if self.journal is None and (self.report is not None or self.terminal_sha256 is not None):
            raise ValueError("terminal evidence requires an original journal")
        if self.report is not None and self.terminal_sha256 is None:
            raise ValueError("a retained report requires a terminal pin")
        return self


class _AmplifierWidthChild(_AmplifierAnalysisOperation):
    effective_input: _PinnedComparisonFile


class _FreshAmplifierCandidate(_AmplifierAnalysisOperation):
    effective_input: _PinnedComparisonFile | None = None


class _AmplifierWidthSide(VariableModel):
    baseline_result: _PinnedComparisonFile
    baseline_result_sha256: Digest
    baseline_input: _PinnedComparisonFile
    child: _AmplifierWidthChild | None = None


class _AmplifierWidthComparisonEvidence(VariableModel):
    change_plan: _PinnedComparisonFile
    change_plan_sha256: Digest
    readback: _PinnedComparisonFile
    baseline_input: _PinnedComparisonFile
    candidate_input: _PinnedComparisonFile
    registration_evidence: _PinnedComparisonFile


class _AmplifierWidthComparisonRequest(_AmplifierWidthComparisonEvidence):
    dc: _AmplifierWidthSide
    ac: _AmplifierWidthSide


class _FreshAmplifierWidthSide(VariableModel):
    baseline: _AmplifierWidthChild | None = None
    candidate: _FreshAmplifierCandidate | None = None


class _AmplifierRetainedPolicyFiles(VariableModel):
    apply_receipt: _PinnedComparisonFile
    policy_record: _PinnedComparisonFile


class _FreshAmplifierStorageSuccessorFiles(VariableModel):
    baseline_profile: _PinnedComparisonFile
    candidate_profile: _PinnedComparisonFile
    v7_apply_receipt: _PinnedComparisonFile
    successor_apply_receipt: _PinnedComparisonFile
    successor_policy_record: _PinnedComparisonFile
    policy_steps: Annotated[tuple[_AmplifierRetainedPolicyFiles, ...], Field(max_length=2)] = ()


class _FreshAmplifierOwnedCopyFiles(VariableModel):
    baseline_ade_state: str
    candidate_ade_state: str
    copy_receipt: _PinnedComparisonFile
    preservation_receipt: _PinnedComparisonFile
    technology_receipt: _PinnedComparisonFile
    registration_receipt: _PinnedComparisonFile


class _AmpTerminalCustodyFiles(VariableModel):
    dc: _PinnedComparisonFile | None = None
    ac: _PinnedComparisonFile | None = None
    settings: _PinnedComparisonFile
    context_sha256: Digest

    @model_validator(mode="after")
    def distinct_absolute_payloads(self) -> _AmpTerminalCustodyFiles:
        if not all(
            ref.path.is_absolute() for ref in (self.dc, self.ac, self.settings) if ref is not None
        ) or (
            self.dc is not None and self.ac is not None
            and (self.dc.path == self.ac.path or self.dc.sha256 == self.ac.sha256)
        ):
            raise ValueError("Distinct absolute DC and AC payload pins are required")
        return self


class _AmpAcSuccessorFiles(VariableModel):
    scope: _PinnedComparisonFile
    dc_settings: _PinnedComparisonFile


class _SavedAmplifier5656Files(VariableModel):
    writer_request: _PinnedComparisonFile
    writer_original: _PinnedComparisonFile
    writer_replay: _PinnedComparisonFile
    writer_receipt: _PinnedComparisonFile
    preflight: _PinnedComparisonFile
    export_receipt: _PinnedComparisonFile
    export_custody: _PinnedComparisonFile
    runtime_manifest_sha256: Digest
    runtime_registration_sha256: Digest
    terminal_custody: _AmpTerminalCustodyFiles
    export_dependency_observation: _PinnedComparisonFile | None = None
    ac_successor: _AmpAcSuccessorFiles | None = None

    def files(self) -> tuple[_PinnedComparisonFile, ...]:
        successor = self.ac_successor
        return (
            self.writer_request, self.writer_original, self.writer_replay, self.writer_receipt,
            self.preflight, self.export_receipt, self.export_custody,
            self.terminal_custody.settings,
            *(
                ref for ref in (
                    self.terminal_custody.dc, self.terminal_custody.ac,
                    self.export_dependency_observation,
                )
                if ref is not None
            ),
            *(() if successor is None else (successor.scope, successor.dc_settings)),
        )


class _FreshAmplifierWidthComparisonRequest(_AmplifierWidthComparisonEvidence):
    dc: _FreshAmplifierWidthSide
    ac: _FreshAmplifierWidthSide
    policy_successor: _FreshAmplifierStorageSuccessorFiles | None = None
    owned_copy: _FreshAmplifierOwnedCopyFiles | None = None
    saved_source: _SavedAmplifier5656Files | None = None

    @model_validator(mode="after")
    def comparison_scope(self) -> _FreshAmplifierWidthComparisonRequest:
        steps = self.policy_successor.policy_steps if self.policy_successor is not None else ()
        if self.saved_source is None:
            if steps:
                raise ValueError("Extended policy steps require saved 5656 source evidence")
        elif self.owned_copy is not None or len(steps) != 2:
            raise ValueError("Saved 5656 source requires the v9/v10 steps and its own export proof")
        if (self.saved_source is None or self.saved_source.ac_successor is None) and any(
            side.candidate is not None and side.candidate.effective_input is None
            for side in (self.dc, self.ac)
        ):
            raise ValueError("candidate executed input requires evidence or the 5656 AC successor")
        return self


class _SavedWidthBiasSide(VariableModel):
    baseline: _AmplifierWidthChild
    candidate_query: NativeOperationQuery
    candidate: _AmplifierWidthChild | None = None


class _PersistedBiasInputs(VariableModel):
    change_plan: _PinnedComparisonFile
    change_plan_sha256: Digest
    readback: _PinnedComparisonFile
    readback_sha256: Digest
    baseline_input: _PinnedComparisonFile | None = None
    candidate_input: _PinnedComparisonFile | None = None

    def files(self) -> tuple[_PinnedComparisonFile, ...]:
        return tuple(
            ref
            for ref in (self.change_plan, self.readback, self.baseline_input, self.candidate_input)
            if ref is not None
        )


class _PersistedBiasReadback(_PersistedBiasInputs):
    persistence_baseline: _PinnedComparisonFile | None = None


class _PersistedBiasExportRefs(VariableModel):
    export: _PinnedComparisonFile
    policy_receipt: _PinnedComparisonFile
    baseline_profile: _PinnedComparisonFile
    candidate_profile: _PinnedComparisonFile
    reopened_receipt: _PinnedComparisonFile
    baseline_receipt: _PinnedComparisonFile
    ac_persistence: _PersistedBiasInputs


class _SavedWidthBiasRequest(VariableModel):
    width_binding: _PinnedComparisonFile
    requested_bias: ChangeValue
    dc: _SavedWidthBiasSide
    ac: _SavedWidthBiasSide
    persisted_bias_readback: _PersistedBiasReadback | None = None
    export_evidence: _PersistedBiasExportRefs | None = None


class _AmplifierPm0ObservationRequest(VariableModel):
    baseline_input: Path
    child_input: Path
    baseline: AmplifierPm0InputEvidence
    child: AmplifierPm0InputEvidence
    diagnostic_receipt_sha256: Digest
    footprint_receipt_sha256: Digest
    dfm_evidence_sha256: Digest
    baseline_effective_dfm: Literal["Minimum"]
    child_effective_dfm: Literal["DFM"]


def add_candidates_parser(subparsers: argparse._SubParsersAction[Any]) -> None:
    parser = subparsers.add_parser(
        "operator-candidates",
        help="Experimental registered V/A candidates and retained reports.",
    )
    actions = parser.add_subparsers(dest="candidates_action", required=True)
    schema = actions.add_parser("schema")
    schema.add_argument(
        "--action",
        choices=(
            "select",
            "amplifier-select",
            "amplifier-width-compare",
            "amplifier-fresh-width-compare",
            "amplifier-saved-width-bias-compare",
            "observe-amplifier-pm0",
            "compile-research-draft",
        ),
        dest="schema_action",
    )
    for name in ("plan", "submit", "advance", "status", "result", "capture"):
        action = actions.add_parser(name)
        action.add_argument("--settings", type=Path, required=True)
        action.add_argument("--context", required=True)
        if name == "plan":
            action.add_argument("--request", type=Path, required=True)
            action.add_argument("--output", type=Path, required=True)
        else:
            action.add_argument("--plan", type=Path, required=True)
            action.add_argument("--expected-plan-sha256", required=True)
        if name == "capture":
            action.add_argument("--output", type=Path, required=True)
        if name in ("submit", "advance"):
            action.add_argument("--experimental-candidates", action="store_true", required=True)
    comparison = actions.add_parser(
        "compare", help="Compare local retained records; no VM contact."
    )
    comparison.add_argument("--plan", type=Path, required=True)
    comparison.add_argument("--expected-plan-sha256", required=True)
    comparison.add_argument("--observations", type=Path, required=True)
    comparison.add_argument("--output", type=Path, required=True)
    csv = actions.add_parser("csv", help="Export an existing comparison as BOM UTF-8 CSV.")
    csv.add_argument("--comparison", type=Path, required=True)
    csv.add_argument("--output", type=Path, required=True)
    selection = actions.add_parser("select", help="Evaluate explicit goals on a local comparison.")
    selection.add_argument("--comparison", type=Path, required=True)
    selection.add_argument("--expected-comparison-sha256", required=True)
    selection.add_argument("--request", type=Path, required=True)
    selection.add_argument("--output", type=Path, required=True)
    amplifier = actions.add_parser(
        "amplifier-select",
        help="Evaluate retained finite-grid amplifier results locally.",
    )
    for name in AMPLIFIER_EVIDENCE:
        amplifier.add_argument(f"--{name}", nargs=2, metavar=("FILE", "SHA256"), required=True)
    amplifier.add_argument("--request", type=Path, required=True)
    amplifier.add_argument("--output", type=Path, required=True)
    readback = actions.add_parser(
        "verify-change-readback", help="Compare local parameter change readback evidence."
    )
    readback.add_argument("--plan", type=Path, required=True)
    readback.add_argument("--expected-plan-sha256", required=True)
    for stage in CHANGE_READBACK_STAGES:
        readback.add_argument(f"--{stage}", nargs=2, metavar=("FILE", "SHA256"))
    readback.add_argument("--output", type=Path, required=True)
    for name, help_text, retained in (
        ("validate-research-circuit", "Validate and digest a local circuit definition.", False),
        ("plan-research-mos-block", "Prepare a local MOS block declaration.", False),
        ("verify-research-mos-block", "Compare typed saved MOS block evidence.", False),
        ("plan-registered-mos-change", "Plan a finite change from local MOS evidence.", False),
        ("research-transient-result", "Measure an existing registered TRAN result.", True),
        ("research-ac-gain-result", "Measure an existing registered AC gain result.", True),
        ("research-supply-power-result", "Measure static power from registered DC results.", True),
        ("research-device-op-result", "Read operator-pinned retained device OP results.", True),
    ):
        research = actions.add_parser(name, help=help_text)
        research.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
        research.add_argument("--output", type=Path, required=True)
        if retained:
            research.add_argument("--settings", type=Path, required=True)
            research.add_argument("--context", required=True)
    draft = actions.add_parser(
        "compile-research-draft", help="Compile pinned study topology and explicit PDK choices."
    )
    draft.add_argument("--draft", nargs=2, metavar=("FILE", "SHA256"), required=True)
    draft.add_argument("--port", nargs=2, metavar=("FILE", "SHA256"), required=True)
    draft.add_argument("--output", type=Path, required=True)
    draft.add_argument(
        "--static-preview",
        action="store_true",
        help="Export an offline, unplannable circuit preview with unresolved evidence.",
    )
    raw_netlist = actions.add_parser(
        "verify-research-raw-netlist", help="Compare a local pinned DUT-only Spectre netlist."
    )
    raw_netlist.add_argument("--plan", type=Path, required=True)
    raw_netlist.add_argument("--expected-plan-sha256", required=True)
    raw_netlist.add_argument("--netlist", nargs=2, metavar=("FILE", "SHA256"), required=True)
    raw_netlist.add_argument("--output", type=Path, required=True)
    research_registration = actions.add_parser(
        "assemble-research-registration",
        help="Assemble a local native registration from pinned research evidence.",
    )
    research_registration.add_argument(
        "--request", nargs=2, metavar=("FILE", "SHA256"), required=True
    )
    research_registration.add_argument("--settings", type=Path, required=True)
    research_registration.add_argument("--context", required=True)
    research_registration.add_argument("--output", type=Path, required=True)
    pmos = actions.add_parser("pmos-dc-compare", help="Compare two retained PMOS DC results.")
    pmos.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    pmos.add_argument("--output", type=Path, required=True)
    amplifier_width = actions.add_parser(
        "amplifier-width-compare", help="Compare retained amplifier width DC and AC evidence."
    )
    amplifier_width.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    amplifier_width.add_argument("--output", type=Path, required=True)
    fresh_width = actions.add_parser(
        "amplifier-fresh-width-compare",
        help="Compare newly registered baseline and candidate AMP DC/AC results.",
    )
    fresh_width.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    fresh_width.add_argument("--output", type=Path, required=True)
    fresh_width.add_argument("--settings", type=Path, help="Trusted operator settings for 5656.")
    fresh_width.add_argument("--context", help="Selected operator context for 5656.")
    saved_width_bias = actions.add_parser(
        "amplifier-saved-width-bias-compare",
        help="Compare retained VBIASN results for the same saved amplifier width revision.",
    )
    saved_width_bias.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    saved_width_bias.add_argument("--output", type=Path, required=True)
    pm0_observation = actions.add_parser(
        "observe-amplifier-pm0", help="Observe retained PM0 netlist inputs without qualification."
    )
    pm0_observation.add_argument("--request", nargs=2, metavar=("FILE", "SHA256"), required=True)
    pm0_observation.add_argument("--output", type=Path, required=True)
    pmos_apply = actions.add_parser(
        "apply-pmos-default", help="Apply or read back one registered PMOS default change."
    )
    pmos_apply.add_argument("--settings", type=Path, required=True)
    pmos_apply.add_argument("--context", required=True)
    pmos_apply.add_argument("--request", type=Path, required=True)
    compose = actions.add_parser("compose", help="Group existing local analysis plans.")
    compose.add_argument(
        "--batch",
        action="append",
        nargs=2,
        metavar=("PLAN", "EXPECTED_PLAN_SHA256"),
        required=True,
    )
    compose.add_argument("--output", type=Path, required=True)
    collect = actions.add_parser(
        "collect", help="Associate local captures with an analysis manifest."
    )
    collect.add_argument("--manifest", type=Path, required=True)
    collect.add_argument("--expected-manifest-sha256", required=True)
    collect.add_argument(
        "--capture",
        action="append",
        nargs=2,
        metavar=("BATCH_ID", "OBSERVATIONS_FILE"),
        default=[],
    )
    collect.add_argument("--output", type=Path, required=True)


def _read_candidate_bytes(
    path: Path, *, expected_sha256: str | None = None, limit: int = DOCUMENT_LIMIT
) -> bytes:
    """Read one bounded regular local file with an optional exact raw digest."""
    path = _local_path(path)
    before = path.stat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
        raise OperationRejected("candidate_document_invalid")
    descriptor = os.open(
        path,
        os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
    )
    with os.fdopen(descriptor, "rb") as stream:
        opened = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(opened.st_mode)
            or opened.st_nlink != 1
            or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino)
        ):
            raise OperationRejected("candidate_document_changed")
        raw = stream.read(limit + 1)
    after = path.stat()

    def signature(info: os.stat_result) -> tuple[int, ...]:
        return (
            info.st_dev,
            info.st_ino,
            info.st_nlink,
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
        )

    if signature(before) != signature(opened) or signature(before) != signature(after):
        raise OperationRejected("candidate_document_changed")
    if len(raw) > limit:
        raise OperationRejected("candidate_document_invalid")
    if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise OperationRejected("candidate_document_digest_mismatch")
    return raw


def read_candidate_document(path: Path, *, expected_sha256: str | None = None) -> bytes:
    """Bound a regular local content record, without claiming remote authenticity."""
    raw = _read_candidate_bytes(path, expected_sha256=expected_sha256)
    _closed_document(raw, max_bytes=DOCUMENT_LIMIT)
    return raw


def dispatch_pmos_default_change(
    path: Path, service: PmosDefaultChangeService
) -> PmosDefaultChangeResult:
    """Parse and dispatch once through a service supplied by the operator adapter."""
    from cadence_mcp_bridge.candidate_execution import (
        PmosDefaultChangeRequest,
        PmosDefaultChangeResult,
    )

    request = PmosDefaultChangeRequest.model_validate_json(read_candidate_document(path))
    returned = service.apply(request)
    result = PmosDefaultChangeResult.model_validate_json(returned.model_dump_json(warnings="error"))
    if (result.operation_id, result.plan_sha256, result.scope_sha256) != (
        request.operation_id,
        request.expected_plan_sha256,
        request.expected_scope_sha256,
    ):
        raise OperationRejected("pmos_default_change_identity_mismatch")
    return result


def _output(path: Path, reserved: set[Path]) -> Path:
    path = _local_path(path)
    if path in reserved or path.exists() or not path.parent.is_dir():
        raise OperationRejected("candidate_new_unreserved_output_required")
    return path


def _export(path: Path, raw: bytes) -> str:
    if len(raw) > DOCUMENT_LIMIT:
        raise OperationRejected("candidate_output_capacity")
    path = _output(path, set())
    descriptor, name = tempfile.mkstemp(
        prefix=".cadence-candidates-", suffix=".pending", dir=path.parent
    )
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    # Complete-file publication is exclusive; retain interrupted candidates as evidence.
    _publish_report(Path(name), path)
    return hashlib.sha256(raw).hexdigest()


def _export_research(path: Path, raw: bytes) -> str:
    digest = _export(path, raw)
    _read_candidate_bytes(path, expected_sha256=digest)
    return digest


def _reserved(settings: Path, contexts: tuple[ExecutionContext, ...]) -> set[Path]:
    paths = {_local_path(settings)}
    for context in contexts:
        paths.add(_local_path(context.lock_path))
        for name in type(context.binding).model_fields:
            value = getattr(context.binding, name)
            if isinstance(value, Path):
                paths.add(_local_path(value))
        for path in (context.binding.analysis_journal, context.binding.sweep_journal):
            path = _local_path(path)
            paths.update(
                path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")
            )
    return paths


def _load_plan(path: Path, expected: str) -> CandidateBatchPlan:
    plan = CandidateBatchPlan.model_validate_json(read_candidate_document(path))
    if plan.plan_sha256 != expected:
        raise OperationRejected("candidate_plan_digest_mismatch")
    return plan


def _compose(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.candidate_execution import CandidateAnalysisManifest

    if len(arguments.batch) > 3:
        raise OperationRejected("candidate_analysis_batch_limit")
    inputs = [(Path(path), expected) for path, expected in arguments.batch]
    output = _output(arguments.output, {_local_path(path) for path, _ in inputs})
    manifest = CandidateAnalysisManifest(
        batches=tuple(_load_plan(path, expected) for path, expected in inputs),
    )
    return {
        "status": "CANDIDATE_ANALYSIS_MANIFEST_EXPORTED",
        "manifest_sha256": manifest.manifest_sha256,
        "file_sha256": _export(output, manifest.model_dump_json().encode("utf-8")),
        "expected_executions": manifest.expected_executions,
        "planned_result_reservation_bytes": manifest.result_reservation_bytes,
    }


def _collect(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.candidate_execution import (
        CandidateAnalysisManifest,
        CandidateRevisionResult,
        collect_candidate_analyses,
    )

    captures = {batch_id: Path(path) for batch_id, path in arguments.capture}
    if len(captures) != len(arguments.capture) or len(captures) > 3:
        raise OperationRejected("candidate_analysis_capture_ids_invalid")
    output = _output(
        arguments.output,
        {_local_path(path) for path in (arguments.manifest, *captures.values())},
    )
    manifest = CandidateAnalysisManifest.model_validate_json(
        read_candidate_document(arguments.manifest)
    )
    results = collect_candidate_analyses(
        manifest,
        arguments.expected_manifest_sha256,
        {
            key: OBSERVATIONS.validate_json(read_candidate_document(path))
            for key, path in captures.items()
        },
    )
    raw = TypeAdapter(tuple[CandidateRevisionResult, ...]).dump_json(results)
    return {
        "status": "CANDIDATE_ANALYSIS_RESULTS_EXPORTED",
        "manifest_sha256": manifest.manifest_sha256,
        "file_sha256": _export(output, raw),
        "candidate_count": len(results),
    }


def _amplifier_select(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.amplifier_candidate_selection import (
        AmplifierCandidateSelectionRequest,
        select_retained_amplifier_candidates,
    )
    from cadence_mcp_bridge.amplifier_specifications import (
        AmplifierEvaluationQuery,
        AmplifierSpecificationEvaluation,
    )
    from cadence_mcp_bridge.amplifier_sweeps import (
        AmplifierPrepared,
        AmplifierQuery,
        AmplifierSubmission,
        AmplifierSweepResult,
        make_amplifier_plan,
    )

    inputs = {name: getattr(arguments, name.replace("-", "_")) for name in AMPLIFIER_EVIDENCE}
    output = _output(
        arguments.output,
        {_local_path(Path(path)) for path, _ in inputs.values()} | {_local_path(arguments.request)},
    )
    documents = {
        name: json.loads(read_candidate_document(Path(path), expected_sha256=digest))
        for name, (path, digest) in inputs.items()
    }
    request = AmplifierCandidateSelectionRequest.model_validate_json(
        read_candidate_document(arguments.request)
    )
    sources = {}
    evaluations = {}
    for mode in ("dc", "ac"):
        capture = documents[f"{mode}-result"]
        intent = documents[f"{mode}-intent"]
        check = documents["specification"]["outputs"][mode]
        source = AmplifierSweepResult.model_validate_json(json.dumps(capture["result"]))
        query = AmplifierQuery.model_validate_json(json.dumps(capture["query"]))
        submission = AmplifierSubmission.model_validate_json(json.dumps(intent["submission"]))
        prepared = AmplifierPrepared.model_validate_json(json.dumps(intent["prepared"]))
        spec_query = AmplifierEvaluationQuery.model_validate_json(json.dumps(check["request"]))
        evaluation = AmplifierSpecificationEvaluation.model_validate_json(
            json.dumps(check["evaluation"])
        )
        if (
            query.sweep_id != source.engine.sweep_id
            or submission.experiment_key != source.engine.experiment_key
            or prepared.engine_plan != make_amplifier_plan(submission.request)
            or submission.expected_plan_hash != prepared.engine_plan.plan_hash
            or submission.expected_plan_hash != source.engine.plan_hash
            or prepared.definition != source.definition
            or prepared.definition_sha256 != source.definition_sha256
            or spec_query.sweep_id != query.sweep_id
            or spec_query.expected_sweep_result_sha256 != evaluation.source_result_sha256
            or spec_query.expected_specification_registry_sha256
            != evaluation.specification_registry_sha256
            or evaluation.source != source
        ):
            raise OperationRejected("amplifier_candidate_retained_identity_mismatch")
        sources[mode] = source
        evaluations[mode] = evaluation
    selection = select_retained_amplifier_candidates(
        sources["dc"],
        sources["ac"],
        expected_dc_sha256=evaluations["dc"].source_result_sha256,
        expected_ac_sha256=evaluations["ac"].source_result_sha256,
        request=request,
    )
    if selection.dc != evaluations["dc"] or selection.ac != evaluations["ac"]:
        raise OperationRejected("amplifier_candidate_retained_evaluation_mismatch")
    return {
        "status": "AMPLIFIER_CANDIDATE_SELECTION_EXPORTED",
        "selection_status": selection.status,
        "selected_candidate_id": selection.selected_candidate_id,
        "file_sha256": _export(output, selection.model_dump_json().encode("utf-8")),
        "new_simulations": selection.new_simulations,
        "new_extractions": selection.new_extractions,
        "new_reservations": selection.new_reservations,
    }


def _verify_change_readback(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.parameter_changes import (
        ChangePlan,
        ChangeReadback,
        Readback,
        verify_change_readback,
    )

    inputs = {
        stage: (Path(pair[0]), pair[1])
        for stage in CHANGE_READBACK_STAGES
        if (pair := getattr(arguments, stage)) is not None
    }
    output = _output(
        arguments.output,
        {_local_path(arguments.plan)} | {_local_path(path) for path, _ in inputs.values()},
    )
    plan = ChangePlan.model_validate_json(read_candidate_document(arguments.plan))
    if plan.plan_sha256 != arguments.expected_plan_sha256:
        raise OperationRejected("change_plan_digest_mismatch")
    stages = {
        stage: Readback.model_validate_json(read_candidate_document(path, expected_sha256=digest))
        for stage, (path, digest) in inputs.items()
    }
    result = verify_change_readback(
        plan,
        baseline=stages.get("baseline"),
        reopened=stages.get("reopened"),
        netlist=stages.get("netlist"),
    )
    file_sha256 = _export(output, result.model_dump_json().encode("utf-8"))
    saved = ChangeReadback.model_validate_json(
        read_candidate_document(output, expected_sha256=file_sha256)
    )
    if saved != result:
        raise OperationRejected("change_readback_output_mismatch")
    return {
        "status": "CHANGE_READBACK_EXPORTED",
        "readback_status": saved.status,
        "reason": saved.reason,
        "plan_sha256": saved.plan_sha256,
        "file_sha256": file_sha256,
        "provenance": saved.provenance,
        "execution_authorized": saved.execution_authorized,
        "new_simulations": 0,
        "new_extractions": 0,
        "new_reservations": 0,
    }


def _comparison_document(source: _PinnedComparisonFile) -> bytes:
    return read_candidate_document(source.path, expected_sha256=source.sha256)


def _comparison_bytes(source: _PinnedComparisonFile) -> bytes:
    return _read_candidate_bytes(source.path, expected_sha256=source.sha256)


def _retained_analysis_operation(side: _RetainedAnalysisOperation) -> PmosDcOperation:
    from cadence_mcp_bridge.analysis_store import MAX_BYTES, AnalysisStore
    from cadence_mcp_bridge.candidate_execution import PmosDcOperation
    from cadence_mcp_bridge.operator_operations import OperationPlan

    query = NativeOperationQuery(
        operation_id=side.operation_id,
        expected_plan_sha256=side.plan_sha256,
    )
    record = None
    if side.journal is not None:
        path, digest = side.journal.path, side.journal.sha256
        _read_candidate_bytes(path, expected_sha256=digest, limit=MAX_BYTES)
        with AnalysisStore(path).connection(create=False, read_only=True) as connection:
            record = AnalysisStore._read_operation(connection, query.operation_id)
        _read_candidate_bytes(path, expected_sha256=digest, limit=MAX_BYTES)
        plan = record.plan
    else:
        if not isinstance(side, _AmplifierAnalysisOperation) or side.execution_plan is None:
            raise OperationRejected("candidate_retained_plan_required")
        plan = OperationPlan.model_validate_json(_comparison_document(side.execution_plan))
    report = side.report
    return PmosDcOperation(
        query=query,
        plan=plan,
        record=record,
        report=None if report is None else _comparison_document(report),
        expected_report_sha256=None if report is None else report.sha256,
        expected_terminal_sha256=side.terminal_sha256,
        runtime_manifest=_comparison_document(side.runtime_manifest),
        runtime_registration=_comparison_document(side.runtime_registration),
        design_registry=_comparison_document(side.design_registry),
    )


def _retained_analysis_paths(side: _RetainedAnalysisOperation) -> set[Path]:
    paths = {
        _local_path(source.path)
        for source in (
            side.journal,
            side.runtime_manifest,
            side.runtime_registration,
            side.design_registry,
            side.report,
        )
        if source is not None
    }
    if side.journal is not None:
        journal = _local_path(side.journal.path)
        paths.update(journal.with_name(journal.name + s) for s in ("-wal", "-shm", "-journal"))
    return paths


def _pmos_dc_compare(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.candidate_execution import associate_pmos_dc_pair
    from cadence_mcp_bridge.parameter_changes import ChangePlan, ChangeReadback

    request_path, request_sha256 = arguments.request
    request_path = _local_path(Path(request_path))
    request = _PmosDcComparisonRequest.model_validate_json(
        read_candidate_document(request_path, expected_sha256=request_sha256)
    )
    common = (
        request.change_plan,
        request.readback,
        request.baseline_input,
        request.candidate_input,
        request.copy_receipt,
    )
    reserved = {request_path} | {_local_path(source.path) for source in common}
    reserved.update(_retained_analysis_paths(request.baseline))
    reserved.update(_retained_analysis_paths(request.candidate))
    output = _output(arguments.output, reserved)
    pair = associate_pmos_dc_pair(
        ChangePlan.model_validate_json(_comparison_document(request.change_plan)),
        ChangeReadback.model_validate_json(_comparison_document(request.readback)),
        expected_plan_sha256=request.change_plan_sha256,
        baseline_input=_comparison_bytes(request.baseline_input),
        candidate_input=_comparison_bytes(request.candidate_input),
        copy_receipt=_comparison_document(request.copy_receipt),
        expected_copy_receipt_sha256=request.copy_receipt.sha256,
        expected_copy_scope_sha256=request.copy_scope_sha256,
        expected_copy_id=request.copy_id,
        expected_reopen_receipt_sha256=request.reopen_receipt_sha256,
        baseline=_retained_analysis_operation(request.baseline),
        candidate=_retained_analysis_operation(request.candidate),
    )
    deltas = []
    for metric in pair.metrics:
        baseline_value = None if metric.baseline is None else metric.baseline.value
        candidate_value = None if metric.candidate is None else metric.candidate.value
        absolute, relative, reason = candidate_metric_delta(
            candidate_value,
            baseline_value,
            baseline_present=metric.baseline is not None,
        )
        deltas.append(
            {
                "signal_id": metric.signal_id,
                "absolute_delta": absolute,
                "relative_delta": relative,
                "reason": reason,
            }
        )
    raw = json.dumps(
        {
            "association": pair.model_dump(mode="json"),
            "request_sha256": request_sha256,
            "baseline_report_sha256": request.baseline.report.sha256,
            "candidate_report_sha256": request.candidate.report.sha256,
            "deltas": deltas,
            "selected_candidate_id": None,
        },
        sort_keys=True,
        allow_nan=False,
    ).encode()
    file_sha256 = _export(output, raw)
    read_candidate_document(output, expected_sha256=file_sha256)
    return {
        "status": "PMOS_DC_COMPARISON_EXPORTED",
        "file_sha256": file_sha256,
        "goals": pair.goals,
        "selected_candidate_id": None,
        "execution_authorized": False,
        "new_simulations": 0,
        "new_extractions": 0,
        "new_reservations": 0,
    }


def _amplifier_width_compare(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.amplifier_sweeps import AmplifierQuery, AmplifierSweepResult
    from cadence_mcp_bridge.candidate_execution import (
        AmplifierWidthAnalysis,
        AmplifierWidthPair,
        associate_amplifier_width_pair,
    )
    from cadence_mcp_bridge.parameter_changes import ChangePlan, ChangeReadback

    request_path, request_sha256 = arguments.request
    request_path = _local_path(Path(request_path))
    request = _AmplifierWidthComparisonRequest.model_validate_json(
        read_candidate_document(request_path, expected_sha256=request_sha256)
    )
    common = (
        request.change_plan,
        request.readback,
        request.baseline_input,
        request.candidate_input,
        request.registration_evidence,
    )
    reserved = {request_path} | {_local_path(source.path) for source in common}
    for side in (request.dc, request.ac):
        reserved.update(
            _local_path(source.path)
            for source in (
                side.baseline_result,
                side.baseline_input,
            )
        )
        if side.child is not None:
            reserved.update(_retained_analysis_paths(side.child))
            reserved.add(_local_path(side.child.effective_input.path))
            if side.child.execution_plan is not None:
                reserved.add(_local_path(side.child.execution_plan.path))
    output = _output(arguments.output, reserved)

    def analysis(side: _AmplifierWidthSide) -> AmplifierWidthAnalysis:
        capture = json.loads(_comparison_document(side.baseline_result))
        source = AmplifierSweepResult.model_validate_json(json.dumps(capture["result"]))
        query = AmplifierQuery.model_validate_json(json.dumps(capture["query"]))
        if query.sweep_id != source.engine.sweep_id:
            raise OperationRejected("amplifier_candidate_retained_identity_mismatch")
        child = side.child
        return AmplifierWidthAnalysis(
            baseline=source,
            expected_baseline_sha256=side.baseline_result_sha256,
            baseline_input=_comparison_bytes(side.baseline_input),
            child=None if child is None else _retained_analysis_operation(child),
            child_input=None if child is None else _comparison_bytes(child.effective_input),
        )

    plan = ChangePlan.model_validate_json(_comparison_document(request.change_plan))
    pair = associate_amplifier_width_pair(
        plan,
        ChangeReadback.model_validate_json(_comparison_document(request.readback)),
        expected_plan_sha256=request.change_plan_sha256,
        baseline_input=_comparison_bytes(request.baseline_input),
        candidate_input=_comparison_bytes(request.candidate_input),
        registration_evidence=_comparison_document(request.registration_evidence),
        expected_registration_sha256=request.registration_evidence.sha256,
        dc=analysis(request.dc),
        ac=analysis(request.ac),
    )
    deltas = {}
    for row in (pair.dc, pair.ac):
        absolute, _, reason = candidate_metric_delta(
            row.child_value,
            row.baseline_value,
            baseline_present=True,
        )
        deltas[row.analysis] = {
            "absolute_delta": absolute,
            "reason": "available" if absolute is not None else row.reason or reason,
        }
    raw = json.dumps(
        {
            "association": pair.model_dump(mode="json"),
            "requested_width": plan.requested.model_dump(mode="json"),
            "request_sha256": request_sha256,
            "deltas": deltas,
            "selected_candidate_id": None,
        },
        sort_keys=True,
        allow_nan=False,
    ).encode()
    file_sha256 = _export(output, raw)
    saved = json.loads(read_candidate_document(output, expected_sha256=file_sha256))
    if AmplifierWidthPair.model_validate_json(json.dumps(saved["association"])) != pair:
        raise OperationRejected("amplifier_width_comparison_output_mismatch")
    return {
        "status": "AMPLIFIER_WIDTH_COMPARISON_EXPORTED",
        "file_sha256": file_sha256,
        "goals": pair.goals,
        "selected_candidate_id": None,
        "execution_authorized": pair.execution_authorized,
        "new_simulations": 0,
        "new_extractions": 0,
        "new_reservations": 0,
    }


def _retained_5656_payloads(
    context: ExecutionContext,
    custody: _AmpTerminalCustodyFiles,
    dc: FreshAmplifierWidthAnalysis,
    ac: FreshAmplifierWidthAnalysis,
) -> tuple[bytes | None, bytes | None]:
    from cadence_mcp_bridge.analysis_store import AnalysisStore

    path = _local_path(context.binding.analysis_journal)
    records = {}
    if os.path.lexists(path):
        with AnalysisStore(path).connection(create=False, read_only=True) as connection:
            for side in (dc, ac):
                if side.candidate is None:
                    continue
                operation_id = side.candidate.operation.query.operation_id
                try:
                    records[operation_id] = AnalysisStore._read_operation(connection, operation_id)
                except InvalidInputError:
                    continue

    payloads: list[bytes | None] = []
    for side, reference in ((dc, custody.dc), (ac, custody.ac)):
        operation = side.candidate.operation if side.candidate is not None else None
        record = records.get(operation.query.operation_id) if operation is not None else None
        if operation is not None and record != operation.record:
            raise OperationRejected("amplifier_custody_journal_record_differs")
        succeeded = record is not None and record.progress.phase == "SUCCEEDED"
        if succeeded != (reference is not None) or succeeded != (
            operation is not None and operation.report is not None
        ):
            raise OperationRejected("amplifier_custody_payload_requires_succeeded_record")
        payloads.append(None if reference is None else _comparison_document(reference))
    return payloads[0], payloads[1]


def _build_fresh_amplifier_comparison(
    reference: _PinnedComparisonFile,
    destination: Path | None,
    *,
    settings: Path | None = None,
    context_id: str | None = None,
    enrolled_context: ExecutionContext | None = None,
) -> tuple[bytes, FreshAmplifierWidthPair, Path | None]:
    from cadence_mcp_bridge.candidate_execution import (
        _AMP_5656_R2_CONTEXT_SHA256,
        _AMP_5656_R2_SETTINGS_SHA256,
        Amplifier5656AcSuccessorEvidence,
        AmplifierRetainedPolicyStep,
        FreshAmplifierOperation,
        FreshAmplifierOwnedCopyEvidence,
        FreshAmplifierStorageSuccessorEvidence,
        FreshAmplifierWidthAnalysis,
        SavedAmplifier5656Evidence,
        VerifiedAmplifierCopyChangeEvidence,
        associate_fresh_amplifier_width_pair,
    )
    from cadence_mcp_bridge.parameter_changes import ChangePlan, ChangeReadback

    request_path = _local_path(reference.path)
    request_sha256 = reference.sha256
    request = _FreshAmplifierWidthComparisonRequest.model_validate_json(
        read_candidate_document(request_path, expected_sha256=request_sha256)
    )
    common = (
        request.change_plan,
        request.readback,
        request.baseline_input,
        request.candidate_input,
        request.registration_evidence,
    )
    reserved = {request_path} | {_local_path(source.path) for source in common}
    successor = request.policy_successor
    if successor is not None:
        reserved.update(
            _local_path(ref.path) for ref in (
                successor.baseline_profile, successor.candidate_profile,
                successor.v7_apply_receipt, successor.successor_apply_receipt,
                successor.successor_policy_record,
            )
        )
        for step in successor.policy_steps:
            reserved.update(
                _local_path(ref.path) for ref in (step.apply_receipt, step.policy_record)
            )
    source = request.saved_source
    if source is not None:
        reserved.update(_local_path(ref.path) for ref in source.files())
    owned_copy = request.owned_copy
    if owned_copy is not None:
        reserved.update(
            _local_path(ref.path) for ref in (
                owned_copy.copy_receipt, owned_copy.preservation_receipt,
                owned_copy.technology_receipt, owned_copy.registration_receipt,
            )
        )
    for side in (request.dc, request.ac):
        for operation in (side.baseline, side.candidate):
            if operation is not None:
                reserved.update(_retained_analysis_paths(operation))
                if operation.effective_input is not None:
                    reserved.add(_local_path(operation.effective_input.path))
                if operation.execution_plan is not None:
                    reserved.add(_local_path(operation.execution_plan.path))
    custody_context = None
    ac_successor = None
    if source is not None:
        custody = source.terminal_custody
        if settings is None or not settings.is_absolute() or (
            enrolled_context is None and context_id is None
        ):
            raise OperationRejected("amplifier_external_settings_and_context_required")
        if _local_path(settings) != _local_path(custody.settings.path):
            raise OperationRejected("amplifier_custody_settings_path_differs")
        raw_settings = _read_candidate_bytes(
            settings, expected_sha256=custody.settings.sha256, limit=65_536,
        )
        if enrolled_context is None:
            contexts = validate_runtime_document(settings, raw_settings)
            custody_context = next(
                (item for item in contexts if item.binding.context_id == context_id), None,
            )
            reserved.update(_reserved(settings, contexts))
        else:
            custody_context = enrolled_context
        if custody_context is None or custody_context.context_sha256 != custody.context_sha256:
            raise OperationRejected("amplifier_custody_context_differs")
        if source.ac_successor is not None:
            prior = source.ac_successor.dc_settings
            if prior.sha256 != _AMP_5656_R2_SETTINGS_SHA256:
                raise OperationRejected("amplifier_original_dc_settings_pin_differs")
            prior_path = _local_path(prior.path)
            prior_raw = _read_candidate_bytes(
                prior_path, expected_sha256=prior.sha256, limit=65_536
            )
            prior_contexts = validate_runtime_document(prior_path, prior_raw)
            (dc_context,) = (
                item for item in prior_contexts
                if item.context_sha256 == _AMP_5656_R2_CONTEXT_SHA256
            )
            reserved.update(_reserved(prior_path, prior_contexts))
            ac_successor = Amplifier5656AcSuccessorEvidence(
                _comparison_document(source.ac_successor.scope), dc_context
            )
    elif settings is not None or context_id is not None or enrolled_context is not None:
        raise OperationRejected("amplifier_custody_requires_saved_source")
    output = _output(destination, reserved) if destination is not None else None
    policy_evidence = None if successor is None else FreshAmplifierStorageSuccessorEvidence(
        baseline_profile=_comparison_document(successor.baseline_profile),
        candidate_profile=_comparison_document(successor.candidate_profile),
        v7_apply_receipt=_comparison_document(successor.v7_apply_receipt),
        successor_apply_receipt=_comparison_document(successor.successor_apply_receipt),
        successor_apply_receipt_sha256=successor.successor_apply_receipt.sha256,
        successor_policy_record=_comparison_document(successor.successor_policy_record),
        successor_policy_record_sha256=successor.successor_policy_record.sha256,
        policy_steps=tuple(
            AmplifierRetainedPolicyStep(
                apply_receipt=_comparison_document(step.apply_receipt),
                apply_receipt_sha256=step.apply_receipt.sha256,
                policy_record=_comparison_document(step.policy_record),
                policy_record_sha256=step.policy_record.sha256,
            )
            for step in successor.policy_steps
        ),
    )
    copy_evidence = None if owned_copy is None else FreshAmplifierOwnedCopyEvidence(
        baseline_ade_state=owned_copy.baseline_ade_state,
        candidate_ade_state=owned_copy.candidate_ade_state,
        copy_receipt=_comparison_document(owned_copy.copy_receipt),
        copy_receipt_sha256=owned_copy.copy_receipt.sha256,
        preservation_receipt=_comparison_document(owned_copy.preservation_receipt),
        technology_receipt=_comparison_document(owned_copy.technology_receipt),
        technology_receipt_sha256=owned_copy.technology_receipt.sha256,
        registration_receipt=_comparison_document(owned_copy.registration_receipt),
        registration_receipt_sha256=owned_copy.registration_receipt.sha256,
    )

    def retained(
        operation: _AmplifierWidthChild | _FreshAmplifierCandidate | None,
    ) -> FreshAmplifierOperation | None:
        if operation is None:
            return None
        return FreshAmplifierOperation(
            operation=_retained_analysis_operation(operation),
            effective_input=(
                None if operation.effective_input is None
                else _comparison_bytes(operation.effective_input)
            ),
        )

    plan = ChangePlan.model_validate_json(_comparison_document(request.change_plan))
    dc = FreshAmplifierWidthAnalysis(retained(request.dc.baseline), retained(request.dc.candidate))
    ac = FreshAmplifierWidthAnalysis(retained(request.ac.baseline), retained(request.ac.candidate))
    saved_source = None
    if source is not None and custody_context is not None:
        dc_raw, ac_raw = _retained_5656_payloads(custody_context, source.terminal_custody, dc, ac)
        saved_source = SavedAmplifier5656Evidence(
            writer_request=_comparison_document(source.writer_request),
            writer_request_sha256=source.writer_request.sha256,
            writer=VerifiedAmplifierCopyChangeEvidence(
                original=_comparison_document(source.writer_original),
                original_sha256=source.writer_original.sha256,
                replay=_comparison_document(source.writer_replay),
                replay_sha256=source.writer_replay.sha256,
                receipt=_comparison_document(source.writer_receipt),
                receipt_sha256=source.writer_receipt.sha256,
            ),
            preflight=_comparison_document(source.preflight),
            export_receipt=_comparison_document(source.export_receipt),
            export_receipt_sha256=source.export_receipt.sha256,
            export_custody=_comparison_document(source.export_custody),
            export_custody_sha256=source.export_custody.sha256,
            runtime_manifest_sha256=source.runtime_manifest_sha256,
            runtime_registration_sha256=source.runtime_registration_sha256,
            dc_native_result=dc_raw,
            ac_native_result=ac_raw,
            export_dependency_observation=(
                _comparison_document(source.export_dependency_observation)
                if source.export_dependency_observation is not None else None
            ),
            ac_successor=ac_successor,
        )
    pair = associate_fresh_amplifier_width_pair(
        plan,
        ChangeReadback.model_validate_json(_comparison_document(request.readback)),
        expected_plan_sha256=request.change_plan_sha256,
        baseline_input=_comparison_bytes(request.baseline_input),
        candidate_input=_comparison_bytes(request.candidate_input),
        registration_evidence=_comparison_document(request.registration_evidence),
        expected_registration_sha256=request.registration_evidence.sha256,
        dc=dc,
        ac=ac,
        policy_successor=policy_evidence,
        owned_copy=copy_evidence,
        saved_source=saved_source,
        trusted_context=custody_context,
    )
    deltas = {}
    for row in (pair.dc, pair.ac):
        absolute, _, reason = candidate_metric_delta(
            row.candidate.value,
            row.baseline.value,
            baseline_present=row.baseline.value is not None,
        )
        deltas[row.analysis] = {
            "absolute_delta": absolute,
            "reason": reason,
        }
    raw = json.dumps(
        {
            "association": pair.model_dump(mode="json"),
            "requested_width": plan.requested.model_dump(mode="json"),
            "request_sha256": request_sha256,
            "deltas": deltas,
            "selected_candidate_id": pair.selected_candidate_id,
        },
        sort_keys=True,
        allow_nan=False,
    ).encode()
    return raw, pair, output


def verify_fresh_amplifier_comparison(
    reference: _PinnedComparisonFile,
    settings: Path | None,
    context: ExecutionContext,
    raw: bytes,
) -> None:
    if not reference.path.is_absolute():
        raise OperationRejected("amplifier_comparison_request_must_be_absolute")
    rebuilt, _, _ = _build_fresh_amplifier_comparison(
        reference, None, settings=settings, enrolled_context=context,
    )
    if rebuilt != raw:
        raise OperationRejected("amplifier_comparison_report_not_reproduced")


def _amplifier_fresh_width_compare(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.candidate_execution import FreshAmplifierWidthPair

    path, digest = arguments.request
    raw, pair, output = _build_fresh_amplifier_comparison(
        _PinnedComparisonFile(path=Path(path), sha256=digest), arguments.output,
        settings=arguments.settings, context_id=arguments.context,
    )
    assert output is not None
    file_sha256 = _export(output, raw)
    saved = json.loads(read_candidate_document(output, expected_sha256=file_sha256))
    if FreshAmplifierWidthPair.model_validate_json(json.dumps(saved["association"])) != pair:
        raise OperationRejected("amplifier_fresh_width_comparison_output_mismatch")
    return {
        "status": "AMPLIFIER_FRESH_WIDTH_COMPARISON_EXPORTED",
        "file_sha256": file_sha256,
        "goals": pair.goals,
        "selected_candidate_id": pair.selected_candidate_id,
        "execution_authorized": pair.execution_authorized,
        "new_simulations": 0,
        "new_extractions": 0,
        "new_reservations": 0,
    }


def _amplifier_saved_width_bias_compare(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge._native_rendering import partition_input
    from cadence_mcp_bridge.candidate_execution import (
        FreshAmplifierAnalysisPair,
        FreshAmplifierMeasurement,
        FreshAmplifierOperation,
        FreshAmplifierRevisionBinding,
        FreshAmplifierWidthBinding,
        PersistedBiasExportEvidence,
        associate_persisted_amplifier_bias,
        associate_saved_width_bias_analysis,
    )
    from cadence_mcp_bridge.parameter_changes import ChangePlan, ChangeReadback

    path, request_sha256 = arguments.request
    request_path = _local_path(Path(path))
    request = _SavedWidthBiasRequest.model_validate_json(
        read_candidate_document(request_path, expected_sha256=request_sha256)
    )
    if request.requested_bias.normalized != ("0.321", "V"):
        raise OperationRejected("candidate_saved_width_bias_point_invalid")

    binding = FreshAmplifierWidthBinding.model_validate_json(
        _comparison_document(request.width_binding)
    )
    reserved = {request_path, _local_path(request.width_binding.path)}
    persistence = request.persisted_bias_readback
    export_refs = request.export_evidence
    if persistence is not None:
        reserved.update(_local_path(ref.path) for ref in persistence.files())
        if persistence.persistence_baseline is not None:
            reserved.add(_local_path(persistence.persistence_baseline.path))
    if export_refs is not None:
        reserved.update(
            _local_path(ref.path)
            for ref in (
                export_refs.export,
                export_refs.policy_receipt,
                export_refs.baseline_profile,
                export_refs.candidate_profile,
                export_refs.reopened_receipt,
                export_refs.baseline_receipt,
                *export_refs.ac_persistence.files(),
            )
        )
    operation_ids = {
        pin.operation_id for pin in (binding.baseline.dc, binding.baseline.ac) if pin is not None
    }
    sides: tuple[tuple[Literal["dc", "ac"], _SavedWidthBiasSide], ...] = (
        ("dc", request.dc),
        ("ac", request.ac),
    )
    for mode, side in sides:
        center = binding.candidate.dc if mode == "dc" else binding.candidate.ac
        if center is None or (
            side.baseline.operation_id,
            side.baseline.plan_sha256,
            side.baseline.effective_input.sha256,
        ) != (center.operation_id, center.plan_sha256, center.input_sha256):
            raise OperationRejected("candidate_saved_width_bias_center_invalid")
        for operation_id in (center.operation_id, side.candidate_query.operation_id):
            if operation_id in operation_ids:
                raise OperationRejected("candidate_saved_width_bias_operation_reused")
            operation_ids.add(operation_id)
        for operation in (side.baseline, side.candidate):
            if operation is not None:
                reserved.update(_retained_analysis_paths(operation))
                reserved.add(_local_path(operation.effective_input.path))
                if operation.execution_plan is not None:
                    reserved.add(_local_path(operation.execution_plan.path))
    output = _output(arguments.output, reserved)

    saved_width = binding.candidate
    if persistence is not None and persistence.persistence_baseline is not None:
        saved_width = FreshAmplifierRevisionBinding.model_validate_json(
            _comparison_document(persistence.persistence_baseline)
        )
        if (
            saved_width.revision_sha256 != binding.candidate.revision_sha256
            or saved_width.testbench_revision_sha256 != binding.candidate.testbench_revision_sha256
            or saved_width.source_tree_sha256 != binding.candidate.source_tree_sha256
            or saved_width.dc is not None
            or saved_width.ac is not None
        ):
            raise OperationRejected("candidate_persistence_baseline_binding_invalid")

    def load_persistence(
        refs: _PersistedBiasInputs,
    ) -> tuple[ChangePlan, ChangeReadback, bytes | None, bytes | None]:
        plan = ChangePlan.model_validate_json(_comparison_document(refs.change_plan))
        readback = ChangeReadback.model_validate_json(_comparison_document(refs.readback))
        before = None if refs.baseline_input is None else _comparison_bytes(refs.baseline_input)
        after = None if refs.candidate_input is None else _comparison_bytes(refs.candidate_input)
        checked = associate_persisted_amplifier_bias(
            saved_width,
            plan,
            readback,
            expected_plan_sha256=refs.change_plan_sha256,
            expected_readback_sha256=refs.readback_sha256,
            baseline_input=before,
            candidate_input=after,
        )
        return plan, checked, before, after

    persisted = None
    dc_persistence = None
    if persistence is not None:
        dc_persistence = load_persistence(persistence)
        persisted = dc_persistence[1]

    export_by_mode: dict[str, PersistedBiasExportEvidence] = {}
    if export_refs is not None:
        if (
            persistence is None
            or persistence.persistence_baseline is None
            or dc_persistence is None
        ):
            raise OperationRejected("candidate_export_requires_matched_persistence")
        export = _comparison_document(export_refs.export)
        policy_receipt = _comparison_document(export_refs.policy_receipt)
        baseline_profile = _comparison_document(export_refs.baseline_profile)
        candidate_profile = _comparison_document(export_refs.candidate_profile)
        reopened_receipt = _comparison_document(export_refs.reopened_receipt)
        baseline_receipt = _comparison_document(export_refs.baseline_receipt)
        for mode, refs, loaded in (
            ("dc", persistence, dc_persistence),
            ("ac", export_refs.ac_persistence, load_persistence(export_refs.ac_persistence)),
        ):
            plan, checked, before, after = loaded
            if checked.status != "MATCHED" or before is None or after is None:
                raise OperationRejected("candidate_export_requires_matched_persistence")
            export_by_mode[mode] = PersistedBiasExportEvidence(
                readback=checked,
                export=export,
                export_sha256=export_refs.export.sha256,
                policy_receipt=policy_receipt,
                policy_receipt_sha256=export_refs.policy_receipt.sha256,
                baseline_profile=baseline_profile,
                candidate_profile=candidate_profile,
                reopened_receipt=reopened_receipt,
                persistence_baseline=saved_width,
                plan=plan,
                plan_sha256=refs.change_plan_sha256,
                readback_sha256=refs.readback_sha256,
                baseline_input=before,
                candidate_input=after,
                baseline_receipt=baseline_receipt,
            )

    pairs = {}
    deltas = {}
    executed_bias = {}
    for mode, side in sides:
        netlist_bias: dict[str, dict[str, str] | None] = {"baseline": None, "candidate": None}
        baseline = FreshAmplifierOperation(
            _retained_analysis_operation(side.baseline),
            _comparison_bytes(side.baseline.effective_input),
        )
        if side.candidate is None:
            retained_center = baseline.operation
            record = retained_center.record
            terminal = retained_center.expected_terminal_sha256
            if (
                retained_center.plan.plan_sha256 != retained_center.query.expected_plan_sha256
                or retained_center.plan.analysis != mode
                or (
                    terminal is not None
                    and (record is None or record.progress.provider_receipt_sha256 != terminal)
                )
            ):
                raise OperationRejected("candidate_saved_width_bias_center_invalid")
            pair = FreshAmplifierAnalysisPair(
                analysis=mode,
                metric_id="dc-supply-power-grid-v2" if mode == "dc" else "gain-10hz-grid-v1",
                unit="W" if mode == "dc" else "dB",
                baseline=FreshAmplifierMeasurement(
                    operation=retained_center.query,
                    terminal_sha256=terminal,
                    status=record.progress.phase if record is not None else "NOT_OBSERVED",
                    report=None,
                    value=None,
                    reason="candidate_evidence_unavailable_for_association",
                ),
                candidate=FreshAmplifierMeasurement(
                    operation=side.candidate_query,
                    terminal_sha256=None,
                    status="NOT_OBSERVED",
                    report=None,
                    value=None,
                    reason="retained_candidate_evidence_unavailable",
                ),
            )
        else:
            candidate = FreshAmplifierOperation(
                _retained_analysis_operation(side.candidate),
                _comparison_bytes(side.candidate.effective_input),
            )
            pair = associate_saved_width_bias_analysis(
                mode,
                baseline,
                candidate,
                saved_width=binding.candidate,
                baseline_input_sha256=side.baseline.effective_input.sha256,
                candidate_input_sha256=side.candidate.effective_input.sha256,
                candidate_query=side.candidate_query,
                requested_bias=request.requested_bias,
                export_evidence=export_by_mode.get(mode),
            )
            for name, row, raw in (
                ("baseline", pair.baseline, baseline.effective_input),
                ("candidate", pair.candidate, candidate.effective_input),
            ):
                if row.report is not None:
                    parameters, _, _, _ = partition_input(raw)  # type: ignore[no-untyped-call]
                    netlist_bias[name] = {"value": parameters["VBIASN"], "unit": "V"}
        pairs[mode] = pair
        absolute, _, reason = candidate_metric_delta(
            pair.candidate.value,
            pair.baseline.value,
            baseline_present=pair.baseline.value is not None,
        )
        deltas[mode] = {"absolute_delta": absolute, "reason": reason}
        executed_bias[mode] = netlist_bias

    payload = {
        "association": {
            "dc": pairs["dc"].model_dump(mode="json"),
            "ac": pairs["ac"].model_dump(mode="json"),
            "goals": "GOALS_NOT_PROVIDED",
            "selected_candidate_id": None,
            "execution_authorized": False,
        },
        "request_sha256": request_sha256,
        "width_binding_sha256": request.width_binding.sha256,
        "saved_revision_sha256": binding.candidate.revision_sha256,
        "saved_testbench_revision_sha256": binding.candidate.testbench_revision_sha256,
        "requested_vbiasn": request.requested_bias.model_dump(mode="json"),
        "executed_netlist_vbiasn": executed_bias,
        "saved_ade_bias_readback_status": "MISSING" if persisted is None else persisted.status,
        "deltas": deltas,
        "selected_candidate_id": None,
    }
    if persisted is not None:
        payload["persisted_bias_readback"] = persisted.model_dump(mode="json")
    if persistence is not None and persistence.persistence_baseline is not None:
        payload["persistence_baseline_sha256"] = persistence.persistence_baseline.sha256
    if export_refs is not None:
        payload["export_receipt_sha256"] = export_refs.export.sha256
        payload["export_policy_receipt_sha256"] = export_refs.policy_receipt.sha256
    encoded = json.dumps(payload, sort_keys=True, allow_nan=False).encode()
    file_sha256 = _export(output, encoded)
    if json.loads(read_candidate_document(output, expected_sha256=file_sha256)) != payload:
        raise OperationRejected("candidate_saved_width_bias_output_mismatch")
    return {
        "status": "AMPLIFIER_SAVED_WIDTH_BIAS_COMPARISON_EXPORTED",
        "file_sha256": file_sha256,
        "goals": "GOALS_NOT_PROVIDED",
        "selected_candidate_id": None,
        "execution_authorized": False,
        "new_simulations": 0,
        "new_extractions": 0,
        "new_reservations": 0,
    }


def _observe_amplifier_pm0(arguments: argparse.Namespace) -> dict[str, Any]:
    from cadence_mcp_bridge.parameter_changes import (
        AmplifierPm0InputObservation,
        observe_amplifier_pm0_input,
    )

    path, digest = arguments.request
    request_path = _local_path(Path(path))
    request = _AmplifierPm0ObservationRequest.model_validate_json(
        read_candidate_document(request_path, expected_sha256=digest)
    )
    baseline_input = _local_path(request.baseline_input)
    child_input = _local_path(request.child_input)
    output = _output(arguments.output, {request_path, baseline_input, child_input})
    observation = observe_amplifier_pm0_input(
        _read_candidate_bytes(baseline_input, expected_sha256=request.baseline.netlist_sha256),
        _read_candidate_bytes(child_input, expected_sha256=request.child.netlist_sha256),
        baseline=request.baseline,
        child=request.child,
        diagnostic_receipt_sha256=request.diagnostic_receipt_sha256,
        footprint_receipt_sha256=request.footprint_receipt_sha256,
        dfm_evidence_sha256=request.dfm_evidence_sha256,
        baseline_effective_dfm=request.baseline_effective_dfm,
        child_effective_dfm=request.child_effective_dfm,
    )
    file_sha256 = _export(output, observation.model_dump_json().encode("utf-8"))
    saved = AmplifierPm0InputObservation.model_validate_json(
        read_candidate_document(output, expected_sha256=file_sha256)
    )
    if saved != observation:
        raise OperationRejected("amplifier_pm0_observation_output_mismatch")
    return {
        "status": saved.status,
        "scope": saved.scope,
        "oa_footprint": saved.oa_footprint,
        "oa_change_status": saved.oa_change_status,
        "receipt_authentication": saved.receipt_authentication,
        "execution_authorized": saved.execution_authorized,
        "admission_authorized": saved.admission_authorized,
        "selection_authorized": saved.selection_authorized,
        "file_sha256": file_sha256,
    }


def candidates_cli(arguments: argparse.Namespace) -> int:
    remote_contact: bool | None = False
    action = arguments.candidates_action
    try:
        if action == "schema":
            result: dict[str, Any] = {
                "request_schema": CandidateBatchRequest.model_json_schema(),
                "observations_schema": OBSERVATIONS.json_schema(),
                "supported_dimensions": ["qualified_owned_copy_V", "qualified_owned_copy_A"],
                "wl": "UNSUPPORTED",
                "waveforms": "UNSUPPORTED_RETAINED_SCALARS_ONLY",
            }
            if arguments.schema_action == "select":
                from cadence_mcp_bridge.candidate_selection import CandidateSelectionRequest

                result = {"request_schema": CandidateSelectionRequest.model_json_schema()}
            elif arguments.schema_action == "amplifier-select":
                from cadence_mcp_bridge.amplifier_candidate_selection import (
                    AmplifierCandidateSelectionRequest,
                )

                result = {"request_schema": AmplifierCandidateSelectionRequest.model_json_schema()}
            elif arguments.schema_action == "amplifier-width-compare":
                result = {"request_schema": _AmplifierWidthComparisonRequest.model_json_schema()}
            elif arguments.schema_action == "amplifier-fresh-width-compare":
                result = {
                    "request_schema": _FreshAmplifierWidthComparisonRequest.model_json_schema(),
                }
            elif arguments.schema_action == "amplifier-saved-width-bias-compare":
                result = {"request_schema": _SavedWidthBiasRequest.model_json_schema()}
            elif arguments.schema_action == "observe-amplifier-pm0":
                result = {"request_schema": _AmplifierPm0ObservationRequest.model_json_schema()}
            elif arguments.schema_action == "compile-research-draft":
                from cadence_mcp_bridge.research_draft import DraftPort

                result = {"request_schema": DraftPort.model_json_schema()}
        elif action in ("compare", "csv"):
            inputs = {
                _local_path(getattr(arguments, name))
                for name in (("plan", "observations") if action == "compare" else ("comparison",))
            }
            output = _output(arguments.output, inputs)
            if action == "compare":
                plan = _load_plan(arguments.plan, arguments.expected_plan_sha256)
                observations = OBSERVATIONS.validate_json(
                    read_candidate_document(arguments.observations)
                )
                comparison = compare_candidate_reports(
                    plan, arguments.expected_plan_sha256, observations
                )
                raw = comparison.model_dump_json().encode("utf-8")
            else:
                comparison = CandidateComparison.model_validate_json(
                    read_candidate_document(arguments.comparison)
                )
                raw = render_candidate_csv(comparison)
            result = {
                "status": "CANDIDATE_COMPARISON_EXPORTED"
                if action == "compare"
                else "CANDIDATE_CSV_EXPORTED",
                "file_sha256": _export(output, raw),
                "candidate_count": len(comparison.rows),
                "verification_at_read": comparison.verification_at_read,
                "new_simulations": 0,
                "new_extractions": 0,
                "new_reservations": 0,
            }
            if action == "compare":
                result["comparison_sha256"] = canonical_digest(comparison)
        elif action == "select":
            from cadence_mcp_bridge.candidate_selection import (
                CandidateSelectionRequest,
                select_candidates,
            )

            output = _output(
                arguments.output,
                {_local_path(arguments.comparison), _local_path(arguments.request)},
            )
            comparison = CandidateComparison.model_validate_json(
                read_candidate_document(arguments.comparison)
            )
            selection_request = CandidateSelectionRequest.model_validate_json(
                read_candidate_document(arguments.request)
            )
            selection = select_candidates(
                comparison,
                arguments.expected_comparison_sha256,
                selection_request,
            )
            result = {
                "status": "CANDIDATE_SELECTION_EXPORTED",
                "selection_status": selection.status,
                "selected_candidate_id": selection.selected_candidate_id,
                "file_sha256": _export(output, selection.model_dump_json().encode("utf-8")),
                "new_simulations": 0,
                "new_extractions": 0,
                "new_reservations": 0,
            }
        elif action in ("compose", "collect"):
            result = _compose(arguments) if action == "compose" else _collect(arguments)
            result.update(new_simulations=0, new_extractions=0, new_reservations=0)
        elif action == "amplifier-select":
            result = _amplifier_select(arguments)
        elif action == "verify-change-readback":
            result = _verify_change_readback(arguments)
        elif action == "compile-research-draft":
            from cadence_mcp_bridge.research_adapters import ResearchCircuitRequest
            from cadence_mcp_bridge.research_draft import compile_research_draft

            draft_path, draft_sha = arguments.draft
            port_path, port_sha = arguments.port
            source_paths = {_local_path(Path(p)) for p in (draft_path, port_path)}
            output = _output(arguments.output, source_paths)
            draft_raw = _read_candidate_bytes(Path(draft_path), expected_sha256=draft_sha)
            port_raw = _read_candidate_bytes(Path(port_path), expected_sha256=port_sha)
            if arguments.static_preview:
                preview = compile_research_draft(draft_raw, port_raw, static_preview=True)
                status = "RESEARCH_CIRCUIT_STATIC_PREVIEW_EXPORTED"
                payload = preview.model_dump_json()
                definition_sha = canonical_digest(preview)
            else:
                definition = compile_research_draft(draft_raw, port_raw)
                status = "RESEARCH_CIRCUIT_REQUEST_EXPORTED"
                payload = ResearchCircuitRequest(definition=definition).model_dump_json()
                definition_sha = canonical_digest(definition)
            result = {
                "status": status,
                "file_sha256": _export_research(output, payload.encode()),
                "definition_sha256": definition_sha,
                "draft_sha256": draft_sha,
                "port_sha256": port_sha,
                "execution_authorized": False,
            }
        elif action == "verify-research-raw-netlist":
            from cadence_mcp_bridge.research_adapters import (
                ResearchMosBlockPlanningResult,
                ResearchMosBlockPreparation,
                compare_raw_netlist,
            )

            path, digest = arguments.netlist
            netlist_path = Path(path)
            output = _output(
                arguments.output, {_local_path(arguments.plan), _local_path(netlist_path)}
            )
            preparation: ResearchMosBlockPreparation = TypeAdapter(
                ResearchMosBlockPlanningResult | ResearchMosBlockPreparation
            ).validate_json(read_candidate_document(arguments.plan))
            if preparation.plan_sha256 != arguments.expected_plan_sha256:
                raise OperationRejected("research_mos_block_plan_digest_mismatch")
            netlist_result = compare_raw_netlist(
                preparation.plan,
                _read_candidate_bytes(netlist_path, expected_sha256=digest),
                expected_plan_sha256=arguments.expected_plan_sha256,
                expected_netlist_artifact_sha256=digest,
            )
            result = {
                "status": "RESEARCH_DUT_NETLIST_COMPARISON_EXPORTED",
                "file_sha256": _export_research(output, netlist_result.model_dump_json().encode()),
                "execution_authorized": False,
            }
        elif action in (
            "validate-research-circuit",
            "plan-research-mos-block",
            "verify-research-mos-block",
            "plan-registered-mos-change",
        ):
            from cadence_mcp_bridge.research_adapters import (
                RegisteredMosChangeRequest,
                ResearchCircuitRequest,
                ResearchMosBlockEvidenceRequest,
                ResearchMosBlockPlanningResult,
                ResearchMosBlockRequest,
                compare_mos_block,
                plan_mos,
                prepare_mos_block,
                validate_circuit,
            )
            path, digest = arguments.request
            document = read_candidate_document(Path(path), expected_sha256=digest)
            output = _output(arguments.output, {_local_path(Path(path))})
            local_result: VariableModel
            if action == "validate-research-circuit":
                definition_request = ResearchCircuitRequest.model_validate_json(document)
                local_result = validate_circuit(definition_request)
            elif action == "plan-research-mos-block":
                block_request = ResearchMosBlockRequest.model_validate_json(document)
                local_result = prepare_mos_block(block_request)
            elif action == "verify-research-mos-block":
                evidence_request = ResearchMosBlockEvidenceRequest.model_validate_json(document)
                local_result = compare_mos_block(evidence_request)
            else:
                local_result = plan_mos(RegisteredMosChangeRequest.model_validate_json(document))
            result = {
                "status": "RESEARCH_LOCAL_DOCUMENT_EXPORTED",
                "file_sha256": _export_research(
                    output, local_result.model_dump_json().encode("utf-8")
                ),
                "execution_authorized": False,
            }
            if isinstance(local_result, ResearchMosBlockPlanningResult):
                result.update(
                    wiring_mode=local_result.wiring_mode,
                    wiring_by_cell=local_result.wiring_by_cell,
                )
        elif action == "pmos-dc-compare":
            result = _pmos_dc_compare(arguments)
        elif action == "amplifier-width-compare":
            result = _amplifier_width_compare(arguments)
        elif action == "amplifier-fresh-width-compare":
            result = _amplifier_fresh_width_compare(arguments)
        elif action == "amplifier-saved-width-bias-compare":
            result = _amplifier_saved_width_bias_compare(arguments)
        elif action == "observe-amplifier-pm0":
            result = _observe_amplifier_pm0(arguments)
        else:
            contexts = load_runtime(_local_path(arguments.settings))
            context = next((c for c in contexts if c.binding.context_id == arguments.context), None)
            if context is None:
                raise OperationRejected("candidate_context_required")
            if action == "apply-pmos-default":
                from cadence_mcp_bridge.pmos_default_service import registered_pmos_default_change

                service = registered_pmos_default_change(context)
                remote_contact = None  # A failure after entering the adapter may follow dispatch.
                receipt = dispatch_pmos_default_change(arguments.request, service)
                remote_contact = receipt.dispatched_this_call
                result = receipt.model_dump(mode="json")
            elif action == "assemble-research-registration":
                from cadence_mcp_bridge.research_registration_cli import assemble_research

                result = assemble_research(arguments, context, contexts)
            elif action == "research-device-op-result":
                from cadence_mcp_bridge.native_service import NativeOperationService
                from cadence_mcp_bridge.research_adapters import device_op_result
                from cadence_mcp_bridge.research_measurements import DeviceOpQuery

                path, digest = arguments.request
                request_path = Path(path)
                output = _output(
                    arguments.output,
                    _reserved(arguments.settings, contexts) | {_local_path(request_path)},
                )
                op_request = DeviceOpQuery.model_validate_json(
                    read_candidate_document(request_path, expected_sha256=digest)
                )
                op_result = device_op_result(NativeOperationService(context), op_request)
                result = {
                    "status": op_result.status,
                    "reason": op_result.reason,
                    "file_sha256": _export_research(output, op_result.model_dump_json().encode()),
                    "new_simulations": op_result.new_simulations,
                    "new_extractions": op_result.new_extractions,
                    "new_reservations": op_result.new_reservations,
                }
            elif action in (
                "research-transient-result",
                "research-ac-gain-result",
                "research-supply-power-result",
            ):
                from cadence_mcp_bridge.native_service import NativeOperationService
                from cadence_mcp_bridge.research_adapters import (
                    ResearchAcGainRequest,
                    ResearchSupplyPowerRequest,
                    ResearchTransientRequest,
                    RetainedResearchResult,
                    ac_gain_result,
                    supply_power_result,
                    transient_result,
                )

                path, digest = arguments.request
                document = read_candidate_document(Path(path), expected_sha256=digest)
                output = _output(
                    arguments.output,
                    _reserved(arguments.settings, contexts) | {_local_path(Path(path))},
                )
                native = NativeOperationService(context)
                retained_result: RetainedResearchResult
                if action == "research-transient-result":
                    transient = ResearchTransientRequest.model_validate_json(document)
                    remote_contact = None
                    retained_result = asyncio.run(transient_result(native, transient))
                elif action == "research-ac-gain-result":
                    gain = ResearchAcGainRequest.model_validate_json(document)
                    remote_contact = None
                    retained_result = asyncio.run(ac_gain_result(native, gain))
                else:
                    supplies = ResearchSupplyPowerRequest.model_validate_json(document)
                    remote_contact = None
                    retained_result = asyncio.run(supply_power_result(native, supplies))
                remote_contact = retained_result.remote_contact
                raw_result = retained_result.model_dump_json().encode("utf-8")
                result = {
                    "status": "RESEARCH_RETAINED_RESULT_EXPORTED",
                    "file_sha256": _export_research(output, raw_result),
                    "new_simulations": retained_result.new_simulations,
                    "new_extractions": retained_result.new_extractions,
                    "new_reservations": retained_result.new_reservations,
                }
            elif action == "plan":
                output = _output(
                    arguments.output,
                    _reserved(arguments.settings, contexts)
                    | {
                        _local_path(arguments.request),
                    },
                )
                binding = context.binding
                if binding.operator_grant is None or binding.operator_grant_sha256 is None:
                    raise OperationRejected("candidate_existing_grant_required")
                grant, digest = load_grant(binding.operator_grant, binding.operator_grant_sha256)
                request = CandidateBatchRequest.model_validate_json(
                    read_candidate_document(arguments.request)
                )
                plan = prepare_candidate_plan(context, grant, digest, request, int(time.time()))
                result = {
                    "status": "LOCAL_CANDIDATE_PLAN_PREPARED_NOT_ADMITTED",
                    "plan_sha256": plan.plan_sha256,
                    "plan": plan.model_dump(mode="json"),
                    "file_sha256": _export(output, plan.model_dump_json().encode("utf-8")),
                    "new_simulations": 0,
                    "new_reservations": 0,
                    "admission_created": False,
                }
            else:
                from cadence_mcp_bridge.candidate_batches import (
                    CandidateBatchQuery,
                    CandidateBatchSubmission,
                    CandidateBatchSupervisor,
                )
                from cadence_mcp_bridge.native_service import NativeOperationService

                plan = _load_plan(arguments.plan, arguments.expected_plan_sha256)
                if action in ("submit", "advance") and not getattr(
                    arguments, "experimental_candidates", False
                ):
                    raise OperationRejected("candidate_explicit_opt_in_required")
                supervisor = CandidateBatchSupervisor(NativeOperationService(context))
                query = CandidateBatchQuery(
                    batch_id=plan.request.batch_id, expected_plan_sha256=plan.plan_sha256
                )
                if action == "capture":
                    output = _output(
                        arguments.output,
                        _reserved(arguments.settings, contexts)
                        | {
                            _local_path(arguments.plan),
                        },
                    )

                async def observe() -> dict[str, Any]:
                    if action == "capture":
                        # Status is reconciliation only. The saved manifest and every
                        # retained durable identity are checked before any result read.
                        await supervisor.status(query)
                        if supervisor.store.read(query) != plan:
                            raise OperationRejected("candidate_capture_manifest_changed")
                        observations = []
                        for candidate, point in zip(
                            plan.request.candidates, plan.plans, strict=True
                        ):
                            record = None
                            report = None
                            unavailable: Literal["retained_report_read_failed"] | None = None
                            if supervisor.store.admitted(candidate.operation_id):
                                record = supervisor.native.lifecycle.store.operation(
                                    candidate.operation_id
                                )
                                if (
                                    record.operation_id != candidate.operation_id
                                    or record.plan != point
                                ):
                                    raise OperationRejected("candidate_capture_identity_mismatch")
                                if record.progress.phase == "SUCCEEDED":
                                    try:
                                        report = await capture_report(
                                            supervisor.native,
                                            candidate.operation_id,
                                            point.plan_sha256,
                                        )
                                    except (OSError, ValueError, BridgeError, KeyError, TypeError):
                                        unavailable = "retained_report_read_failed"
                            observations.append(
                                CandidateObservation(
                                    candidate_id=candidate.candidate_id,
                                    record=record,
                                    report=report,
                                    unavailable_reason=unavailable,
                                )
                            )
                        raw = OBSERVATIONS.dump_json(tuple(observations))
                        return {
                            "status": "CANDIDATE_OBSERVATIONS_CAPTURED",
                            "file_sha256": _export(output, raw),
                            "candidate_count": len(observations),
                            "unavailable_reports": sum(
                                o.unavailable_reason is not None for o in observations
                            ),
                            "verification_scope": (
                                "REGISTERED_PROVIDER_READ_AT_CAPTURE_IMPORT_IS_CONTENT_ONLY"
                            ),
                            "new_simulations": 0,
                            "new_extractions": 0,
                            "new_reservations": 0,
                        }
                    observation: Any
                    if action == "submit":
                        observation = await supervisor.submit(
                            CandidateBatchSubmission(
                                **query.model_dump(),
                                request=plan.request,
                            )
                        )
                    elif action == "advance":
                        observation = await supervisor.advance(query)
                    elif action == "status":
                        observation = await supervisor.status(query)
                    else:
                        observation = await supervisor.result(query)
                    projected: dict[str, Any] = observation.model_dump(mode="json")
                    return projected

                remote_contact = None  # A failed transport can have an unknown outcome.
                result = asyncio.run(observe())
                result["experimental_candidates"] = True
        result.update(remote_contact=remote_contact, budget_reset_or_refund=False)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        return 0
    except RoutingError as exc:
        print(json.dumps({"status": "SCHEMATIC_ROUTING_REJECTED", "reason": str(exc)}))
        return 2
    except (OSError, ValueError, BridgeError, sqlite3.Error, KeyError, TypeError, RecursionError):
        if action == "apply-pmos-default":
            guidance = (
                "Check the registered PMOS change, context and exact request. "
                "Review retained evidence before retrying."
            )
        elif action in (
            "compose",
            "collect",
            "select",
            "amplifier-select",
            "verify-change-readback",
            "compile-research-draft",
            "validate-research-circuit",
            "plan-research-mos-block",
            "verify-research-mos-block",
            "verify-research-raw-netlist",
            "assemble-research-registration",
            "plan-registered-mos-change",
            "pmos-dc-compare",
            "amplifier-width-compare",
            "amplifier-fresh-width-compare",
            "amplifier-saved-width-bias-compare",
            "observe-amplifier-pm0",
        ):
            guidance = "Check pinned local documents and use a new output file."
        elif action in (
            "research-transient-result", "research-ac-gain-result", "research-supply-power-result",
            "research-device-op-result",
        ):
            guidance = "Check the registered operation, exact plan digest and new output path."
        else:
            guidance = (
                "Check complete registered V/A inputs, fixed evidence, IDs and grant. "
                "Reconcile unknown or running work before advancing; W/L is unsupported."
            )
        print(
            json.dumps(
                {
                    "status": "CANDIDATE_WORKFLOW_REJECTED",
                    "remote_contact": remote_contact,
                    "guidance": guidance,
                    "budget_reset_or_refund": False,
                }
            )
        )
        return 2
