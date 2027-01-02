"""One durable acquisition and repeatable analyses for a declared GPDK schematic."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from math import isclose
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any, Literal, Protocol, Self
from uuid import UUID, uuid5

from pydantic import Field, TypeAdapter, model_validator

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.domain_provisioning import _closed_document
from cadence_mcp_bridge.generic_schematic_evidence import (
    GenericMeasurementRule,
    GenericTraceFrame,
    measure_frame,
    validate_rule_selectors,
    verify_generic_netlist,
)
from cadence_mcp_bridge.generic_schematic_readback import retained_library, verify_readback
from cadence_mcp_bridge.library_visibility import Visibility, check_visibility
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.research_circuit import (
    Mos,
    Name,
    ResearchCircuit,
    VoltageSource,
    _validate_research_graph,
)
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


def digest(value: object) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(blob).hexdigest()


class GenericSchematicDefinition(ResearchCircuit):
    @model_validator(mode="after")
    def hierarchy(self) -> Self:
        _validate_research_graph(self, allow_bench_output_ports=True)
        return self


class GenericSchematicCase(VariableModel):
    schema_version: Literal[1]
    operation_id: OperationId
    definition: GenericSchematicDefinition
    ground_net: Name
    corner: Literal["NN"]
    rules: Annotated[tuple[GenericMeasurementRule, ...], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def qualified_scope(self) -> Self:
        definition = self.definition
        bench = next(c for c in definition.circuits if c.name == definition.bench)
        if self.ground_net not in bench.nets or definition.unresolved:
            raise ValueError("expected a resolved schematic and declared bench ground")
        if {r.analysis for r in self.rules} != {a.kind for a in definition.analyses}:
            raise ValueError("each analysis requires its own measurement criteria")
        if len({r.name for r in self.rules}) != len(self.rules):
            raise ValueError("duplicate measurement name")
        if definition.source.status == "unconfirmed":
            raise ValueError("unresolved source provenance")
        for cell in definition.circuits:
            contacts = Counter(link.net for i in cell.instances for link in i.links)
            ports = {p.net for p in cell.ports}
            for net in cell.nets:
                if net not in ports and not net.endswith("!") and contacts[net] < 2:
                    raise ValueError(f"floating internal net {cell.name}/{net}")
            for device in cell.instances:
                if isinstance(device, Mos):
                    master = device.master
                    if (
                        (master.library, master.cell, master.view)
                        != ("gpdk090", device.kind + "1v", "symbol")
                        or device.spectre is None
                        or device.spectre.model != "gpdk090_" + master.cell
                        or device.geometry.generation_observation is None
                        or any(
                            s.status == "unconfirmed"
                            for s in (
                                device.geometry.source,
                                device.master_source,
                                device.spectre.source,
                            )
                        )
                    ):
                        raise ValueError("unsupported master or unbound GPDK090 MOS geometry")
                if isinstance(device, VoltageSource) and (
                    device.dc_variable is not None
                    or (device.pulse is not None and float(device.ac_magnitude_v) != 0)
                ):
                    raise ValueError("variable DC or combined pulse/AC source is unsupported")
        validate_rule_selectors(definition, self.rules)
        return self

    @property
    def acquisition_sha256(self) -> str:
        # Conditions, device and model provenance, stimuli, hierarchy, and the saved
        # signals are immutable. Windows and acceptance thresholds use retained traces.
        data = self.model_dump(mode="json", exclude={"rules", "operation_id"})
        data["saved_signals"] = {
            a.kind: sorted({s for r in self.rules if r.analysis == a.kind for s in r.signals})
            for a in self.definition.analyses
        }
        return digest(data)

    @property
    def stages(self) -> tuple[str, ...]:
        return ("save", "reopen", "netlist", *("solve_" + a.kind for a in self.definition.analyses))


class EvidenceFile(VariableModel):
    path: Annotated[str, Field(min_length=1, max_length=512)]
    sha256: Digest

    def read(self, root: Path) -> bytes:
        # Require a portable relative name. _read_op_artifact also checks every
        # actual component, hardlink count, size and the digest of the opened file.
        import re

        if any(not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", s) for s in self.path.split("/")):
            raise ValueError("invalid evidence path")
        return _read_op_artifact(root / self.path, self.sha256, limit=8 << 20)


class StageReceipt(VariableModel):
    status: Literal["absent", "running", "failed", "unknown", "blocked", "succeeded"]
    operation_id: str
    stage: str
    case_sha256: Digest
    site_sha256: Digest
    predecessor_sha256: Digest | None
    artifacts: dict[str, EvidenceFile] = Field(default_factory=dict, max_length=16)
    detail: str = Field(default="", max_length=512)


class SchematicSite(Protocol):
    evidence_root: Path
    identity_sha256: str
    model_include: str

    def exchange(self, action: str, request: dict[str, Any]) -> Mapping[str, Any]: ...


def stage_request(
    case: GenericSchematicCase,
    stage: str,
    predecessor_sha256: str | None,
    site_sha256: str,
) -> dict[str, Any]:
    if stage not in case.stages:
        raise ValueError("unknown schematic stage")
    return dict(
        schema_version=1,
        case=case.model_dump(mode="json"),
        case_sha256=case.acquisition_sha256,
        site_sha256=site_sha256,
        stage=stage,
        operation_id=str(uuid5(UUID(case.operation_id), stage)),
        predecessor_sha256=predecessor_sha256,
    )


def _response(request: dict[str, Any], data: Mapping[str, Any]) -> StageReceipt:
    row = StageReceipt.model_validate(data)
    for key in ("stage", "operation_id", "case_sha256", "site_sha256", "predecessor_sha256"):
        if getattr(row, key) != request[key]:
            raise ValueError("schematic receipt identity or stage chain changed")
    return row


def _json(raw: bytes) -> Any:
    _closed_document(raw, max_bytes=8 << 20)
    return json.loads(raw)


def _verify(
    receipt: StageReceipt,
    site: SchematicSite,
    case: GenericSchematicCase,
    history: dict[str, StageReceipt],
    metrics: list[dict[str, Any]],
    *,
    from_journal: bool,
) -> None:
    files = receipt.artifacts
    stage = receipt.stage
    if stage in ("save", "reopen", "netlist"):
        kinds = tuple(a.kind for a in case.definition.analyses)
        require = {"save": {"oa"}, "reopen": {"oa", "readback"}, "netlist": {"oa", *kinds}}[stage]
        if not require <= files.keys():
            raise ValueError("missing original schematic evidence")
        views = TypeAdapter(dict[str, Digest]).validate_python(
            _json(files["oa"].read(site.evidence_root))
        )
        expected = {f"{c.name}/schematic" for c in case.definition.circuits}
        expected.update(
            f"{c.name}/symbol" for c in case.definition.circuits if c.symbol is not None
        )
        if expected != views.keys():
            raise ValueError("saved OA views differ from declared revision")
        if stage != "save" and views != _json(
            history["save"].artifacts["oa"].read(site.evidence_root)
        ):
            raise ValueError("reopened or netlisted OA revision differs from saved revision")
        if stage == "reopen":
            # Only previously verified receipts from this exact site and operation
            # may supply their historical library. New responses need the operator
            # binding even for a status-only call.
            raw = files["readback"].read(site.evidence_root)
            library = (
                retained_library(case.definition, raw)
                if from_journal
                else getattr(site, "design_library", None)
            )
            verify_readback(case.definition, receipt.operation_id, raw, design_library=library)
        if stage == "netlist":
            for analysis in kinds:
                _verify_deck(site, case, analysis, files[analysis])
        return
    kind = stage.removeprefix("solve_")
    if receipt.detail == "independent_dc_psf_read_after_EXTRACTION_FAILED":
        if kind != "dc":
            raise ValueError("recovered DC capture attached to another analysis")
        for name in (
            "paid_custody",
            "spectre_log",
            "stock_reader",
            "stock_frame",
            "collector",
            "raw_frame",
        ):
            files[name].read(site.evidence_root)
    used = _verify_deck(site, case, kind, files["input"])
    registered = history["netlist"].artifacts[kind]
    if (
        registered.sha256 != files["input"].sha256
        and _verify_deck(site, case, kind, registered) != used
    ):
        raise ValueError("solver input differs electrically from candidate OA netlist")
    psf = _json(files["psf"].read(site.evidence_root))
    if (
        not isinstance(psf, dict)
        or psf.get("input_sha256") != files["input"].sha256
        or psf.get("trace_sha256") != files["trace"].sha256
        or psf.get("operation_id") != receipt.operation_id
    ):
        raise ValueError("trace does not belong to this solver input and PSF")
    TypeAdapter(Digest).validate_python(psf["psf_tree_sha256"])
    trace = GenericTraceFrame.model_validate_json(files["trace"].read(site.evidence_root))
    if trace.analysis != kind:
        raise ValueError("analysis type differs from requested stage")
    sweep = next(a for a in case.definition.analyses if a.kind == kind)
    if sweep.stop_hz is not None:
        bounds = float(sweep.start_hz or 0), float(sweep.stop_hz)
    elif sweep.stop_s is not None:
        bounds = 0.0, float(sweep.stop_s)
    else:
        bounds = 0.0, 0.0
    if not all(
        isclose(observed, expected, rel_tol=1e-9)
        for observed, expected in zip((trace.axis[0], trace.axis[-1]), bounds, strict=True)
    ):
        raise ValueError("native result does not cover the requested analysis interval")
    rules = tuple(r for r in case.rules if r.analysis == kind)
    metrics.extend(m.model_dump(mode="json") for m in measure_frame(trace, rules))


def _verify_deck(
    site: SchematicSite, case: GenericSchematicCase, kind: str, leaf: EvidenceFile
) -> str:
    return verify_generic_netlist(
        case.definition,
        case.ground_net,
        leaf.read(site.evidence_root),
        analysis_kind=kind,
        expected_include=site.model_include,
        expected_section=case.corner,
    ).semantic_sha256


def _visibility(
    case: GenericSchematicCase,
    site: SchematicSite,
    receipt: StageReceipt,
) -> Visibility:
    files = receipt.artifacts
    library = retained_library(case.definition, files["readback"].read(site.evidence_root))
    library = library or ""
    views = _json(files["oa"].read(site.evidence_root))
    if "ordinary" in files and _json(files["ordinary"].read(site.evidence_root)) == {
        "library": library,
        "views_sha256": digest(views),
    }:
        return Visibility(
            library=library, status="visible", required_views=sorted(views), missing_views=[]
        )
    return check_visibility(library, "", set(views), case.acquisition_sha256, None)


def execute(
    case: GenericSchematicCase,
    site: SchematicSite,
    store: AnalysisStore,
    *,
    lookup_only: bool = False,
    stop_after: str | None = None,
) -> dict[str, Any]:
    """Return at a pending/blocked stage. A claimed absent job is never dispatched again."""
    if stop_after is not None and stop_after not in case.stages:
        raise ValueError("unknown stopping stage")
    start = perf_counter()
    history: dict[str, StageReceipt] = {}
    elapsed: dict[str, float] = {}
    metrics: list[dict[str, Any]] = []
    calls = submissions = cached = 0
    predecessor = None
    status = "succeeded"
    detail = ""
    for stage in case.stages:
        tick = perf_counter()
        request = stage_request(case, stage, predecessor, site.identity_sha256)
        if stage.startswith("solve_"):
            scoped = getattr(site, "enrollments", {}).get(stage)
            if scoped is not None:
                request["diagnostic_input_sha256"] = (
                    history["netlist"].artifacts[stage.removeprefix("solve_")].sha256
                )
                request["solve_enrollment_sha256"] = scoped.sha256
        identity = request["operation_id"]
        binding = digest({k: v for k, v in request.items() if k != "case"})
        with store.connection(create=True) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS schematic_stages "
                "(id TEXT PRIMARY KEY, binding TEXT NOT NULL, receipt TEXT)"
            )
            prior = db.execute(
                "SELECT binding,receipt FROM schematic_stages WHERE id=?", (identity,)
            ).fetchone()
        if prior and prior[0] != binding:
            raise ValueError(
                "same operation ID requires the original schematic, environment and acquisition"
            )
        if prior and prior[1]:
            response = _response(request, json.loads(prior[1]))
            cached += 1
        else:
            calls += 1
            response = _response(request, site.exchange("status", request))
            if response.status == "absent" and not lookup_only:
                with store.connection(create=True) as db:
                    claim = db.execute(
                        "INSERT OR IGNORE INTO schematic_stages(id,binding) VALUES (?,?)",
                        (identity, binding),
                    ).rowcount
                if claim == 1:
                    calls += 1
                    submissions += 1
                    response = _response(request, site.exchange("run", request))
                else:
                    status, detail = "unknown", "Existing dispatch intent. Reconcile this stage ID."
                    elapsed[stage] = perf_counter() - tick
                    break
            if (
                prior
                and not lookup_only
                and stage == "netlist"
                and response.status == "running"
                and response.detail.startswith("native_netlist_verified_prefix:")
            ):
                modes = tuple(a.kind for a in case.definition.analyses)
                mode = response.detail.removeprefix("native_netlist_verified_prefix:")
                if mode not in modes[1:]:
                    raise ValueError("invalid partial native netlist receipt")
                prefix = modes[: modes.index(mode)]
                if set(response.artifacts) != {"oa", *prefix} or _json(
                    response.artifacts["oa"].read(site.evidence_root)
                ) != _json(history["save"].artifacts["oa"].read(site.evidence_root)):
                    raise ValueError("partial native netlist differs from saved revision")
                for completed in prefix:
                    _verify_deck(site, case, completed, response.artifacts[completed])
                with store.connection(create=True) as db:
                    claim = db.execute(
                        "INSERT OR IGNORE INTO schematic_stages(id,binding) VALUES (?,?)",
                        (identity + "/resume-" + mode, binding),
                    ).rowcount
                if claim:
                    calls += 1
                    submissions += 1
                    response = _response(request, site.exchange("run", request))
            if (
                not lookup_only
                and response.status == "running"
                and response.detail == "stock_result_ready_for_collection"
                and "solve_enrollment_sha256" in request
            ):
                with store.connection(create=True) as db:
                    claim = db.execute(
                        "INSERT OR IGNORE INTO schematic_stages(id,binding) VALUES (?,?)",
                        (identity + "/collector", binding),
                    ).rowcount
                if not claim:
                    status, detail = "unknown", "Reconcile the original PSF collection ID."
                    elapsed[stage] = perf_counter() - tick
                    break
                calls += 1
                submissions += 1
                response = _response(request, site.exchange("collect", request))
        status, detail = response.status, response.detail
        if status == "absent" and prior:
            status = "unknown"
        elapsed[stage] = perf_counter() - tick
        if status != "succeeded":
            break
        _verify(response, site, case, history, metrics, from_journal=bool(prior and prior[1]))
        if not prior or not prior[1]:
            raw = response.model_dump_json()
            with store.connection(create=True) as db:
                db.execute(
                    "INSERT OR IGNORE INTO schematic_stages(id,binding) VALUES (?,?)",
                    (identity, binding),
                )
                db.execute(
                    "UPDATE schematic_stages SET receipt=? "
                    "WHERE id=? AND binding=? AND receipt IS NULL",
                    (raw, identity, binding),
                )
                result = db.execute(
                    "SELECT binding,receipt FROM schematic_stages WHERE id=?", (identity,)
                ).fetchone()
                if result != (binding, raw):
                    raise ValueError("conflicting schematic stage receipt")
        history[stage] = response
        predecessor = digest(response.model_dump(mode="json"))
        elapsed[stage] = perf_counter() - tick
        if stage == stop_after:
            break
    complete = len(history) == len(case.stages)
    return dict(
        operation_id=case.operation_id,
        status=status,
        stage=stage,
        detail=detail,
        complete=complete,
        evidence_verified=list(history),
        wiring_mode="routed" if "reopen" in history else None,
        library_visibility=(
            _visibility(case, site, history["reopen"]).model_dump(mode="json")
            if "reopen" in history
            else None
        ),
        functional_pass=all(m["passed"] for m in metrics) if complete else None,
        performance_adopted=None,
        acquisition_sha256=case.acquisition_sha256,
        measurement_sha256=digest([r.model_dump(mode="json") for r in case.rules]),
        receipts={s: digest(v.model_dump(mode="json")) for s, v in history.items()},
        measurements=metrics,
        cost=dict(
            stage_seconds=elapsed,
            host_wall_seconds=perf_counter() - start,
            site_calls=calls,
            site_submissions=submissions,
            cached_stages=cached,
            actual_input_tokens=None,
            actual_cached_tokens=None,
            actual_output_tokens=None,
            actual_cost=None,
        ),
    )
