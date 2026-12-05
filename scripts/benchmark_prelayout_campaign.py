"""Exercise the public campaign CLI and restart its MCP child on the same fixture journal."""

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from cadence_mcp_bridge.__main__ import main as bridge_main

CAMPAIGN = "106fc21d-4e62-48b3-a29c-287a5636141f"


def invoke(
    args: list[str], action: str, persistent_interpreter: bool,
    sizes: list[int], phase_ns: dict[str, int],
) -> dict[str, Any]:
    if persistent_interpreter:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = bridge_main([*args, action])
        if code:
            raise RuntimeError(f"fixture CLI failed with code {code}")
        raw = output.getvalue().encode()
    else:
        proc = subprocess.run(
            [sys.executable, "-m", "cadence_mcp_bridge", *args, action], check=True,
            capture_output=True, timeout=90,
        )
        raw = proc.stdout
    result = json.loads(raw)
    sizes.append(len(raw))
    for key, value in result["cost"]["phase_ns"].items():
        phase_ns[key] = phase_ns.get(key, 0) + value
    return result


def compare(root: Path, definition: Path, ceiling: int, persistent_interpreter: bool) -> dict:
    runs = {}
    final = None
    for variant in ("single_step", "grouped"):
        journal = root / f"{variant}-{persistent_interpreter}.sqlite3"
        args = [
            "prelayout", "--definition", str(definition), "--host-fixture", "--journal",
            str(journal), "--campaign-id", CAMPAIGN, "--spectre-ceiling", str(ceiling),
        ]
        start = perf_counter_ns()
        sizes: list[int] = []
        phase_ns: dict[str, int] = {}

        invoke(args, "init", persistent_interpreter, sizes, phase_ns)
        for _ in range(128):
            action = "advance" if variant == "single_step" else "run"
            result = invoke(args, action, persistent_interpreter, sizes, phase_ns)
            if result["stop_reason"]:
                break
        else:
            raise AssertionError("finite campaign failed to stop")
        report = invoke(args, "report", persistent_interpreter, sizes, phase_ns)
        measured = perf_counter_ns() - start
        identity = {k: report[k] for k in ("decisions", "results", "frontier", "stop_reason")}
        if final is not None and identity != final:
            raise AssertionError("cost comparison covers different candidates or metrics")
        final = identity
        decision_hash = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        runs[variant] = {
            "host_wall_ms": round(measured / 1e6, 3), "calls": len(sizes),
            "response_utf8_bytes_including_final_report": sum(sizes),
            "orchestration_response_bytes_before_final_report": sum(sizes[:-1]),
            "estimated_output_tokens_4_bytes_each": sum((n + 3) // 4 for n in sizes),
            "actual_output_tokens": None, "aggregate_host_phase_ns": phase_ns,
            "closed_candidates": report["closed_candidates"], "decision_sha256": decision_hash,
            "fixture_analysis_stages": report["analysis_slots_claimed"],
        }
    return runs


async def check_resumed_mcp(root: Path, definition: Path, ceiling: int) -> dict[str, Any]:
    args = [
        "prelayout", "--definition", str(definition), "--host-fixture", "--journal",
        str(root / "resumed.sqlite3"), "--campaign-id", CAMPAIGN, "--spectre-ceiling", str(ceiling),
    ]
    initial = []
    for action in ("init", "advance", "advance"):
        result = subprocess.run([sys.executable, "-m", "cadence_mcp_bridge", *args, action],
                                check=True, capture_output=True, timeout=90)
        initial.append(json.loads(result.stdout))
    partial = initial[-1]
    assert partial["next_candidate"] and not partial["stop_reason"]
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "cadence_mcp_bridge", *args, "serve"],
        env={"PYTHONPATH": os.environ.get("PYTHONPATH", "")},
    )
    async with Client(server) as client:
        tools = await client.list_tools()
        check = await client.call_tool("cadence_prelayout_status",
                                       {"known_revision": partial["revision"]})
        assert not check.is_error and check.structured_content["changed"] is False
    # A genuinely new process now advances the existing partially completed campaign.
    async with Client(server) as client:
        advanced = await client.call_tool("cadence_prelayout_advance", {})
        assert not advanced.is_error and advanced.structured_content["stop_reason"]
        done = advanced.structured_content
    async with Client(server) as client:
        replay = await client.call_tool("cadence_prelayout_advance", {})
        assert not replay.is_error
        replayed = replay.structured_content
        assert {k: v for k, v in replayed.items() if k not in ("cost", "transport")} == {
            k: v for k, v in done.items() if k not in ("cost", "transport")
        }
        assert replayed["transport"]["fixed_calls"] == {"ssh": 0, "local": 0}
    return {
        "tools": [tool.name for tool in tools.tools], "campaign_id": CAMPAIGN,
        "partial_revision": partial["revision"], "reconciled_final_revision": done["revision"],
        "closed_candidates": done["closed_candidates"], "restarted_after_geometry": True,
        "terminal_advance_unchanged": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("definition", type=Path)
    parser.add_argument("--spectre-ceiling", type=int, default=6,
                        help="fixture stage counter only; no native services are configured")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        root, definition = Path(folder), args.definition.resolve()
        result = {
            "new_remote_calls": 0, "new_ocean_starts": 0, "new_spectre_starts": 0,
            "new_reservations": 0, "solver_wall_ns": None, "mode": "host_fixture",
            "same_process": compare(root, definition, args.spectre_ceiling, True),
            "fresh_cli_processes": compare(root, definition, args.spectre_ceiling, False),
            "stdio_restart": asyncio.run(check_resumed_mcp(root, definition, args.spectre_ceiling)),
        }
        print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
