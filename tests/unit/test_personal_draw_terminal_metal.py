"""Synthetic child conductors affect clearance, never parent connectivity."""

from copy import deepcopy

import pytest
from test_personal_draw_children import _siblings
from test_personal_draw_oa import _site

from cadence_mcp_bridge.personal_draw import check_registration, compile_plan
from cadence_mcp_bridge.personal_draw_oa import render
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _bind(site: Data) -> None:
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])


def _metal() -> list[Data]:
    return [
        dict(terminal="Tap", layer="High", box=[4, 4, 16, 8]),
        dict(terminal="Tap", layer="High", box=[0, 0, 4, 8]),
    ]


def _layout() -> tuple[Data, Data]:
    site, plan = _site()
    site["drawing"]["instances"]["B"]["terminal_metal"] = _metal()
    _bind(site)
    return site, plan


def _crossing(y: int, layer: str = "High") -> tuple[Data, Data]:
    site, plan = _layout()
    spec = site["drawing"]
    spec["nets"]["Other"] = "signal"
    plan["routes"].append(dict(net="Other", layer=layer, width=2, points=[[19, y], [29, y]]))
    for x, name in ((19, "One"), (29, "Two")):
        spec["pins"][name] = dict(net="Other", layers=[layer], direction="inputOutput")
        plan["pins"].append(
            dict(id=name, net="Other", layer=layer, box=[x - 1, y - 1, x + 1, y + 1])
        )
    _bind(site)
    return site, plan


def test_no_new_drawing_objects_or_contact_rows() -> None:
    site, plan = _layout()
    old, original = _site()
    before = deepcopy(site)
    check_registration(site)
    base, actual = compile_plan(old, original), compile_plan(site, plan)
    for field in ("inventory", "geometry_sha256", "placement", "wiring"):
        assert actual[field] == base[field]
    assert actual["binding_sha256"] != base["binding_sha256"]
    assert render(site, plan, 1) == render(old, original, 1)
    assert site == before


@pytest.mark.parametrize(
    "fault",
    ["missing", "bad_layer", "corner", "cut", "outside", "isolated", "empty", "net", "count"],
)
def test_require_same_terminal_layer_component_and_bound(fault: str) -> None:
    site, _ = _layout()
    rows = site["drawing"]["instances"]["B"]["terminal_metal"]
    if fault == "missing":
        rows[0]["terminal"] = "Never"
    elif fault == "bad_layer":
        rows[0]["layer"] = "Low"
    elif fault == "cut":
        rows[0]["layer"] = "Opening"
    elif fault == "outside":
        rows[0]["box"][-1] += 1
    elif fault == "corner":
        rows.pop()
    elif fault == "isolated":
        rows[0]["box"][0] += 2
    elif fault == "net":
        rows[1]["net"] = "N"
    elif fault == "empty":
        rows.clear()
    else:
        rows *= 4096
    _bind(site)
    with pytest.raises(Refused):
        check_registration(site)


def test_only_the_registered_child_can_supply_internal_metal() -> None:
    site, plan = _layout()
    a = site["drawing"]["instances"]["A"]
    a["terminal_metal"] = [dict(terminal="Tap", layer="Low", box=[0, 0, 4, 8])]
    _bind(site)
    with pytest.raises(Refused, match="draw_terminal_metal"):
        check_registration(site)
    site, plan = _layout()
    plan["devices"][1]["terminal_metal"] = _metal()
    with pytest.raises(Refused, match="draw_fields"):
        compile_plan(site, plan)


def test_same_master_cannot_change_internal_shape_at_a_second_occurrence() -> None:
    site, plan = _siblings()
    members = site["drawing"]["instances"]
    members["B"]["terminal_metal"] = _metal()
    members["C"]["terminal_metal"] = _metal()[::-1]
    _bind(site)
    check_registration(site)
    compile_plan(site, plan)
    members["C"]["terminal_metal"][1]["box"][2] -= 1
    _bind(site)
    with pytest.raises(Refused, match="draw_child_geometry"):
        check_registration(site)


@pytest.mark.parametrize(("height", "reason"), [(11, "draw_short"), (14, "draw_metal_spacing")])
def test_mirrored_hidden_metal_blocks_foreign_nets(height: int, reason: str) -> None:
    site, plan = _crossing(height)
    with pytest.raises(Refused, match=reason):
        compile_plan(site, plan)
    del site["drawing"]["instances"]["B"]["terminal_metal"]
    _bind(site)
    compile_plan(site, plan)


def test_physical_clearance_does_not_drop_ordinary_blockages() -> None:
    site, plan = _crossing(15)
    compile_plan(site, plan)
    site["drawing"]["instances"]["B"]["blockages"] = [dict(layer="High", box=[8, 6, 12, 8])]
    _bind(site)
    with pytest.raises(Refused, match="draw_blockage"):
        compile_plan(site, plan)


def test_clock_distance_includes_internal_metal_across_layers() -> None:
    site, plan = _crossing(15, layer="Low")
    spec = site["drawing"]
    spec.update(nets=dict(N="clock", Other="sensitive"), separation=2)
    _bind(site)
    assert compile_plan(site, plan)["wiring"]["min_clock_sensitive_dbu"] == 2
    spec["separation"] += 1
    _bind(site)
    with pytest.raises(Refused, match="draw_clock_sensitive"):
        compile_plan(site, plan)


def test_internal_metal_cannot_close_a_parent_wire_or_hold_a_parent_label() -> None:
    site, plan = _layout()
    plan["routes"][1]["points"][-1] = [26, 6]
    with pytest.raises(Refused, match="draw_open_net"):
        compile_plan(site, plan)
    site, plan = _layout()
    plan["pins"][1]["box"] = [24, 8, 28, 12]
    with pytest.raises(Refused, match="draw_pin_open"):
        compile_plan(site, plan)
    site, plan = _layout()
    plan["routes"].pop()
    with pytest.raises(Refused, match="draw_via_open"):
        compile_plan(site, plan)


def test_separate_islands_need_space_even_when_linked_on_a_different_layer() -> None:
    site, plan = _layout()
    plan["routes"] += [
        dict(net="N", layer="Low", width=2, points=[[16, 6], [16, 14]]),
        dict(net="N", layer="High", width=2, points=[[16, 14], [29, 14]]),
    ]
    plan["vias"].append(dict(net="N", via="Jump", at=[16, 14]))
    with pytest.raises(Refused, match="draw_metal_spacing"):
        compile_plan(site, plan)
    for route in plan["routes"][-2:]:
        for point in route["points"]:
            if point[1] == 14:
                point[1] = 15
    plan["vias"][-1]["at"][1] = 15
    assert compile_plan(site, plan)["wiring"]["vias"] == 2


def test_internal_metal_does_not_meet_minimum_area_for_parent() -> None:
    site, plan = _layout()
    site["drawing"]["layers"]["High"]["area"] = 53
    _bind(site)
    with pytest.raises(Refused, match="draw_metal_area"):
        compile_plan(site, plan)


def test_duplicate_internal_observations_remain_within_combined_bound() -> None:
    site, plan = _layout()
    baseline = compile_plan(site, plan)
    site["drawing"]["instances"]["B"]["terminal_metal"] *= 4095
    _bind(site)
    assert compile_plan(site, plan)["wiring"] == baseline["wiring"]
