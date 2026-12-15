"""Launch the MCP server on demand from process-local commands."""

import logging
import sys
from pathlib import Path


def run_stdio_server(
    *,
    operator_mode: bool = False,
    retained_amp_comparison: tuple[Path, str] | None = None,
    retained_amp_pm0: tuple[Path, str] | None = None,
    fixed_amp_pm0: bool = False,
    retained_device_op: bool = False,
    fixed_research_analysis: tuple[Path, str] | None = None,
    registered_research_generation: tuple[Path, str] | None = None,
    registered_mos_edit: bool = False,
    layout_v2: bool = False,
) -> None:
    """Run locally over stdio; all application logging is directed to stderr."""
    from cadence_mcp_bridge.server import create_default_server

    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    create_default_server(
        operator_mode=operator_mode,
        retained_amp_comparison=retained_amp_comparison,
        retained_amp_pm0=retained_amp_pm0,
        fixed_amp_pm0=fixed_amp_pm0,
        retained_device_op=retained_device_op,
        fixed_research_analysis=fixed_research_analysis,
        registered_research_generation=registered_research_generation,
        registered_mos_edit=registered_mos_edit,
        layout_v2=layout_v2,
    ).run("stdio")
