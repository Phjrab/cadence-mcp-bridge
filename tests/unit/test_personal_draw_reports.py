"""Synthetic drawing layers, saved geometry and native report envelopes."""

from typing import Any

import pytest
from test_layout_assura_reports import _SUM
from test_personal_reports import _AGAIN, _EDGE, _TWICE, _records

from cadence_mcp_bridge import personal_draw
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_bindings import bindings, semantic_markers
from cadence_mcp_bridge.personal_registration import Refused
from cadence_mcp_bridge.personal_reports import parse

Data = dict[str, Any]


def _drawing(*, cut: bool = False) -> tuple[Data, Data, Data]:
    site, guest, readback = _records(_TWICE, _SUM, _EDGE + _AGAIN)
    site.update(
        geometry={"scale": 10, "rule_pack": "2" * 64, "layer": "Other"},
        drawing={
            "layers": {"Trace": {}, "Upper" if cut else "DemoFoil": {}},
            "vias": {"Join": {"cut_layer": "DemoFoil" if cut else "Aperture"}},
        },
        rule_bindings=[
            {"name": "TOY.EDGE", "kind": "spacing", "layer": "DemoFoil"},
            {"name": "TOY.CAP", "kind": "area", "layer": "DemoFoil"},
        ],
    )
    return site, guest, readback


@pytest.mark.parametrize("cut", [False, True])
def test_registered_layer_shapes_and_markers_share_identifiers(cut: bool) -> None:
    site, guest, readback = _drawing(cut=cut)
    inventory = {
        "instances": [],
        "rectangles": [{"id": "F", "layer": "DemoFoil", "box": [-10, 4, 10, 7]}],
    }
    for key in ("create-clean", "reopen-clean"):
        readback[key] = personal_draw._frame(site, inventory)
    data = parse(site, guest, readback, "drc", 1, drawing=True)
    assert data["total"] == 2
    assert {r["rule"] for r in semantic_markers(site, data)} == {"spacing"}
    personal_draw.relate(site, data, inventory)
    assert [m["object_ids"] for m in data["markers"]] == [["route.F"], ["route.F"]]
    with pytest.raises(LayoutRejected):
        parse(site, guest, readback, "drc", 1)


def test_undeclared_layer_cannot_expand_the_report_scope() -> None:
    site, guest, readback = _drawing()
    del site["drawing"]["layers"]["DemoFoil"]
    with pytest.raises(Refused):
        bindings(site)
    with pytest.raises(LayoutRejected):
        parse(site, guest, readback, "drc", 1, drawing=True)


def test_drawing_site_still_requires_matching_observations() -> None:
    site, guest, readback = _drawing()
    readback["reopen-clean"]["lines"][1] += "x"
    with pytest.raises(LayoutRejected):
        parse(site, guest, readback, "drc", 1, drawing=True)
