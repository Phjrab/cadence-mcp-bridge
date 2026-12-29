"""Handwritten top-cell groups and the paired synthetic transcript fixture."""

import json

import pytest
from test_layout_assura_reports import _DB, _SUM
from test_personal_reports import _CELL, _CHILD, _EDGE, _records, _site

from cadence_mcp_bridge import layout_assura_reports as ar
from cadence_mcp_bridge import personal_reports as reports
from cadence_mcp_bridge.layout_engine import LayoutRejected

# The stdout rule message stops earlier than the detail title.
_GROUP = b"""==========
Rule No. 1 : TOY.EDGE: fictional clearance along a test segment
Real Error Count : 3; Flat Error Count : 3
==========
Cell Name : PlaceholderTop layout DemoCanvas
Cell Errors Real Errors Cell Placements Environments
3 3 1 1
----------
[redacted]
1 1 -1.40 0.10 1.30 1.10
Shape Environments Status & Error Marker
1 X1 Y1 X2 Y2
1 X -1.4 0.4 -0.3 0.6
2 X 0.4 0.1 1.3 0.5
3 X -0.2 0.6 0.2 1.1
"""
_PAIR = (
    _GROUP.split(b"3 X ")[0]
    .replace(b"Count : 3", b"Count : 2")
    .replace(b"3 3 1 1", b"2 2 1 1")
    .replace(b"1.30 1.10", b"1.30 0.60")
)
_SECOND = _PAIR.replace(b"Rule No. 1", b"Rule No. 2").replace(
    b"TOY.EDGE: fictional clearance", b"TOY.CAP: fictional check"
)
_BOXES = [[-14, 4, -3, 6], [4, 1, 13, 5], [-2, 6, 2, 11]]


def _output(first: int = 3, second: int = 0) -> bytes:
    total = first + second
    return (
        _DB.replace(b"clearance 0 0", f"clearance {first} {first}".encode())
        .replace(b"check 0 0", f"check {second} {second}".encode())
        .replace(b"errors: 0 0", f"errors: {total} {total}".encode())
    )


def test_multiple_groups_use_per_rule_counts_and_allow_a_truncated_title() -> None:
    result = reports.parse(*_records(_output(3, 2), _SUM, _GROUP + _SECOND), "drc", 1)
    assert result["complete"] and result["verdict"] == "VIOLATIONS" and result["total"] == 5
    assert result["markers"] == [
        {"rule": rule, "layer": "DemoFoil", "box": box}
        for rule, boxes in (("TOY.EDGE", _BOXES), ("TOY.CAP", _BOXES[:2]))
        for box in boxes
    ]


def test_two_shape_group_does_not_consume_the_next_child_block() -> None:
    child = _CHILD.replace(b"-2.70 0.5 4.1 8", b"7 6 9 7")
    result = reports.parse(
        *_records(_output(2, 1), _SUM, _PAIR + child, orientation="MY"), "drc", 1
    )
    assert result["total"] == 3
    assert [m["box"] for m in result["markers"]] == [*_BOXES[:2], [70, 60, 90, 70]]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"Rule No. 1", b"Rule No. 2"),
        (b"fictional clearance", b"fictional width"),
        (b"Real Error Count : 3", b"Real Error Count : 2"),
        (b"Flat Error Count : 3", b"Flat Error Count : 4"),
        (b"PlaceholderTop layout DemoCanvas", _CELL),
        (b"DemoCanvas", b"OtherCanvas"),
        (b"3 3 1 1", b"3 2 1 1"),
        (b"3 3 1 1", b"3 3 2 1"),
        (b"3 3 1 1", b"3 3 1 2"),
        (b"[redacted]", b"missing"),
        (b"1 1 -1.40", b"1 3 -1.40"),
        (b"-1.40", b"-1.50"),
        (b"1.30 1.10", b"1.30 0.60"),
        (b"1 X1 Y1", b"2 X1 Y1"),
        (b"2 X ", b"1 X "),
        (b"2 X ", b"02 X "),
        (b"3 X ", b"4 X "),
        (b"1 X -1.4", b"1 Y -1.4"),
        (b"0.4 -0.3", b"0.41 -0.3"),
        (b"0.4 -0.3", b"NaN -0.3"),
        (b"0.4 -0.3", b"0.4 -1.4"),
        (b"0.4 -0.3", b"0.4 9999999999"),
        (b"0.4 -0.3", b"0.4 -0.3 1"),
        # The group still intersects a drawing, but one individual marker no longer does.
        (b"-0.2 0.6", b"-0.2 0.8"),
    ],
)
def test_each_header_and_coordinate_must_be_consistent(old: bytes, new: bytes) -> None:
    assert old in _GROUP
    with pytest.raises(LayoutRejected, match="personal_report_invalid_or_incomplete"):
        reports.parse(*_records(_output(), _SUM, _GROUP.replace(old, new)), "drc", 1)


@pytest.mark.parametrize(
    ("transcript", "detail"),
    [
        (_output(2), _GROUP),
        (_output(4), _GROUP),
        (_output().replace(b"errors: 3 3", b"errors: 4 3"), _GROUP),
        (_output().replace(b"errors: 3 3", b"errors: 2 2"), _GROUP),
        (_output().replace(b"clearance 3 3", b"clearance 3 1"), _GROUP),
        (_output(3, 2), _SECOND + _GROUP),
        (_output(), _EDGE + _PAIR),
        (_output(), _PAIR + _EDGE),
        (_output(), _GROUP.split(b"3 X ")[0]),
        (_output(), _GROUP + b"4 X -1.4 0.4 -0.3 0.6\n"),
        # Two different spellings of the same DBU marker, with a correct envelope.
        (
            _output(),
            _GROUP.split(b"3 X ")[0].replace(b"1.30 1.10", b"1.30 0.60")
            + b"3 X -1.40 0.40 -0.30 0.60\n",
        ),
    ],
)
def test_mismatched_summary_partial_group_or_duplicate_is_rejected(
    transcript: bytes, detail: bytes
) -> None:
    with pytest.raises(LayoutRejected):
        reports.parse(*_records(transcript, _SUM, detail), "drc", 1)


def test_grouped_top_shapes_are_never_evidence_for_bulk_or_mixed_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = reports._Site.model_validate_json(json.dumps(_site()["reports"]))
    rows = [["LY06_RECT", "demo", "DemoFoil", "drawing", "-10", "4", "10", "7"]]
    output = _output().decode().splitlines()
    errors = _GROUP.decode().splitlines()
    with pytest.raises(ValueError):
        reports._markers(
            cfg,
            "DemoCanvas",
            rows,
            output,
            errors,
            multilayer=True,
            contacts=[{"layer": "DemoFoil"}],
        )
    a = (cfg.rule_layers[0], "TOY.EDGE: fictional clearance")
    b = (cfg.rule_layers[0], "TOY.EDGE: another message")
    monkeypatch.setattr(ar, "_count_rows", lambda *args, **kwargs: [a, b, a])
    with pytest.raises(ValueError):
        reports._markers(cfg, "DemoCanvas", rows, output, errors)


def test_only_a_matching_multilayer_via_can_supply_the_geometry() -> None:
    site, guest, oa = _records(_output(), _SUM, _GROUP)
    site["schematic"] = {}
    site["geometry"] = {"scale": 10, "rule_pack": "2" * 64}
    for rule in site["reports"]["rule_layers"]:
        rule["layer"] = "Via"
    with pytest.raises(LayoutRejected):
        reports.parse(site, guest, oa, "drc", 1)
    for key in ("create-clean", "reopen-clean"):
        oa[key]["lines"].insert(-1, "LY06_VIA|bridge|Step|R0|0|6|-10|0|10|12")
    result = reports.parse(site, guest, oa, "drc", 1)
    assert [m["box"] for m in result["markers"]] == _BOXES
    assert all(m["layer"] == "Via" for m in result["markers"])
