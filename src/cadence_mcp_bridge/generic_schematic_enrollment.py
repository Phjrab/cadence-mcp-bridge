"""Prepare prospective stock registrations and bind a separately issued operator grant."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5

from pydantic import Field

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.generic_ade import AcInputs, TranInputs
from cadence_mcp_bridge.generic_measurements import NodeSignal, TransferSignal
from cadence_mcp_bridge.generic_schematic_cli import SchematicCatalog, registered
from cadence_mcp_bridge.generic_schematic_collector_site import CollectorEnrollment
from cadence_mcp_bridge.generic_schematic_evidence import AnalysisKind
from cadence_mcp_bridge.generic_schematic_site import SchematicSiteConfig
from cadence_mcp_bridge.generic_schematic_solve import SolveEnrollment
from cadence_mcp_bridge.generic_schematic_workflow import (
    GenericSchematicCase,
    StageReceipt,
    digest,
)
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.native_registration import (
    DcSelection,
    LibrarySelection,
    ModelSelection,
    ReaderDefinition,
    RegistrationObservation,
    RegistrationProbeRequest,
    prepared,
)
from cadence_mcp_bridge.native_runtime import RemotePath
from cadence_mcp_bridge.native_service import (
    NativeOperationRequest,
    NativeOperationService,
    NativeOperationSubmission,
)
from cadence_mcp_bridge.prelayout_operator import ContextPin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.prelayout_workflow_evidence import document
from cadence_mcp_bridge.research_circuit import Analysis
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel


class RegistrationSite(VariableModel):
    """One verified external cell/state pair and the prospective native request."""

    native_operation_id: OperationId
    design_id: LogicalId
    analysis_id: LogicalId
    measurement_id: LogicalId
    result_reservation_bytes: int = Field(gt=0, le=1 << 40)
    source_cell: RemotePath
    source_state: RemotePath
    source_cell_sha256: Digest
    source_state_sha256: Digest
    input_sha256: Digest
    libraries: tuple[LibrarySelection, ...]


class PreparedSolve(VariableModel):
    schema_version: Literal[1, 2]
    site_sha256: Digest
    case_sha256: Digest
    stage_operation_id: str
    analysis: AnalysisKind
    netlist_receipt_sha256: Digest
    original: ReportLeaf
    source: RegistrationSite
    probe: RegistrationProbeRequest
    reader: ReaderDefinition
    collector_signals: tuple[str, ...]


class InstalledStock(VariableModel):
    """Operator-installed inputs, including the original stock probe response."""

    context: ContextPin
    runtime_manifest: ReportLeaf
    compiled_registration: ReportLeaf
    observation: ReportLeaf
    runtime_loader: ReportLeaf
    jobs_root: RemotePath


def _packet(output: Path, documents: dict[str, VariableModel]) -> None:
    """Publish all sibling files together; an identical completed packet can be reused."""
    output = output.absolute()
    blobs = {
        name: doc.model_dump_json(
            indent=2,
            exclude={"dc_recoveries"}
            if isinstance(doc, SchematicCatalog) and not doc.dc_recoveries
            else None,
        ).encode()
        for name, doc in documents.items()
    }

    def existing() -> None:
        if set(p.name for p in output.iterdir()) != set(blobs) or any(
            (output / name).read_bytes() != blob for name, blob in blobs.items()
        ):
            raise ValueError("existing preparation output has different contents")

    if output.exists():
        existing()
        return
    # On Windows mkdtemp gives its creator an exclusive DACL. Renaming a child
    # of that directory would deny the operator selected on the destination parent.
    stage = output.parent / (".schematic-packet-" + uuid4().hex)
    stage.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    try:
        for name, blob in blobs.items():
            (stage / name).write_bytes(blob)
        try:
            stage.rename(output)
        except OSError:
            if not output.is_dir():
                raise
            existing()
    finally:
        if stage.exists():
            for name in blobs:
                (stage / name).unlink(missing_ok=True)
            stage.rmdir()


def _stock_reader(
    case: GenericSchematicCase,
    analysis: Analysis,
    measurement_id: str,
    signals: tuple[str, ...],
    version: Literal[1, 2],
) -> ReaderDefinition:
    # Stock result extraction covers voltage channels. The separately enrolled collector
    # reads all specified currents, complex gains and transient windows from the same PSF.
    voltages = [s for s in signals if ":" not in s]
    if version == 2 and analysis.kind == "dc":
        # The stock reader accepts only the top-level PSF notation. Nested
        # measurements still go to the generic reader with the full hierarchy.
        voltages = [s for s in voltages if s.count("/") == 1]
    if not voltages:
        bench = next(c for c in case.definition.circuits if c.name == case.definition.bench)
        top_net = next((n for n in bench.nets if n != case.ground_net), None)
        if top_net is None:
            raise ValueError("stock voltage reader requires a top-level nonground bench net")
        voltages = ["/" + top_net]
    nodes = tuple(NodeSignal(logical_id=f"node-{i}", selector=s) for i, s in enumerate(voltages))
    transfer = None
    if analysis.kind == "ac":
        ratio = next((r for r in case.rules if r.analysis == "ac" and len(r.signals) == 2), None)
        if ratio is None or analysis.start_hz is None:
            raise ValueError("stock AC registration requires an input/output transfer")
        ids = {n.selector: n.logical_id for n in nodes}
        transfer = TransferSignal(
            positive_input=ids[ratio.signals[1]],
            negative_input=None,
            positive_output=ids[ratio.signals[0]],
            negative_output=None,
            gain_frequencies_hz=(analysis.start_hz,),
        )
    return ReaderDefinition(
        measurement_id=measurement_id,
        nodes=nodes,
        sources=(),
        transfer=transfer,
        maximum_samples=4096 if analysis.kind == "tran" else 256,
    )


def prepare(
    catalog: SchematicCatalog,
    alias: str,
    mode: AnalysisKind,
    source: RegistrationSite,
    output: Path,
    *,
    version: Literal[1, 2] | None = None,
) -> PreparedSolve:
    case = GenericSchematicCase.model_validate_json(leaf_bytes(catalog.cases[alias]))
    analysis = next((a for a in case.definition.analyses if a.kind == mode), None)
    if analysis is None or PurePosixPath(source.source_cell).name != case.definition.bench:
        raise ValueError("source or analysis differs from the declared testbench")
    result = registered(catalog, alias, "lookup", "netlist")
    identity = str(uuid5(UUID(case.operation_id), "netlist"))
    with AnalysisStore(catalog.journal).connection(create=False, read_only=True) as db:
        row = db.execute("SELECT receipt FROM schematic_stages WHERE id=?", (identity,)).fetchone()
    if result["evidence_verified"] != ["save", "reopen", "netlist"] or not row or not row[0]:
        raise ValueError("verified save, independent reopen and original netlist required")
    receipt = StageReceipt.model_validate_json(row[0])
    receipt_sha = digest(receipt.model_dump(mode="json"))
    if receipt_sha != result["receipts"]["netlist"]:
        raise ValueError("netlist receipt changed during preparation")
    site = SchematicSiteConfig.model_validate_json(leaf_bytes(catalog.site))
    deck = receipt.artifacts[mode]
    if deck.sha256 != source.input_sha256:
        raise ValueError("registration source does not match the captured original input")
    original = ReportLeaf(path=site.evidence_root / deck.path, sha256=deck.sha256)
    leaf_bytes(original)
    inputs: DcSelection | TranInputs | AcInputs
    if mode == "dc":
        inputs = DcSelection(analysis="dc", mode="saved_operating_point")
    elif mode == "ac":
        inputs = AcInputs(
            analysis="ac",
            start_hz=str(analysis.start_hz),
            stop_hz=str(analysis.stop_hz),
            points_per_decade=int(analysis.points_per_decade or 0),
        )
    else:
        inputs = TranInputs(
            analysis="tran",
            stop_s=str(analysis.stop_s),
            maxstep_s=str(analysis.max_step_s),
            method="gear2only",
        )
    probe = RegistrationProbeRequest(
        schema_version=1,
        source_cell=source.source_cell,
        source_state=source.source_state,
        libraries=source.libraries,
        model_includes=(ModelSelection(path=site.model_include, section=case.corner),),
        inputs=inputs,
        baseline_netlist=original.path,
        validation_request=NativeOperationRequest(
            schema_version=1,
            design_id=source.design_id,
            analysis_id=source.analysis_id,
            values=(),
            result_reservation_bytes=source.result_reservation_bytes,
        ),
    )
    picks = tuple(sorted({s for r in case.rules if r.analysis == mode for s in r.signals}))
    if version is None:
        prior = output / "preparation.json"
        if prior.is_file():
            version = PreparedSolve.model_validate_json(prior.read_bytes()).schema_version
        else:
            version = (
                2 if mode == "dc" and any(":" not in s and s.count("/") > 1 for s in picks) else 1
            )
    reader = _stock_reader(case, analysis, source.measurement_id, picks, version)
    prepared = PreparedSolve(
        schema_version=version,
        site_sha256=catalog.site.sha256,
        case_sha256=case.acquisition_sha256,
        stage_operation_id=str(uuid5(UUID(case.operation_id), "solve_" + mode)),
        analysis=mode,
        netlist_receipt_sha256=receipt_sha,
        original=original,
        source=source,
        probe=probe,
        reader=reader,
        collector_signals=picks,
    )
    _packet(output, {"preparation.json": prepared, "probe.json": probe, "reader.json": reader})
    return prepared


def bind(
    catalog: SchematicCatalog,
    alias: str,
    preparation: PreparedSolve,
    installed: InstalledStock,
    output: Path,
) -> SchematicCatalog:
    """Bind a previously prepared route to an issued grant without submitting a solve."""
    source = preparation.source
    stage = "solve_" + preparation.analysis
    for other_alias, stages in catalog.solves.items():
        for other_stage, enrolled in stages.items():
            if (other_alias, other_stage) == (alias, stage):
                continue
            previous = SolveEnrollment.model_validate_json(leaf_bytes(enrolled))
            if previous.submission.operation_id == source.native_operation_id:
                raise ValueError("native operation is already bound to a different solve")
    with TemporaryDirectory() as temp:
        fresh = prepare(
            catalog,
            alias,
            preparation.analysis,
            source,
            Path(temp) / "verify",
            version=preparation.schema_version,
        )
    if fresh.model_dump(mode="json") != preparation.model_dump(mode="json"):
        raise ValueError("prepared source, case or stage differs from retained evidence")
    observation = RegistrationObservation.model_validate_json(leaf_bytes(installed.observation))
    manifest = document(installed.runtime_manifest)
    registration = document(installed.compiled_registration)
    ctx = installed.context.resolve()
    _, expected_ade, baseline_sha = prepared(ctx, preparation.probe)
    observed_ade = observation.ade.model_dump(mode="json")
    routes = registration["routes"]
    matching = [
        r
        for r in routes
        if (r["design_id"], r["analysis_id"]) == (source.design_id, source.analysis_id)
    ]
    if len(matching) != 1:
        raise ValueError("expected one enrolled stock route")
    route = matching[0]
    reader = route["reader"]
    options = preparation.reader.model_dump(mode="json", exclude={"saved_summary_only"})
    if (
        manifest["registration_sha256"] != installed.compiled_registration.sha256
        or ctx.binding.runner_sha256 != installed.runtime_manifest.sha256
        or route["analysis"] != preparation.analysis
        or route["variables"]
        or any(reader[k] != v for k, v in options.items())
        or observation.baseline_input_sha256 != baseline_sha
        or baseline_sha != preparation.original.sha256
        or any(observed_ade.get(key) != value for key, value in expected_ade.items())
        or [(v.name, v.path) for v in observation.libraries]
        != [(v.name, v.path) for v in preparation.probe.libraries]
        or [(v.path, v.section) for v in observation.ade.model_includes]
        != [(v.path, v.section) for v in preparation.probe.model_includes]
        or observation.ade.source_tree_sha256 != source.source_cell_sha256
        or observation.ade.ade_state_tree_sha256 != source.source_state_sha256
        or (observation.source_cell, route["source_cell"])
        != (source.source_cell, source.source_cell)
        or (observation.source_state, route["source_state"])
        != (source.source_state, source.source_state)
        or route["ade"] != observation.ade.model_dump(mode="json")
        or route["libraries"] != [x.model_dump(mode="json") for x in observation.libraries]
        or route["model_files"] != [x.model_dump(mode="json") for x in observation.model_files]
    ):
        raise ValueError("installed stock observation or compiled route differs from preparation")
    leaf_bytes(installed.runtime_loader)
    req = NativeOperationRequest.model_validate_json(
        preparation.probe.validation_request.model_dump_json()
    )
    plan = asyncio.run(NativeOperationService(ctx).plan(req))
    submission = NativeOperationSubmission(
        operation_id=source.native_operation_id, expected_plan_sha256=plan.plan_sha256, request=req
    )
    collector = CollectorEnrollment(
        schema_version=1,
        context=installed.context,
        case_sha256=preparation.case_sha256,
        native_operation_id=source.native_operation_id,
        plan_sha256=plan.plan_sha256,
        runtime_loader=installed.runtime_loader,
        runtime_sha256=installed.runtime_manifest.sha256,
        provider_sha256=manifest["files"]["provider.py"]["sha256"],
        active_route_count=len(routes),
        analysis_id=source.analysis_id,
        source_cell_sha256=source.source_cell_sha256,
        state_sha256=source.source_state_sha256,
        jobs_root=installed.jobs_root,
    )

    def ref(name: str, model: VariableModel) -> ReportLeaf:
        return ReportLeaf(
            path=output.absolute() / name,
            sha256=hashlib.sha256(model.model_dump_json(indent=2).encode()).hexdigest(),
        )

    solve = SolveEnrollment(
        case_sha256=preparation.case_sha256,
        context=installed.context,
        submission=submission,
        runtime_manifest=installed.runtime_manifest,
        compiled_registration=installed.compiled_registration,
        diagnostic_input=preparation.original,
        source_tree_sha256=source.source_cell_sha256,
        collector=ref("collector.json", collector),
    )
    original: dict[str, Any] = catalog.model_dump(mode="json")
    slots = original["solves"].setdefault(alias, {})
    leaf = ref("solve.json", solve).model_dump(mode="json")
    if stage in slots and slots[stage] != leaf:
        raise ValueError("catalog already has a different enrollment for this stage")
    slots[stage] = leaf
    updated = SchematicCatalog.model_validate_json(json.dumps(original))
    _packet(output, {"collector.json": collector, "solve.json": solve, "catalog.json": updated})
    return updated
