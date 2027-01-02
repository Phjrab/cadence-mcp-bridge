"""Fixed, installed MCP resources. No checkout, context or remote reads."""

from importlib.resources import files

from mcp.server.mcpserver import MCPServer

SCHEMATIC = "cadence://rules/schematic"
LAYOUT = "cadence://rules/layout"
POWER = "cadence://rules/power-ground"
READ_SCHEMATIC = f"Read {SCHEMATIC} first. "
READ_LAYOUT = f"Read {LAYOUT} and {POWER} first. "
READ_FIRST = f"Read {SCHEMATIC}, {LAYOUT} and {POWER} before planning design work. "


def register_rules(server: MCPServer) -> None:
    root = files("cadence_mcp_bridge").joinpath("rules")

    @server.resource(SCHEMATIC, name="Schematic and library rules", mime_type="text/markdown")
    def schematic_rules() -> str:
        return root.joinpath("schematic.md").read_text(encoding="utf-8")

    @server.resource(LAYOUT, name="Analog layout rules", mime_type="text/markdown")
    def layout_rules() -> str:
        return root.joinpath("layout.md").read_text(encoding="utf-8")

    @server.resource(POWER, name="Supply and ground rules", mime_type="text/markdown")
    def power_rules() -> str:
        return root.joinpath("power-ground.md").read_text(encoding="utf-8")
