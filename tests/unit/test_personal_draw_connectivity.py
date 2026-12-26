"""Synthetic conductor graphs built through the public rectangle expansion."""

from copy import deepcopy

import pytest

from cadence_mcp_bridge.personal_draw_connectivity import check_wiring
from cadence_mcp_bridge.personal_draw_data import expand_plan
from cadence_mcp_bridge.personal_registration import Data, Refused


def _device(layer: str) -> Data:
    return {
        "role": "device",
        "variant": "Tile",
        "box": [0, 0, 16, 8],
        "orientations": ["MY", "R0"],
        "access": [{"net": "N", "terminal": "Tap", "layer": layer, "box": [0, 0, 4, 4]}],
        "blockages": [],
        "contains": [],
        "opening": None,
    }


def _pair() -> tuple[Data, Data]:
    spec: Data = {
        "grid": 1,
        "outline": [0, 0, 50, 48],
        "nets": {"N": "signal"},
        "separation": 0,
        "layers": {name: {"width": 2, "space": 2, "area": 8} for name in ("Low", "High")},
        "vias": {
            "Jump": {
                "lower": "Low",
                "upper": "High",
                "cut_layer": "Opening",
                "bottom": [-2, -2, 2, 2],
                "top": [-2, -2, 2, 2],
                "cut": [-1, -1, 1, 1],
                "space": 3,
            }
        },
        "instances": {"A": _device("Low"), "B": _device("High")},
        "pins": {
            "Start": {"net": "N", "layers": ["Low"], "direction": "input"},
            "Stop": {"net": "N", "layers": ["High"], "direction": "output"},
        },
        "symmetry": [],
        "dummy_pairs": [],
    }
    plan: Data = {
        "version": 1,
        "devices": [
            {"id": "A", "at": [4, 4], "orientation": "R0"},
            {"id": "B", "at": [36, 4], "orientation": "MY"},
        ],
        "dummies": [],
        "guards": [],
        "symmetry": [],
        "routes": [
            {"net": "N", "layer": "Low", "width": 2, "points": [[6, 6], [20, 6]]},
            {"net": "N", "layer": "High", "width": 2, "points": [[20, 6], [34, 6]]},
        ],
        "vias": [{"net": "N", "via": "Jump", "at": [20, 6]}],
        "pins": [
            {"id": "Start", "net": "N", "layer": "Low", "box": [4, 4, 8, 8]},
            {"id": "Stop", "net": "N", "layer": "High", "box": [32, 4, 36, 8]},
        ],
    }
    return spec, plan


def _check(spec: Data, plan: Data) -> Data:
    return check_wiring(spec, expand_plan(spec, plan))


def test_union_and_length_count_different_quantities_without_changing_inputs() -> None:
    spec, plan = _pair()
    before = deepcopy((spec, plan))
    assert _check(spec, plan) == {
        "nets": 1,
        "terminals": 2,
        "pins": 2,
        "wires": 2,
        "vias": 1,
        "wire_centerline_dbu": 28,
        "conductor_area_dbu2": 104,
    }
    assert (spec, plan) == before
    # A terminal and a wire together cover this pin, neither alone does.
    plan["pins"][0]["box"] = [4, 5, 16, 7]
    assert _check(spec, plan)["conductor_area_dbu2"] == 104
    plan["pins"][0]["box"][3] += 1
    with pytest.raises(Refused, match="draw_pin_open"):
        _check(spec, plan)


def test_only_the_same_registered_terminal_can_bridge_disjoint_access_shapes() -> None:
    spec, plan = _pair()
    plan.update(routes=[], vias=[])
    with pytest.raises(Refused, match="draw_open_net"):
        _check(spec, plan)
    # Two physical sites of A.Tap have an explicit internal connection.
    # The second one abuts the reflected B.Tap along one edge.
    spec["instances"]["B"]["box"] = [0, 0, 4, 4]
    plan["devices"][1]["at"] = [24, 4]
    alias = {"net": "N", "terminal": "Tap", "layer": "High", "box": [12, 0, 16, 4]}
    spec["instances"]["A"]["access"].append(alias)
    plan["pins"][1]["box"] = [20, 4, 24, 8]
    result = _check(spec, plan)
    assert result["wires"] == result["vias"] == 0
    assert result["terminals"] == 2 and result["conductor_area_dbu2"] == 48
    alias["terminal"] = "Separate"
    with pytest.raises(Refused, match="draw_open_net"):
        _check(spec, plan)
    alias["terminal"] = "Tap"
    plan["devices"][1]["at"] = [24, 8]
    plan["pins"][1]["box"] = [20, 8, 24, 12]
    with pytest.raises(Refused, match="draw_corner_contact"):
        _check(spec, plan)


def test_missed_pin_and_unconnected_metal_cannot_be_hidden_by_net_labels() -> None:
    spec, plan = _pair()
    expanded = expand_plan(spec, plan)
    with pytest.raises(Refused, match="draw_pin_inventory"):
        check_wiring(spec, dict(expanded, pins=expanded["pins"][1:]))
    expanded["pins"][0]["layer"] = "High"
    with pytest.raises(Refused, match="draw_pin_binding"):
        check_wiring(spec, expanded)
    plan["routes"].append({"net": "N", "layer": "High", "width": 2, "points": [[10, 24], [16, 24]]})
    with pytest.raises(Refused, match="draw_open_net"):
        _check(spec, plan)
    plan["routes"].pop()
    spec["nets"]["Missing"] = "signal"
    with pytest.raises(Refused, match="draw_missing_terminal"):
        _check(spec, plan)


def test_via_adjacency_and_each_planar_component_checked_before_cross_layer_union() -> None:
    spec, plan = _pair()
    plan["routes"].append(deepcopy(plan["routes"][0]))
    spec["layers"]["Low"]["area"] = 52
    assert _check(spec, plan)["conductor_area_dbu2"] == 104
    spec["layers"]["Low"]["area"] = 53
    with pytest.raises(Refused, match="draw_metal_area"):
        _check(spec, plan)
    spec["layers"]["Low"]["area"] = 8
    del plan["routes"][1]
    with pytest.raises(Refused, match="draw_via_open"):
        _check(spec, plan)


def test_each_cut_and_both_landings_must_match_the_same_via() -> None:
    spec, plan = _pair()
    for index, box, reason in (
        (-1, [21, 5, 23, 7], "draw_via_enclosure"),
        (-2, [18, 4, 22, 9], "draw_via_template"),
        (0, [5, 5, 21, 6], "draw_metal_width"),
        (1, [False, 5, 35, 7], "draw_wiring_box"),
    ):
        expanded = expand_plan(spec, plan)
        expanded["rectangles"][index]["box"] = box
        with pytest.raises(Refused, match=reason):
            check_wiring(spec, expanded)
    expanded = expand_plan(spec, plan)
    expanded["rectangles"][-2]["net"] = "Other"
    with pytest.raises(Refused, match="draw_via_binding"):
        check_wiring(spec, expanded)
    plan["vias"].append({"net": "N", "via": "Jump", "at": [24, 6]})
    with pytest.raises(Refused, match="draw_via_spacing"):
        _check(spec, plan)


@pytest.mark.parametrize(
    ("layer", "box"),
    [("High", [8, 0, 10, 3]), ("Opening", [15, 0, 16, 4])],
)
def test_mirrored_blockages_apply_to_conductors_and_cut_layers(layer: str, box: list[int]) -> None:
    spec, plan = _pair()
    spec["instances"]["B"]["blockages"] = [{"layer": layer, "box": box}]
    with pytest.raises(Refused, match="draw_blockage"):
        _check(spec, plan)


def _parallel(spec: Data, plan: Data, y: int) -> None:
    spec["nets"]["Tick"] = "clock"
    plan["routes"].append({"net": "Tick", "layer": "High", "width": 2, "points": [[6, y], [12, y]]})
    for label, x in (("Left", 6), ("Right", 12)):
        spec["pins"][label] = {"net": "Tick", "layers": ["High"], "direction": "inputOutput"}
        plan["pins"].append(
            {"id": label, "net": "Tick", "layer": "High", "box": [x - 1, y - 1, x + 1, y + 1]}
        )


def test_isolation_measures_metal_edges_and_access_boxes_across_layers() -> None:
    spec, plan = _pair()
    _parallel(spec, plan, 14)
    spec["nets"]["N"] = "sensitive"
    spec["separation"] = 5
    assert _check(spec, plan)["min_clock_sensitive_dbu"] == 5
    spec["separation"] = 6
    with pytest.raises(Refused, match="draw_clock_sensitive"):
        _check(spec, plan)


@pytest.mark.parametrize(("y", "reason"), [(6, "draw_short"), (10, "draw_metal_spacing")])
def test_foreign_net_short_and_small_gap(y: int, reason: str) -> None:
    spec, plan = _pair()
    _parallel(spec, plan, y)
    plan["routes"][-1]["layer"] = "Low"
    for row in plan["pins"][-2:]:
        row["layer"] = "Low"
        spec["pins"][row["id"]]["layers"] = ["Low"]
    with pytest.raises(Refused, match=reason):
        _check(spec, plan)


def test_dense_full_segment_inventory_keeps_union_exact_and_stops_at_bound() -> None:
    spec, plan = _pair()
    plan["routes"][0]["points"] = [[6, 6], [20, 6]] * 2048
    expanded = expand_plan(spec, plan)
    result = check_wiring(spec, expanded)
    assert result["wires"] == 4096 and result["conductor_area_dbu2"] == 104
    expanded["rectangles"] *= 2
    with pytest.raises(Refused, match="draw_wiring_limit"):
        check_wiring(spec, expanded)
