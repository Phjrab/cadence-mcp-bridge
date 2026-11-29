"""Qualify signed switched-capacitor increments at native common-axis samples."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from cadence_mcp_bridge.paper_adc_measurement import data


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def verify_charge_plan(plan: dict[str, Any]) -> None:
    """Validate the entire required sample grid before consuming an attempt."""
    controls = plan["controls"]
    period = controls["clock_period_fs"]
    offsets = plan["phase_offsets_fs"]
    times = plan["strobe_fs"]
    _require(type(period) is int and period > 0, "SC clock period must be positive")
    _require(
        2 < len(times) <= 4096
        and all(type(v) is int and v >= 0 for v in times)
        and times == sorted(set(times)),
        "invalid SC common strobe grid",
    )
    _require(
        set(offsets) == {"early_sample", "sample", "early_transfer", "transfer"}
        and all(type(v) is int and 0 <= v < period for v in offsets.values())
        and offsets["early_sample"]
        < offsets["sample"]
        < offsets["early_transfer"]
        < offsets["transfer"],
        "invalid SC aperture order",
    )
    grid = set(times)
    _require(
        controls["branches"] == ["A", "B"] and len(controls["source_inputs_v"]) == 3,
        "paired SC reset arms and both stimulus levels required",
    )
    nodes = {"vin", "vcm", "phi1", "phi2", "phi1n", "phi2n"}
    for arm in controls["branches"]:
        nodes.update(
            {
                "reset" + arm,
                "resetb" + arm,
                "out" + arm,
                "XSC" + arm + ".int_in",
                "XSC" + arm + ".SAMPLE.sc_left",
                "XSC" + arm + ".SAMPLE.sc_right",
            }
        )
    _require(
        len(plan["signal_order"]) == len(nodes) and set(plan["signal_order"]) == nodes,
        "required SC source or capacitor plate omitted",
    )
    neutral, positive, negative = controls["source_inputs_v"]
    _require(
        all(math.isfinite(v) for v in (neutral, positive, negative))
        and negative < neutral < positive,
        "signed SC source levels required",
    )
    lim = plan["limits"]
    required = (
        "cf_ff",
        "cs_ff",
        "increment_relative_tolerance",
        "plate_tracking_v",
        "settling_v",
        "virtual_ground_v",
        "reset_sensitivity_increment_difference_v",
    )
    _require(
        all(math.isfinite(lim[k]) and lim[k] > 0 for k in required)
        and all(math.isfinite(lim[k]) for k in ("rail_min_v", "rail_max_v", "reference_v"))
        and lim["rail_min_v"] < lim["reference_v"] < lim["rail_max_v"],
        "invalid SC numeric limits",
    )
    windows = plan["primary_windows"]
    _require(
        set(windows) == {"positive", "negative"}
        and all(
            0 < len(cycles) <= 256
            and all(type(k) is int and k >= 1 for k in cycles)
            and cycles == sorted(set(cycles))
            for cycles in windows.values()
        )
        and set(windows["positive"]).isdisjoint(windows["negative"]),
        "invalid signed SC windows",
    )
    for cycles in windows.values():
        for k in cycles:
            _require(
                (k - 1) * period + offsets["transfer"] in grid
                and all(k * period + v in grid for v in offsets.values()),
                "missing SC window in strobe grid",
            )


def charge_windows(plan: dict[str, Any], frame: bytes) -> dict[str, Any]:
    verify_charge_plan(plan)
    lines = frame.decode("ascii").splitlines()
    names = ["time_s", *plan["signal_order"]]
    header = ["time_s", *("/" + n.replace(".", "/") for n in names[1:])]
    targets = plan["strobe_fs"]
    _require(
        2 < len(targets) <= 4096
        and targets == sorted(set(targets))
        and len(lines) == len(targets) + 1,
        "SC strobe count or order differs",
    )
    _require(
        lines[0].split("\t") == header and len(set(names)) == len(names),
        "SC native column order differs",
    )
    samples: dict[int, dict[str, float]] = {}
    previous = -1.0
    for stamp, line in zip(targets, lines[1:], strict=True):
        values = list(map(float, line.split("\t")))
        r = dict(zip(names, values, strict=True))
        _require(
            all(map(math.isfinite, values))
            and r["time_s"] > previous
            and abs(r["time_s"] - stamp * 1e-15) <= 2e-15,
            "SC common time axis differs",
        )
        samples[stamp] = r
        previous = r["time_s"]
    controls, limits = plan["controls"], plan["limits"]
    period, offsets = controls["clock_period_fs"], plan["phase_offsets_fs"]
    _require(
        controls["branches"] == ["A", "B"] and len(controls["source_inputs_v"]) == 3,
        "SC paired reset contract differs",
    )
    neutral, positive, negative = controls["source_inputs_v"]
    _require(
        negative < neutral < positive and limits["cf_ff"] > 0 and limits["cs_ff"] > 0,
        "positive and negative charge stimuli required",
    )
    ratio = limits["cs_ff"] / limits["cf_ff"]
    arms: dict[str, list[dict[str, Any]]] = {}
    for arm in controls["branches"]:
        records = []
        prefix = "XSC" + arm
        out = "out" + arm
        left, right = prefix + ".SAMPLE.sc_left", prefix + ".SAMPLE.sc_right"
        gate = prefix + ".int_in"
        for sign, stimulus in (("positive", positive), ("negative", negative)):
            windows = plan["primary_windows"][sign]
            _require(bool(windows) and windows == sorted(set(windows)), "missing signed SC window")
            for cycle in windows:
                points = {key: samples[cycle * period + offset] for key, offset in offsets.items()}
                s, x = points["sample"], points["transfer"]
                previous_out = samples[(cycle - 1) * period + offsets["transfer"]][out]
                delta = x[out] - previous_out
                target = ratio * (s["vin"] - s["vcm"])
                plate_error = max(
                    abs(s[left] - s["vin"]),
                    abs(s[right] - s["vcm"]),
                    abs(x[left] - x["vcm"]),
                    abs(x[right] - x[gate]),
                )
                late_delta = x[out] - points["early_transfer"][out]
                checks = {
                    "clock_and_reset": s["phi1"] > 0.9
                    and s["phi2"] < 0.1
                    and x["phi1"] < 0.1
                    and x["phi2"] > 0.9
                    and all(
                        row["reset" + arm] < 0.1 and row["resetb" + arm] > 0.9 for row in (s, x)
                    ),
                    "stimulus": abs(s["vin"] - stimulus) <= 0.00001,
                    "tracking": plate_error <= limits["plate_tracking_v"],
                    "virtual_ground": max(abs(row[gate] - limits["reference_v"]) for row in (s, x))
                    <= limits["virtual_ground_v"],
                    "rails": all(
                        limits["rail_min_v"] <= row[out] <= limits["rail_max_v"]
                        for row in points.values()
                    ),
                    "increment": abs(delta - target)
                    <= limits["increment_relative_tolerance"] * abs(target),
                    "settling": abs(late_delta) <= limits["settling_v"],
                }
                records.append(
                    dict(
                        sign=sign,
                        cycle=cycle,
                        sample_s=s["time_s"],
                        transfer_s=x["time_s"],
                        increment_v=delta,
                        expected_v=target,
                        output_v=x[out],
                        max_plate_error_v=plate_error,
                        virtual_sum_at_transfer_v=x[gate],
                        late_transfer_delta_v=late_delta,
                        checks=checks,
                        passed=all(checks.values()),
                    )
                )
        arms[arm] = records
    diff = max(
        abs(a["increment_v"] - b["increment_v"]) for a, b in zip(arms["A"], arms["B"], strict=True)
    )
    sensitivity = diff <= limits["reset_sensitivity_increment_difference_v"]
    return {
        "arms": arms,
        "max_same_cycle_startup_difference_v": diff,
        "startup_sensitivity_pass": sensitivity,
        "passed": sensitivity and all(r["passed"] for rows in arms.values() for r in rows),
    }


def measure(
    plan_raw: bytes, root: Path, op: str, plan_sha: str, deck_sha: str, reader_sha: str
) -> dict[str, Any]:
    plan = json.loads(plan_raw)
    raw = data(root, "results/result.json", 65536)
    result = json.loads(raw)
    custody = json.loads(data(root, "results/custody.json", 131072))
    wave = data(root, "results/wave.tsv", 262144)
    terminal = custody["events"][-1]
    _require(
        result["operation_id"] == custody["operation_id"] == plan["operation_id"] == op
        and result["plan_sha256"] == custody["plan_sha256"] == plan_sha
        and result["input_sha256"] == custody["input_sha256"] == plan["input_sha256"] == deck_sha
        and result["source_operation_id"] == plan["parent_operation"]
        and result["source_input_sha256"]
        == custody["source_input_sha256"]
        == plan["parent_input_sha256"]
        and result["criteria_sha256"] == _hash(plan_raw)
        and result["reader_sha256"] == reader_sha,
        "SC execution source, recipe or parent differs",
    )
    psf = custody["psf_tree_sha256"]
    _require(
        terminal["phase"] == "SUCCEEDED"
        and bool(custody["reservation_closure"])
        and len(psf) == 64
        and all(ch in "0123456789abcdef" for ch in psf)
        and result["psf_tree_sha256"] == psf
        and terminal["evidence_sha256"] == custody["result_sha256"] == _hash(raw)
        and result["wave_sha256"] == custody["wave_sha256"] == _hash(wave)
        and result["wave_bytes"] == custody["raw_bytes"] == len(wave)
        and result["columns"] == wave.splitlines()[0].decode("ascii").split("\t")
        and result["samples"] == len(plan["strobe_fs"]),
        "incomplete SC capture or custody",
    )
    return dict(
        operation_id=op,
        plan_sha256=plan_sha,
        execution_input_sha256=deck_sha,
        wave_sha256=_hash(wave),
        terminal_result_sha256=_hash(raw),
        psf_sha256=psf,
        actual_wave_rows=result["samples"],
        **charge_windows(plan, wave),
    )
