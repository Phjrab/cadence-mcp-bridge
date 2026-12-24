"""Handwritten report projections and invented OA frames only."""

from __future__ import annotations

import base64
import hashlib
import zlib
from typing import Any

import pytest
from test_layout_assura_reports import (
    _CSM,
    _DB,
    _ERR,
    _MATCH,
    _PIN_CLS,
    _PIN_CSM,
    _PIN_OUTPUT,
    _SUM,
    _TRANSCRIPT,
    _TWO_ROWS,
    _VIOLATION,
    _parse,
)

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_reports import parse

type Data = dict[str, Any]
type Records = tuple[Data, Data, Data]
_EDGE = _ERR.replace(b"Example placement metadata", b"[redacted]")
_AGAIN = _EDGE.replace(b"-2.70", b"-1.0").replace(b"-2.7", b"-1")
_TWICE = _VIOLATION.replace(b"1 1", b"2 2")
_CELL = b'DemoLeaf layout DemoParts style="Mini" style="Mini" span=1e-06 span=1e-06'
_CHILD = (
    _EDGE.replace(b"No. 1", b"No. 2")
    .replace(b"TOY.EDGE: fictional clearance", b"TOY.CAP: fictional check")
    .replace(b"PlaceholderTop layout DemoCanvas", _CELL)
    .replace(b"1 X -2.7 0.5 4.1 8", b"1 X 1 1 3 2")
)


def _site() -> Data:
    return {
        "reports": {
            "cell": "PlaceholderTop",
            "schematic_library": "DemoDiagram",
            "layout_prefix": "DemoCanvas",
            "dbu_per_um": 10,
            "drc_rows": 2,
            "rule_layers": [
                {"row": 1, "rule_id": "TOY.EDGE", "layer": "DemoFoil"},
                {"row": 2, "rule_id": "TOY.CAP", "layer": "DemoFoil"},
            ],
            "source_sha256": "1" * 64,
            "pack_sha256": "2" * 64,
            "cdf_fields": [{"name": "style", "kind": "string"}, {"name": "span", "kind": "pm"}],
        }
    }


def _records(
    transcript: bytes = _DB,
    summary: bytes = _SUM,
    detail: bytes = b"",
    *,
    lvs: bool = False,
    orientation: str = "R0",
) -> Records:
    site = _site()
    kind = "lvs" if lvs else "drc"
    tag = "DemoCanvas01"
    transform = "70|60|90|70" if orientation == "MY" else "110|60|130|70"
    lines = [
        "LY06_BEGIN|1",
        f"LY06_INSTANCE|LeafA|DemoParts|DemoLeaf|{orientation}|100|50|50|0|150|150",
        "LY06_CDF|LeafA|style|Mini",
        "LY06_CDF|LeafA|span|1000000",
        f"LY06_TERM|LeafA|Out|{transform}",
        "LY06_RECT|a|DemoFoil|drawing|-10|4|10|7",
        "LY06_END|1",
    ]
    oa: Data = {
        "state": "complete",
        "previous_preserved": True,
        "separate_reopen": True,
        "stable": True,
        "saved_layout_sha256": "3" * 64,
        "readback_layout_sha256": "3" * 64,
        "custody_after_sha256": "4" * 64,
        "create-clean": {"complete": True, "errors": [], "lines": lines.copy()},
        "reopen-clean": {"complete": True, "errors": [], "lines": lines.copy()},
    }

    def rename(data: bytes) -> bytes:
        return data.replace(b"DemoCanvas", tag.encode()).replace(
            b"PlaceholderReference", b"PlaceholderTop"
        )

    captured = []
    files = []
    inventory = []
    signals = []
    shapes = []
    first, second = (".csm", ".cls") if lvs else (".sum", ".err")
    for ext, data in (
        (first, summary),
        (second, detail),
        ("assura.stdout", transcript),
        ("assura.stderr", b""),
    ):
        source = rename(data)
        rows = source.decode().splitlines()
        original = source.replace(b"[redacted]", b"Example placement metadata")
        info = {"size": len(original), "ext": ext, "sha256": hashlib.sha256(original).hexdigest()}
        inventory.append({"role": ext, "size": len(original), "kind": "regular"})
        if ext.startswith("."):
            files.append(info)
            projection = zlib.compress("\n".join(rows).encode())
            captured.append(
                {
                    **info,
                    "binary": False,
                    "complete_projection": True,
                    "line_count": len(rows),
                    "redacted_lines": rows.count("[redacted]"),
                    "masked_zlib_b64": base64.b64encode(projection).decode(),
                }
            )
        if ext.startswith("assura.") or ext == ".err":
            signals.append(
                {
                    "role": ext,
                    "size": len(original),
                    "text": True,
                    "line_count": len(rows),
                    "projected_count": len(rows),
                    "lines": [[i, s] for i, s in enumerate(rows, 1)],
                }
            )
        if ext.startswith("assura."):
            shapes.append({"role": ext, "tail_truncated": False, "tail_lines": len(rows)})
    common = {"kind": kind, "expected_pair_present": True, "native_verdict": None}
    guest: Data = {
        "state": "complete",
        "outcome": "process_completed",
        "assura_runs": 1,
        "layout_writes": 0,
        "stable": True,
        "previous_preserved": True,
        "source_preserved": True,
        "existing_inputs_preserved": True,
        "backup_verified": True,
        "job_pages_preserved": True,
        "coordination": {"own_descriptor_released": True, "exclusive_lock": True},
        "custody_before_sha256": "4" * 64,
        "custody_after_sha256": "4" * 64,
        "monitor": {
            "reaped": True,
            "time_stop": False,
            "disk_stop": False,
            "seconds_limit": 4,
            "elapsed_sec": 1,
            "bytes_limit": 8192,
            "max_job_bytes": 4096,
            "samples": [[0]],
        },
        "failure_classes": [],
        "signals": signals,
        "retained_inventory": inventory,
        "reports": {
            **common,
            "process_completed": True,
            "working_copy": tag,
            "failure_classes": [],
            "original_rsf_sha256": "5" * 64,
            "rsf_sha256": "6" * 64,
            "native_files": files,
        },
        "capture": {**common, "native_files": captured, "log_shapes": shapes},
        "registered_input": {
            "target": tag,
            "kind": kind,
            "cell": "PlaceholderTop",
            "source_sha256": "1" * 64,
            "pack_sha256": "2" * 64,
            "layout_sha256": "3" * 64,
            "runset_sha256": "5" * 64,
            "closure_sha256": "a" * 64,
            "binding_sha256": "b" * 64,
            "map_sha256": "c" * 64,
            "input_bundle_sha256": "d" * 64,
        },
    }
    return site, guest, oa


def test_complete_controls_are_distinct_and_pinned() -> None:
    records = _records()
    records[0]["geometry"] = {"scale": 10, "layer": "DemoFoil", "rule_pack": "2" * 64}
    result = parse(*records, "drc", 1)
    assert result["complete"] and result["verdict"] == "CLEAN" and not result["total"]
    assert result["markers"] == result["unbound_pins"] == []
    records[1]["registered_input"]["closure_sha256"] = "8" * 64
    assert parse(*records, "drc", 1)["report_sha256"] != result["report_sha256"]
    match = parse(*_records(_TRANSCRIPT, _CSM, _MATCH, lvs=True), "lvs", 1)
    assert match["verdict"] == "MATCH" and not match["total"]
    records[0]["geometry"]["layer"] = "Wrong"
    with pytest.raises(LayoutRejected):
        parse(*records, "drc", 1)


@pytest.mark.parametrize("side", ["S", "L"])
def test_pin_identity_and_side(side: str) -> None:
    detail = (
        _PIN_CLS
        if side == "S"
        else _PIN_CLS.replace(b"S DemoSense", b"L DemoSense").replace(
            b"1 - Unbound Pin", b"- 1 Unbound Pin"
        )
    )
    result = parse(*_records(_PIN_OUTPUT, _PIN_CSM, detail, lvs=True), "lvs", 1)
    assert result["verdict"] == "MISMATCH" and result["total"] == 1
    assert result["unbound_pins"] == [{"side": side, "pin": "DemoSense"}]


@pytest.mark.parametrize(
    ("orient", "world", "box"),
    [
        ("R0", b"11 6 13 7", [110, 60, 130, 70]),
        ("MY", b"7 6 9 7", [70, 60, 90, 70]),
    ],
)
def test_two_rules_match_reopened_terminal(orient: str, world: bytes, box: list[int]) -> None:
    detail = _EDGE + _CHILD.replace(b"-2.70 0.5 4.1 8", world)
    result = parse(*_records(_TWO_ROWS, _SUM, detail, orientation=orient), "drc", 1)
    assert result["verdict"] == "VIOLATIONS" and result["total"] == 2
    assert result["markers"] == [
        {"rule": "TOY.EDGE", "layer": "DemoFoil", "box": [-27, 5, 41, 80]},
        {"rule": "TOY.CAP", "layer": "DemoFoil", "box": box},
    ]


def test_same_rule_multiple_distinct_top_boxes_only_in_personal_reader() -> None:
    result = parse(*_records(_TWICE, _SUM, _EDGE + _AGAIN), "drc", 1)
    assert result["total"] == 2 and result["markers"][1]["box"] == [-10, 5, 41, 80]
    with pytest.raises(LayoutRejected):
        _parse("drc", _TWICE, _SUM, _EDGE + _AGAIN)
    for detail in (_EDGE, _EDGE + _EDGE, _EDGE + _AGAIN + _AGAIN):
        with pytest.raises(LayoutRejected):
            parse(*_records(_TWICE, _SUM, detail), "drc", 1)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"span=1e-06", b"span=1e-05"),
        (b"style=", b"mode="),
        (b"DemoLeaf", b"Wrong"),
        (b"DemoParts", b"Wrong"),
        (b"1 X 1 1 3 2", b"1 X 1 1 2 2"),
        (b"1 X 1 1 3 2", b"1 X 1 1 3 2.01"),
        (b"7 6 9 7", b"11 6 13 7"),
        (b"7 6 9 7", b"7 6 9 8"),
    ],
)
def test_no_inferred_transform_or_cdf(old: bytes, new: bytes) -> None:
    child = _CHILD.replace(b"-2.70 0.5 4.1 8", b"7 6 9 7")
    with pytest.raises(LayoutRejected):
        parse(
            *_records(_TWO_ROWS, _SUM, _EDGE + child.replace(old, new), orientation="MY"), "drc", 1
        )


@pytest.mark.parametrize(
    ("keys", "value"),
    [
        (("registered_input", "target"), "Different"),
        (("registered_input", "runset_sha256"), "7" * 64),
        (("registered_input", "layout_sha256"), "9" * 64),
        (("registered_input", "source_sha256"), "5" * 64),
        (("registered_input", "pack_sha256"), "8" * 64),
        (("registered_input", "binding_sha256"), "0" * 64),
        (("monitor", "time_stop"), True),
        (("monitor", "disk_stop"), True),
        (("custody_after_sha256",), "a" * 64),
        (("reports", "native_files", 0, "size"), 1),
        (("reports", "native_files", 1, "sha256"), "1" * 64),
        (("reports", "native_files", 0, "ext"), ".err"),
        (("signals", 1, "lines", 0, 0), 2),
        (("signals", 1, "projected_count"), 0),
        (("capture", "native_files", 0, "binary"), True),
        (("capture", "native_files", 1, "complete_projection"), False),
        (("capture", "native_files", 0, "masked_zlib_b64"), "not-valid"),
        (
            ("capture", "native_files", 0, "masked_zlib_b64"),
            base64.b64encode(zlib.compress(b"x" * (1 << 21))).decode(),
        ),
    ],
)
def test_failure_cannot_become_zero(keys: tuple[str | int, ...], value: object) -> None:
    site, guest, oa = _records()
    current: Any = guest
    for key in keys[:-1]:
        current = current[key]
    current[keys[-1]] = value
    with pytest.raises(LayoutRejected, match="personal_report_invalid_or_incomplete"):
        parse(site, guest, oa, "drc", 1)
