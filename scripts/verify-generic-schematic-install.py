"""Read the same enrolled case through the installed CLI and isolated MCP server."""

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from mcp import Client
from mcp.client.stdio import StdioServerParameters

import cadence_mcp_bridge


async def verify(catalog: Path, case: str) -> dict[str, object]:
    origin = Path(cadence_mcp_bridge.__file__).resolve()
    if not origin.is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("run from the installed wheel environment")
    catalog = catalog.resolve(strict=True)
    base = ["-I", "-m", "cadence_mcp_bridge", "schematic"]
    start = perf_counter()
    cli = subprocess.run(
        [sys.executable, *base, "lookup", "--catalog", str(catalog), "--case", case],
        cwd=catalog.parent,
        capture_output=True,
        timeout=120,
        check=False,
    )
    command_seconds = perf_counter() - start
    if cli.returncode not in (0, 2):
        raise ValueError("installed CLI did not return a stage result")
    local = json.loads(cli.stdout)
    params = StdioServerParameters(
        command=sys.executable,
        args=[*base, "serve", "--catalog", str(catalog)],
        cwd=str(catalog.parent),
    )
    start = perf_counter()
    async with Client(params) as client:
        listing = await client.list_tools()
        names = sorted(tool.name for tool in listing.tools)
        if names != ["cadence_schematic_lookup", "cadence_schematic_run"]:
            raise ValueError("unexpected tools in isolated schematic server")
        reply = await client.call_tool("cadence_schematic_lookup", {"case": case})
    remote = reply.structured_content
    if reply.is_error or remote is None:
        raise ValueError("isolated MCP lookup did not return evidence")
    if local["cost"]["site_submissions"] or remote["cost"]["site_submissions"]:
        raise ValueError("lookup submitted a native operation")
    for key in (
        "operation_id",
        "status",
        "stage",
        "receipts",
        "evidence_verified",
        "acquisition_sha256",
        "measurements",
        "functional_pass",
    ):
        if local[key] != remote[key]:
            raise ValueError(f"installed CLI and MCP disagree on {key}")
    return dict(
        case=case,
        operation_id=local["operation_id"],
        status=local["status"],
        stage=local["stage"],
        verified=local["evidence_verified"],
        tools=names,
        cli_seconds=command_seconds,
        mcp_seconds=perf_counter() - start,
        submissions=0,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--case", required=True)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(verify(args.catalog, args.case)), sort_keys=True))
