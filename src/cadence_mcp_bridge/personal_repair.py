"""One measured step at a time. Never send plans, history or controls to the solver."""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

from cadence_mcp_bridge import personal_planes as planes
from cadence_mcp_bridge.personal_bindings import semantic_markers
from cadence_mcp_bridge.personal_registration import (
    Data,
    digest,
    encode,
    read_local,
    require,
    sha,
)


def engine(site: Data | None = None) -> Path:
    if site is not None and "schematic" in site:
        return Path(__file__).with_name("personal_multilayer.py")
    return Path(__file__).with_name("personal_solver.py")


def control(site: Data, clean: Data, seed: str) -> Data:
    """Generate two independently located errors, without selecting on outcome."""
    if "schematic" in site:
        return planes.control(site, clean, seed)
    z = deepcopy(clean)
    geo = site["geometry"]
    roles = geo["roles"]
    rules = geo["rules"]
    gen = random.Random(int(seed, 16))
    grid, gap = int(rules["grid"]), int(rules["gap"])
    lo, hi = roles["controls"]
    spacing, cut = (gen.choice((lo, hi)) for _ in range(2))

    def draw(low: int, high: int) -> int:
        return gen.randrange((low + grid - 1) // grid, high // grid + 1) * grid

    intrusion = draw(grid, gap - grid)
    distance = draw(gap + grid, 3 * gap)

    def line(net: str) -> list[int]:
        (found,) = [w["box"] for w in z["wires"] if w["net"] == net]
        return list(found)

    rail = [w["box"] for w in z["wires"] if w["net"] in (roles["ground"], roles["power"])]
    a, b = line(lo), line(hi)
    if spacing == lo:
        a[1] = min(x[3] for x in rail) + gap - intrusion
    else:
        b[3] = max(x[1] for x in rail) - gap + intrusion
    if cut == lo:
        a[3] = z["absolute_pins"][roles["lower"]][roles["gate"]][1] - distance
    else:
        b[1] = z["absolute_pins"][roles["upper"]][roles["gate"]][3] + distance
    for wire in z["wires"]:
        if wire["net"] in (lo, hi):
            wire["box"] = a if wire["net"] == lo else b
    return z


def proposal(site: Data, item: Data, pin: str) -> tuple[Data, Data]:
    """Use a fresh isolated interpreter with only the anonymous observation on stdin."""
    geometry = site["geometry"]
    report = item["drc"]
    request: Data = {
        "layout": item["observed"],
        "schematic": planes.schematic(site)
        if "schematic" in site
        else {
            "terminals": geometry["terminals"],
            "ports": {k: k for k in geometry["ports"]},
        },
        "rules": planes.rules(site)
        if "schematic" in site
        else {key: geometry["rules"][key] for key in ("width", "grid", "area", "gap")},
        "result": {
            "drc": semantic_markers(site, report),
            "lvs": None
            if report["total"]
            else {
                key: item["lvs"][key]
                for key in (
                    "unbound_pins",
                    "net_mismatches",
                    "unmatched_instances",
                    "unmatched_pins",
                    "unmatched_nets",
                )
                if key in item["lvs"]
            },
        },
    }
    payload = encode(request)
    require(digest(read_local(engine(site))) == pin, "solver_changed")
    with tempfile.TemporaryDirectory() as wd:
        # Neither the installed site package nor the working tree is importable.
        child = subprocess.run(
            [sys.executable, "-I", "-B", "-S", str(engine(site))],
            input=payload,
            capture_output=True,
            shell=False,
            timeout=20,
            cwd=wd,
            env={k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ},
        )
    require(
        child.returncode == 0
        and not child.stderr
        and len(child.stdout) <= 4096
        and digest(read_local(engine(site))) == pin,
        "unsupported_repair",
    )
    answer = json.loads(child.stdout)
    require(answer["input"] == digest(payload), "proposal_mismatch")
    edit = answer["edit"]
    z = deepcopy(item["plan"])
    if "schematic" in site:
        planes.apply(site, z, edit)
        return z, dict(input=request, input_sha256=sha(request), solver_sha256=pin, edit=edit)
    (wire,) = [w for w in z["wires"] if w["box"] == edit["old"]]
    require(sum(a != b for a, b in zip(edit["old"], edit["new"], strict=True)) == 1, "invalid_edit")
    wire["box"] = edit["new"]
    return z, dict(input=request, input_sha256=sha(request), solver_sha256=pin, edit=edit)


def related(report: Data, plan: Data, width: int) -> None:
    """Find touching metal, terminals and port rectangles in the compared inventory."""
    for marker in report["markers"]:
        left, bottom, right, top = marker["box"]

        def touches(
            b: list[int], x: int = left, y: int = bottom, r: int = right, t: int = top
        ) -> bool:
            return b[0] <= r and b[1] <= t and b[2] >= x and b[3] >= y

        ids = [
            s["id"] for s in plan["wires"] if s["layer"] == marker["layer"] and touches(s["box"])
        ]
        ids.extend(
            f"{name}.{pin}"
            for name, terms in plan["terminals"].items()
            for pin in terms
            if touches(plan["absolute_pins"][name][pin])
        )
        half = width // 2
        for pad in plan["ports"]:
            x, y = pad["at"]
            if touches([x - half, y - half, x + half, y + half]):
                ids.append(pad["id"])
        marker["object_ids"] = sorted(ids)
