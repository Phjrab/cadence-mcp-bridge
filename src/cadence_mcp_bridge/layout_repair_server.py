"""Dedicated repair MCP server. Never adds an approval or path tool to ordinary discovery."""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, InputRequiredResult, Tool, ToolAnnotations
from pydantic import BeforeValidator

from cadence_mcp_bridge import __version__
from cadence_mcp_bridge.layout_repair import (
    Apply,
    Evidence,
    Lookup,
    Plan,
    PlanInput,
    Receipt,
    Rejected,
    Session,
    Stop,
    Submit,
    Target,
    View,
)
from cadence_mcp_bridge.layout_server import _json_request
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel, canonical_digest


class Preview(VariableModel):
    plan: Plan
    plan_sha256: Digest


class RepairServer(MCPServer):
    async def list_tools(self) -> list[Tool]:
        tools = await super().list_tools()
        for tool in tools:
            tool.input_schema = {**tool.input_schema, "additionalProperties": False}
        return tools

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        if name == "cadence_repair_inspect":
            if arguments:
                raise ToolError("inspect takes no arguments")
        elif set(arguments) != {"request"} or type(arguments["request"]) is not dict:
            raise ToolError("expected a single typed request")
        return await super().call_tool(name, arguments, context)


PlanArg = Annotated[PlanInput, BeforeValidator(_json_request(PlanInput))]
ApplyArg = Annotated[Apply, BeforeValidator(_json_request(Apply))]
SubmitArg = Annotated[Submit, BeforeValidator(_json_request(Submit))]
TargetArg = Annotated[Target, BeforeValidator(_json_request(Target))]
StopArg = Annotated[Stop, BeforeValidator(_json_request(Stop))]
LookupArg = Annotated[Lookup, BeforeValidator(_json_request(Lookup))]


def create_repair_server(session: Session) -> MCPServer:
    """Construct only from an already enrolled operator session or isolated fixture."""
    initial = session.inspect()
    mode = initial.scope.evidence
    server = RepairServer(
        name="cadence-layout-repair",
        version=__version__,
        log_level="WARNING",
        instructions=f"{mode}. Inspect the approved scope. Use the exact phase and target. "
        "Review required analog measurements before applying. Poll status and read results. "
        "Stop on conflict, uncertainty or budget. Final checks must use the same revision. "
        "No manufacturing signoff. Synthetic results never qualify a native design.",
    )
    read = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
    write = ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    )

    @server.tool(name="cadence_repair_inspect", annotations=read, structured_output=True)
    async def inspect() -> View:
        """Read fixed scope, remaining budget, latest reopened geometry, job IDs and next phase."""
        return await _invoke(session.inspect)

    def preview(req: PlanInput) -> Preview:
        plan = session.plan(req)
        return Preview(plan=plan, plan_sha256=canonical_digest(plan))

    @server.tool(name="cadence_repair_plan", annotations=read, structured_output=True)
    async def plan(request: PlanArg) -> Preview:
        """Forecast a new copy. Inspect every mandatory measurement and the plan digest."""
        return await _invoke(preview, request)

    @server.tool(name="cadence_repair_apply", annotations=write, structured_output=True)
    async def apply(request: ApplyArg) -> Receipt:
        """Submit one exact plan. Reuse its UUID only for identical recovery."""
        return await _invoke(session.start, request)

    @server.tool(name="cadence_repair_verify", annotations=write, structured_output=True)
    async def verify(request: SubmitArg) -> Receipt:
        """Start only the indicated DRC/LVS phase using the enrolled profile on a sealed copy."""
        return await _invoke(session.start, request)

    @server.tool(name="cadence_repair_status", annotations=read, structured_output=True)
    async def status(request: LookupArg) -> Receipt:
        """Look up an existing operation without dispatch. Pending can mean interrupted."""
        return await _invoke(session.status, request)

    @server.tool(name="cadence_repair_result", annotations=read, structured_output=True)
    async def result(request: LookupArg) -> Evidence:
        """Read a completed reopen or check with revision, deck, options and analog metrics."""
        return await _invoke(session.result, request)

    @server.tool(name="cadence_repair_stop", annotations=write, structured_output=True)
    async def stop(request: StopArg) -> View:
        """Seal this session on incompatible constraints, missing data or unsupported repair."""
        return await _invoke(session.stop, request)

    if mode == "SYNTHETIC":

        def proposed(target: Target) -> Preview:
            from cadence_mcp_bridge.layout_repair_fixture import suggest

            v = session.inspect()
            if v.target != target or not v.history or v.target.phase != "repair":
                raise Rejected("repair_evidence_required")
            last = session.result(Lookup(operation_id=v.history[-1].operation_id))
            if not last.check:
                raise Rejected("repair_evidence_required")
            edits = suggest(v.layout, last.check, v.scope.analog)
            return preview(PlanInput(**target.model_dump(), edits=edits))

        @server.tool(name="cadence_repair_suggest", annotations=read, structured_output=True)
        async def propose(request: TargetArg) -> Preview:
            """Synthetic fixture only. Derive the next local edit from the last failed check."""
            return await _invoke(proposed, request)

    return server


async def _invoke[T](fn: Callable[..., T], *args: Any) -> T:
    try:
        return await asyncio.to_thread(fn, *args)
    except Rejected as exc:
        raise ToolError(str(exc)) from None
    except Exception:
        raise ToolError("invalid plan, custody or evidence") from None


def main() -> None:
    from cadence_mcp_bridge.layout_repair_fixture import synthetic_session

    parser = argparse.ArgumentParser(description="Isolated synthetic MCP exercise")
    parser.add_argument("--synthetic", action="store_true", required=True)
    parser.parse_args()
    session = synthetic_session(Path(tempfile.mkdtemp(prefix="synthetic-layout-")))
    try:
        create_repair_server(session).run("stdio")
    finally:
        session.close()


if __name__ == "__main__":
    main()
