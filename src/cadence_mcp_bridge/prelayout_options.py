"""Argument definitions for the prelayout operator and host CLI."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any


def add_parser(subparsers: argparse._SubParsersAction[Any]) -> None:
    parser = subparsers.add_parser(
        "prelayout", help="Run or resume one bounded prelayout campaign."
    )
    parser.add_argument("--definition", type=Path, required=True)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument(
        "--host-fixture",
        action="store_true",
        help="Exercise the control loop on an explicitly synthetic response surface.",
    )
    sources.add_argument(
        "--retained", type=Path, help="Use recorded observations to plan with no execution grant."
    )
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--campaign-id", required=True)
    parser.add_argument("--spectre-ceiling", type=int, default=32)
    parser.add_argument("--deadline-seconds", type=int, default=3600)
    parser.add_argument("--native-registration", nargs=2, metavar=("FILE", "SHA256"))
    parser.add_argument(
        "--native-catalog",
        nargs=2,
        metavar=("FILE", "SHA256"),
        help="Operator-selected campaign catalog for previously enrolled native scopes.",
    )
    parser.add_argument("--owned-child", nargs=2, metavar=("FILE", "SHA256"))
    parser.add_argument(
        "action",
        choices=(
            "init",
            "run",
            "advance",
            "status",
            "report",
            "serve",
            "prepare-geometry",
            "enroll",
            "resume-geometry",
        ),
    )
