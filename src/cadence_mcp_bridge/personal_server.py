"""Opt-in experimental stdio profile. Unrelated to default discovery and settings."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, InputRequiredResult, Tool, ToolAnnotations

from cadence_mcp_bridge import __version__
from cadence_mcp_bridge.design_rules import READ_FIRST, READ_LAYOUT, register_rules
from cadence_mcp_bridge.personal_campaign import Campaign
from cadence_mcp_bridge.personal_draw_data import plan_schema, validate_plan
from cadence_mcp_bridge.personal_registration import Data, Refused, load_site


class PersonalServer(MCPServer):
    """Reject all unexpected fields before SDK coercion."""

    async def list_tools(self) -> list[Tool]:
        tools = await super().list_tools()
        for tool in tools:
            tool.input_schema = {**tool.input_schema, "additionalProperties": False}
            if tool.name in ("cadence_personal_preview", "cadence_personal_draw"):
                tool.input_schema["properties"]["plan"] = plan_schema()
        return tools

    async def call_tool(
        self,
        name: str,
        arguments: Data,
        context: Context[Any, Any] | None = None,
    ) -> CallToolResult | InputRequiredResult:
        args = {
            "cadence_personal_inspect": set(),
            "cadence_personal_status": {"operation"},
            "cadence_personal_result": {"operation"},
            "cadence_personal_verify": {"operation", "target"},
            "cadence_personal_stop": {"operation", "target"},
            "cadence_personal_drawing_inputs": set(),
            "cadence_personal_preview": {"target", "plan"},
            "cadence_personal_draw": {"operation", "target", "plan"},
        }
        if (
            name not in args
            or type(arguments) is not dict
            or set(arguments) != args[name]
            or any(type(v) is not str or len(v) > 64 for k, v in arguments.items() if k != "plan")
        ):
            raise ToolError("invalid request")
        if "plan" in arguments:
            try:
                validate_plan(arguments["plan"])
            except (Refused, ValueError, TypeError, RecursionError):
                raise ToolError("invalid layout plan") from None
        return await super().call_tool(name, arguments, context)


def create_server(session: Campaign) -> MCPServer:
    server = PersonalServer(
        name="cadence-personal-vm",
        version=__version__,
        log_level="WARNING",
        instructions=READ_FIRST
        + "EXPERIMENTAL single-user VM. Inspect before each step. Copy only. "
        "Current capacity unverified. Use the returned target and one fresh UUIDv4. "
        "Check status and result before advancing. Never resubmit an unresolved action. "
        "Automatic correction is unsupported. For a drawing revision, review the findings "
        "and supply a complete revised plan.",
    )
    register_rules(server)
    read = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
    write = ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    )

    @server.tool(name="cadence_personal_inspect", annotations=read, structured_output=True)
    async def inspect() -> dict[str, Any]:
        """Read the scope, next phase, operation IDs, budget, stop reason and seed commitments."""
        return session.inspect()

    @server.tool(name="cadence_personal_status", annotations=read, structured_output=True)
    async def status(operation: str) -> dict[str, Any]:
        """Read one operation's status. An unresolved operation must be reconciled offline."""
        return session.lookup(operation, False)

    @server.tool(
        name="cadence_personal_result",
        description=READ_LAYOUT + "Read the receipt, layout warnings and verification findings.",
        annotations=read,
        structured_output=True,
    )
    async def result(operation: str) -> dict[str, Any]:
        """Read the completed observation or verification findings and reported locations."""
        return session.lookup(operation, True)

    @server.tool(
        name="cadence_personal_verify",
        description=READ_LAYOUT + "Run only the next registered DRC or LVS.",
        annotations=write,
        structured_output=True,
    )
    async def verify(operation: str, target: str) -> dict[str, Any]:
        """Run only the next registered DRC or LVS against the measured revision."""
        return session.submit(operation, target, "verify")

    @server.tool(name="cadence_personal_stop", annotations=write, structured_output=True)
    async def stop(operation: str, target: str) -> dict[str, Any]:
        """End the campaign at a job boundary with all receipts and copies preserved."""
        return session.submit(operation, target, "stop")

    if session.can_draw and session.grant.controls == "none":

        @server.tool(
            name="cadence_personal_drawing_inputs",
            description=READ_LAYOUT + "Read registered placement constraints and contact geometry.",
            annotations=read,
            structured_output=True,
        )
        async def drawing_inputs() -> dict[str, Any]:
            """Read local placement constraints and port geometry for the approved source."""
            return session.drawing_inputs()

        @server.tool(
            name="cadence_personal_preview",
            description=READ_LAYOUT
            + "Review candidates, omissions, rail metrics and warnings without writing.",
            annotations=read,
            structured_output=True,
        )
        async def preview(target: str, plan: dict[str, Any]) -> dict[str, Any]:
            """Check a complete placement and routing plan, without drawing or using a revision."""
            return session.preview(target, plan)

        @server.tool(
            name="cadence_personal_draw",
            description=READ_LAYOUT
            + "Draw a reviewed plan in a fresh copy. Check result warnings before verification.",
            annotations=write,
            structured_output=True,
        )
        async def draw(operation: str, target: str, plan: dict[str, Any]) -> dict[str, Any]:
            """Draw a complete caller-supplied plan in a fresh copy. Poll before verification."""
            return session.submit(operation, target, "draw", plan)

    return server


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Experimental personal VM profile (disabled by default)"
    )
    parser.add_argument("--settings", type=Path, required=True, help="local operator settings")
    args = parser.parse_args()
    try:
        path = Path(args.settings).absolute()
        grant, site, execute = load_site(path)
        session = Campaign(path.parent, grant, site, execute)
    except Exception:
        parser.error("Personal VM mode is disabled or its site registration failed validation.")
    try:
        create_server(session).run("stdio")
    finally:
        session.close()


if __name__ == "__main__":
    main()
