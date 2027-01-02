"""Shared installed CLI and registered MCP entry points for schematic experiments."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from time import monotonic, sleep
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import Field, model_validator

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.design_rules import READ_FIRST, READ_SCHEMATIC, register_rules
from cadence_mcp_bridge.domain_provisioning import _closed_document
from cadence_mcp_bridge.errors import BridgeError
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.variable_contracts import VariableModel

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

Alias = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")]
Action = Literal["run", "lookup"]


class SchematicCatalog(VariableModel):
    schema_version: Literal[1]
    site: ReportLeaf
    journal: Path
    cases: dict[Alias, ReportLeaf] = Field(min_length=1, max_length=128)
    solves: dict[Alias, dict[Literal["solve_dc", "solve_ac", "solve_tran"], ReportLeaf]] = Field(
        default_factory=dict, max_length=128
    )
    dc_recoveries: dict[Alias, ReportLeaf] = Field(default_factory=dict, max_length=128)

    @model_validator(mode="after")
    def local_journal(self) -> SchematicCatalog:
        if not self.journal.is_absolute():
            raise ValueError("schematic journal requires an absolute path")
        if not self.solves.keys() <= self.cases.keys():
            raise ValueError("simulation enrollment has no matching schematic case")
        if any("solve_dc" not in self.solves.get(alias, {}) for alias in self.dc_recoveries):
            raise ValueError("DC recovery has no original registered solve")
        return self


def _document(path: Path) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read((1 << 20) + 1)
    _closed_document(raw, max_bytes=1 << 20)
    return raw


def registered(
    catalog: SchematicCatalog,
    name: str,
    action: Action,
    stop_after: str | None = None,
    *,
    wait_seconds: int = 0,
) -> dict[str, Any]:
    from cadence_mcp_bridge.generic_schematic_site import load_site
    from cadence_mcp_bridge.generic_schematic_solve import RegisteredSolveSite
    from cadence_mcp_bridge.generic_schematic_workflow import (
        GenericSchematicCase,
        SchematicSite,
        execute,
    )

    if name not in catalog.cases:
        raise ValueError("unknown schematic case")
    raw = leaf_bytes(catalog.cases[name])
    _closed_document(raw, max_bytes=1 << 20)
    case = GenericSchematicCase.model_validate_json(raw)
    # The site configuration is operator-installed. Check it again at execution;
    # the receiver separately validates the complete scope before native effects.
    config = leaf_bytes(catalog.site)
    _closed_document(config, max_bytes=1 << 20)
    source_site = load_site(catalog.site.path)
    site: SchematicSite = source_site
    if name in catalog.solves:
        site = RegisteredSolveSite(
            source_site,
            {str(k): v for k, v in catalog.solves[name].items()},
            catalog.dc_recoveries.get(name),
        )
    if leaf_bytes(catalog.site) != config:
        raise ValueError("operator site changed while loading")
    if not 0 <= wait_seconds <= 7200:
        raise ValueError("wait_seconds must be between 0 and 7200")
    store = AnalysisStore(catalog.journal)
    started = monotonic()
    deadline = started + wait_seconds
    delay = 2.0
    totals = {"site_calls": 0, "site_submissions": 0, "cached_stages": 0}
    while True:
        out = execute(case, site, store, lookup_only=action == "lookup", stop_after=stop_after)
        for key in totals:
            totals[key] += out["cost"][key]
        remaining = deadline - monotonic()
        if action == "lookup" or out["status"] != "running" or remaining <= 0:
            out["cost"].update(totals, command_seconds=monotonic() - started)
            return out
        sleep(min(delay, remaining))
        delay = min(30.0, delay * 2)


def register_tools(server: MCPServer, catalog: SchematicCatalog) -> None:
    from mcp.types import ToolAnnotations

    register_rules(server)

    @server.tool(
        name="cadence_schematic_run",
        structured_output=True,
        annotations=ToolAnnotations(
            read_only_hint=False, destructive_hint=False, idempotent_hint=True
        ),
        description=READ_SCHEMATIC
        + "Run or resume the registered schematic using its original operation ID.",
    )
    async def schematic_run(case: Alias) -> dict[str, Any]:
        return await asyncio.to_thread(registered, catalog, case, "run")

    @server.tool(
        name="cadence_schematic_lookup",
        structured_output=True,
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True
        ),
        description=READ_SCHEMATIC
        + "Check registered evidence and evaluate retained traces without submitting.",
    )
    async def schematic_lookup(case: Alias) -> dict[str, Any]:
        return await asyncio.to_thread(registered, catalog, case, "lookup")


def add_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    generic = subparsers.add_parser("schematic", help="Declared GPDK schematic workflow")
    actions = generic.add_subparsers(dest="schematic_action", required=True)
    plan = actions.add_parser("plan", help="Route a fresh case before registration")
    plan.add_argument("--case", type=Path, required=True)
    plan.add_argument("--symbols", type=Path)
    plan.add_argument("--output", type=Path, required=True)
    validate = actions.add_parser("validate")
    validate.add_argument("--case", type=Path, required=True)
    for name in ("prepare-solve", "bind-solve"):
        entry = actions.add_parser(name)
        entry.add_argument("--catalog", type=Path, required=True)
        entry.add_argument("--case", required=True)
        entry.add_argument("--output", type=Path, required=True)
        if name == "prepare-solve":
            entry.add_argument("--mode", choices=("dc", "ac", "tran"), required=True)
            entry.add_argument("--source", type=Path, required=True)
        else:
            entry.add_argument("--preparation", type=Path, required=True)
            entry.add_argument("--installed", type=Path, required=True)
    configure = actions.add_parser("configure", help="Create an operator catalog from case files")
    configure.add_argument("--site", type=Path, required=True)
    configure.add_argument("--journal", type=Path, required=True)
    configure.add_argument("--output", type=Path, required=True)
    configure.add_argument("--case", type=Path, action="append", required=True)
    for name in ("run", "lookup", "serve"):
        command = actions.add_parser(name)
        command.add_argument("--catalog", type=Path, required=True)
        if name != "serve":
            command.add_argument("--case", required=True)
            command.add_argument(
                "--stop-after",
                choices=("save", "reopen", "netlist", "solve_dc", "solve_ac", "solve_tran"),
            )
        if name == "run":
            command.add_argument("--wait-seconds", type=int, default=3600)


def run_cli(args: argparse.Namespace) -> int:
    from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase

    try:
        if args.schematic_action in ("prepare-solve", "bind-solve"):
            from cadence_mcp_bridge import generic_schematic_enrollment as enrollment

            catalog = SchematicCatalog.model_validate_json(_document(args.catalog))
            if args.schematic_action == "prepare-solve":
                packet = enrollment.prepare(
                    catalog,
                    args.case,
                    args.mode,
                    enrollment.RegistrationSite.model_validate_json(_document(args.source)),
                    args.output,
                )
                out: dict[str, Any] = dict(
                    stage_id=packet.stage_operation_id,
                    native_id=packet.source.native_operation_id,
                    input_sha256=packet.original.sha256,
                    execution_authorized=False,
                )
            else:
                enrollment.bind(
                    catalog,
                    args.case,
                    enrollment.PreparedSolve.model_validate_json(_document(args.preparation)),
                    enrollment.InstalledStock.model_validate_json(_document(args.installed)),
                    args.output,
                )
                out = dict(catalog=str((args.output / "catalog.json").absolute()), submissions=0)
        elif args.schematic_action == "configure":
            from cadence_mcp_bridge.generic_schematic_site import SchematicSiteConfig

            site_data = _document(args.site)
            SchematicSiteConfig.model_validate_json(site_data)
            cases = {}
            ids = set()
            for path in args.case:
                data = _document(path)
                definition = GenericSchematicCase.model_validate_json(data)
                if path.stem in cases or definition.operation_id in ids:
                    raise ValueError("duplicate case alias or operation ID")
                ids.add(definition.operation_id)
                cases[path.stem] = ReportLeaf(
                    path=path.resolve(), sha256=hashlib.sha256(data).hexdigest()
                )
            catalog = SchematicCatalog(
                schema_version=1,
                site=ReportLeaf(
                    path=args.site.resolve(), sha256=hashlib.sha256(site_data).hexdigest()
                ),
                journal=args.journal.absolute(),
                cases=cases,
            )
            with args.output.open("x", encoding="utf-8") as out_file:
                out_file.write(catalog.model_dump_json(indent=2))
            out = dict(catalog=str(args.output.absolute()), cases=sorted(cases))
        elif args.schematic_action == "plan":
            from pydantic import TypeAdapter

            from cadence_mcp_bridge.generic_schematic_display import prepare_sheet
            from cadence_mcp_bridge.schematic_defaults import plan_new_sheets
            from cadence_mcp_bridge.schematic_readability import SymbolFrame
            from cadence_mcp_bridge.schematic_readability_preview import placement_previews

            case = GenericSchematicCase.model_validate_json(_document(args.case))
            frames = TypeAdapter(tuple[SymbolFrame, ...]).validate_json(
                _document(args.symbols) if args.symbols else b"[]"
            )
            definition_new = plan_new_sheets(case.definition, frames)
            for cell in definition_new.circuits:
                prepare_sheet(cell)
            placement = placement_previews(definition_new.circuits)
            prepared_case = case.model_copy(update={"definition": definition_new})
            with args.output.open("x", encoding="utf-8") as planned_file:
                planned_file.write(prepared_case.model_dump_json())
            out = dict(
                wiring_mode="routed",
                placement={key: item.model_dump(mode="json") for key, item in placement.items()},
                acquisition_sha256=prepared_case.acquisition_sha256,
                execution_authorized=False,
            )
        elif args.schematic_action == "validate":
            case = GenericSchematicCase.model_validate_json(_document(args.case))
            out = dict(
                operation_id=case.operation_id,
                acquisition_sha256=case.acquisition_sha256,
                stages=case.stages,
            )
        else:
            catalog = SchematicCatalog.model_validate_json(_document(args.catalog))
            if args.schematic_action == "serve":
                from mcp.server.mcpserver import MCPServer

                server = MCPServer(name="cadence-schematic-workflow", instructions=READ_FIRST)
                register_tools(server, catalog)
                server.run("stdio")
                return 0
            out = registered(
                catalog,
                args.case,
                args.schematic_action,
                args.stop_after,
                wait_seconds=getattr(args, "wait_seconds", 0),
            )
        print(json.dumps(out, sort_keys=True, allow_nan=False))
        return 0 if out.get("status", "succeeded") == "succeeded" else 2
    except (ValueError, OSError, KeyError, BridgeError) as exc:
        print(json.dumps(dict(status="rejected", reason=str(exc)[:512])))
        return 2
