"""Explicitly selected layout profile. Ordinary discovery keeps the frozen v1 declarations."""

from __future__ import annotations

from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import BeforeValidator

from cadence_mcp_bridge import __version__
from cadence_mcp_bridge.config import BridgeConfig
from cadence_mcp_bridge.design_rules import READ_FIRST, READ_LAYOUT, register_rules
from cadence_mcp_bridge.errors import ConfigurationError
from cadence_mcp_bridge.layout_models import (
    LayoutDiffRequest,
    LayoutForkRequest,
    LayoutInspectRequest,
    LayoutSelectRequest,
)
from cadence_mcp_bridge.layout_server import (
    DiffInput,
    ForkInput,
    InspectInput,
    SelectInput,
    _checked,
    _json_request,
    _layout_result,
    register_layout_tools,
)
from cadence_mcp_bridge.layout_v2_models import (
    LayoutApplyRequestV2,
    LayoutPlanRequestV2,
    LayoutPlanV2,
    LayoutResultV2,
    LayoutSnapshotV2,
)
from cadence_mcp_bridge.layout_v2_service import LayoutServiceV2

PlanInputV2 = Annotated[LayoutPlanRequestV2, BeforeValidator(_json_request(LayoutPlanRequestV2))]
ApplyInputV2 = Annotated[LayoutApplyRequestV2, BeforeValidator(_json_request(LayoutApplyRequestV2))]


class LazyLayoutV2:
    def __init__(self, settings: BridgeConfig) -> None:
        self.settings = settings
        self._service: LayoutServiceV2 | None = None

    def get(self) -> LayoutServiceV2:
        if (
            self.settings.runtime_mode != "operator"
            or self.settings.runtime_settings_path is None
            or self.settings.runtime_context_id is None
        ):
            raise ConfigurationError(
                "Layout v2 requires an explicit development context",
                details={"reason": "layout_development_context_required"},
            )
        if self._service is None:
            from cadence_mcp_bridge.layout_native import create_layout_provider

            self._service = LayoutServiceV2(create_layout_provider(self.settings, v2=True))
        return self._service

    async def inspect(self, request: LayoutInspectRequest) -> LayoutSnapshotV2:
        return await _checked(self.get().inspect(request))

    async def fork(self, request: LayoutForkRequest) -> LayoutResultV2:
        return await _checked(self.get().fork(request))

    async def plan(self, request: LayoutPlanRequestV2) -> LayoutPlanV2:
        return await _checked(self.get().plan(request))

    async def apply(self, request: LayoutApplyRequestV2) -> LayoutResultV2:
        return await _checked(self.get().apply(request))

    async def diff(self, request: LayoutDiffRequest) -> LayoutResultV2:
        return await _checked(self.get().diff(request))

    async def select(self, request: LayoutSelectRequest) -> LayoutResultV2:
        return await _checked(self.get().select(request))


def create_layout_v2_server(settings: BridgeConfig) -> MCPServer:
    from cadence_mcp_bridge.server import _READ_ONLY, DesignContractServer

    server = DesignContractServer(
        name="cadence-mcp-bridge",
        title="Cadence MCP Bridge experimental layout",
        version=__version__,
        log_level="WARNING",
        instructions=(
            READ_FIRST + "Experimental layout profile. Use one registered version per context. "
            "Inspect the source, technology, "
            "schematic CDF and rule pack. Stop and identify missing prerequisites. "
            "Present the floorplan table and obtain user approval before forking. "
            "Plan, confirm the digest, apply once, then review the reopened diff. "
            "Require separate authorized DRC and LVS evidence in that order. "
            "Use a fresh fork to fix a violation and stop on repeated failures. "
            "Report revision ID, deck hashes, options, area and unresolved issues. "
            "Identify unverified checks. Never infer signoff. "
            "V2 is synthetic-tested only. No physical verification engine is exposed."
        ),
    )
    register_rules(server)
    register_layout_tools(server, settings)
    layout = LazyLayoutV2(settings)
    write = ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    )

    @server.tool(
        name="cadence_layout_inspect_v2",
        annotations=_READ_ONLY,
        structured_output=True,
        description=READ_LAYOUT
        + "Inspect a registered revision and its geometry inventory. Check DBU, grid, "
        "layer purposes and catalog pins. Present the block, rail, pin and matching floorplan "
        "before requesting a fork. Stop on missing rule or schematic registration.",
    )
    async def inspect(request: InspectInput) -> Annotated[CallToolResult, LayoutSnapshotV2]:
        return await _layout_result(layout.inspect(request))

    @server.tool(
        name="cadence_layout_fork_v2",
        annotations=write,
        structured_output=True,
        description=READ_LAYOUT
        + "After floorplan review, fork one protected revision into an exclusive "
        "registered destination. A pinned rule pack is required. Reuse the exact ID for lookup.",
    )
    async def fork(request: ForkInput) -> Annotated[CallToolResult, LayoutResultV2]:
        return await _layout_result(layout.fork(request))

    @server.tool(
        name="cadence_layout_plan_v2",
        annotations=_READ_ONLY,
        structured_output=True,
        description=READ_LAYOUT
        + "Preview place_instance, add_path and add_via edits on a fork. Require exact "
        "schematic CDF, registered widths and via definitions. Review the diff and plan hash. "
        "This preflight cannot establish DRC or LVS.",
    )
    async def plan(request: PlanInputV2) -> Annotated[CallToolResult, LayoutPlanV2]:
        return await _layout_result(layout.plan(request))

    @server.tool(
        name="cadence_layout_apply_v2",
        annotations=write,
        structured_output=True,
        description=READ_LAYOUT
        + "Apply the exact approved hash once on a verified fork. Require saved, "
        "reopened geometry and unchanged source. Resolve uncertainty by same-ID lookup only. "
        "Review the diff before independent DRC, then LVS and a report.",
    )
    async def apply(request: ApplyInputV2) -> Annotated[CallToolResult, LayoutResultV2]:
        return await _layout_result(layout.apply(request))

    @server.tool(
        name="cadence_layout_diff_v2",
        annotations=_READ_ONLY,
        structured_output=True,
        description=READ_LAYOUT
        + "Compare two registered revisions including path vertices, via identity "
        "and PCell parameters. Stop on unexplained differences or repeated failures.",
    )
    async def diff(request: DiffInput) -> Annotated[CallToolResult, LayoutResultV2]:
        return await _layout_result(layout.diff(request))

    @server.tool(
        name="cadence_layout_select_v2",
        annotations=_READ_ONLY,
        structured_output=True,
        description=READ_LAYOUT
        + "Check a pinned revision for selection without changing the source. "
        "Report exact revision and separate DRC and LVS evidence or mark them NOT_RUN.",
    )
    async def select(request: SelectInput) -> Annotated[CallToolResult, LayoutResultV2]:
        return await _layout_result(layout.select(request))

    return server
