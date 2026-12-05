"""Offline transient command arguments."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any


def add_parser(subparsers: argparse._SubParsersAction[Any]) -> None:
    parser = subparsers.add_parser(
        "paper-tran", help="Run an enrolled transient or read original full-rate samples."
    )
    commands = parser.add_subparsers(dest="tran_action", required=True)
    run = commands.add_parser("run")
    run.add_argument("--recipe", type=Path, required=True)
    run.add_argument("--sha256", required=True)
    run.add_argument("--journal", type=Path, required=True)
    mode = run.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--if-result-sha256", help="Return only the receipt for an unchanged result.")
    workflow = commands.add_parser(
        "workflow", help="Run or replay enrolled cases and read their metrics."
    )
    workflow.add_argument("--recipe", type=Path, required=True)
    workflow.add_argument("--sha256", required=True)
    workflow.add_argument("--journal", type=Path, required=True)
    workflow.add_argument(
        "--wait-seconds", type=int, help="Cap polling across this call (0 to 7500)."
    )
    workflow.add_argument(
        "--first-poll-seconds",
        type=int,
        default=2,
        help="First capsule delay after a new submission only (2 to 600).",
    )
    workflow.add_argument(
        "--poll-cap-seconds", type=int, default=60, help="Capsule backoff ceiling (2 to 60)."
    )
    workflow.add_argument(
        "--compact", action="store_true", help="Only return case metrics and evidence references."
    )
    workflow.add_argument(
        "--trace",
        action="store_true",
        help="Append phase timings to a new file under the journal reports.",
    )
    access = workflow.add_mutually_exclusive_group()
    access.add_argument("--execute", action="store_true", help="Allow a confirmed fresh operation.")
    access.add_argument("--observe", action="store_true", help="Look up a live enrolled case.")
    workflow.add_argument("--if-result-sha256", help="Return a compact unchanged receipt.")
    commands.add_parser("workflow-schema", help="Describe the paper transient workflow recipe.")
    registry = commands.add_parser(
        "registry", help="Compile a group of observed transient routes locally."
    )
    registry.add_argument("--group", type=Path, required=True)
    registry.add_argument("--sha256", required=True)
    registry.add_argument("--output", type=Path, required=True)
    commands.add_parser("registry-schema", help="Describe the required registration inputs.")
    for name in ("bit-reader", "bits"):
        bit = commands.add_parser(name)
        bit.add_argument("--plan", type=Path, required=True)
        bit.add_argument("--sha256", required=True)
        if name == "bit-reader":
            bit.add_argument("--output", type=Path, required=True)
        else:
            bit.add_argument("--frame", type=Path, required=True)
            bit.add_argument("--frame-sha256", required=True)
    for name in ("reader", "metrics"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--plan", type=Path, required=True)
        cmd.add_argument("--sha256", required=True)
        if name == "reader":
            cmd.add_argument("--output", type=Path, required=True)
        else:
            cmd.add_argument("--query", type=Path, required=True)
            cmd.add_argument("--query-sha256", required=True)
            cmd.add_argument("--wave", type=Path, required=True)
            cmd.add_argument("--wave-sha256", required=True)
