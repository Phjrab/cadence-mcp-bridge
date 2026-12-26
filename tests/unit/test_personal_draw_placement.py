"""Synthetic placement checks using a mirrored, off-center frame and pair."""

from copy import deepcopy

import pytest

from cadence_mcp_bridge.personal_draw_data import expand_plan
from cadence_mcp_bridge.personal_draw_placement import check_placement
from cadence_mcp_bridge.personal_registration import Data, Refused


def _pose(key: str, x: int, y: int, orientation: str) -> Data:
    return {"id": key, "at": [x, y], "orientation": orientation}


def _unit(role: str) -> Data:
    return {
        "role": role,
        "variant": "Frame" if role == "guard" else "Tile",
        "box": [-2, -2, 6, 6],
        "opening": None,
        "contains": [],
        "orientations": ["R0", "MY", "MX", "R180"],
        "access": [{"terminal": "Tap", "net": "Blue", "layer": "Foil", "box": [0, 0, 2, 2]}],
        "blockages": [],
    }


def _fixture() -> tuple[Data, Data]:
    guard = _unit("guard")
    guard.update(
        box=[0, 0, 68, 28],
        opening=[4, 6, 62, 22],
        contains=["A", "B", "L", "R"],
        blockages=[{"layer": "Foil", "box": [6, 2, 60, 6]}],
    )
    guard["access"][0]["box"] = [2, 8, 4, 12]
    spec: Data = {
        "grid": 2,
        "outline": [-40, -40, 80, 80],
        "nets": {"Blue": "ground"},
        "separation": 4,
        "layers": {"Foil": {"width": 2, "space": 2, "area": 4}},
        "vias": {},
        "pins": {},
        "instances": {
            "A": _unit("device"),
            "B": _unit("device"),
            "L": _unit("dummy"),
            "R": _unit("dummy"),
            "G": guard,
        },
        "symmetry": [{"first": "A", "second": "B", "axis": "x", "relation": "reflected"}],
        "dummy_pairs": [{"left": "L", "first": "A", "second": "B", "right": "R"}],
    }
    plan: Data = {
        "version": 1,
        "devices": [_pose("A", 0, 0, "R0"), _pose("B", 20, 0, "MY")],
        "dummies": [_pose("L", -14, 0, "R0"), _pose("R", 34, 0, "MY")],
        "guards": [_pose("G", 44, -12, "MY")],
        "symmetry": [{"first": "A", "second": "B", "axis": "x", "center": 10}],
        "routes": [],
        "vias": [],
        "pins": [],
    }
    return spec, plan


def test_aggregate_metrics_and_additional_same_variant_symmetry_are_order_independent() -> None:
    spec, plan = _fixture()
    plan["symmetry"].insert(0, {"first": "L", "second": "R", "axis": "x", "center": 10})
    plan["devices"].reverse()
    plan["dummies"].reverse()
    originals = deepcopy((spec, plan))
    assert len(expand_plan(spec, plan)["instances"]) == 5
    assert check_placement(spec, plan) == {
        "devices": 2,
        "dummies": 2,
        "guards": 1,
        "enclosed": 4,
        "dummy_pairs": 1,
        "symmetry_pairs": 2,
        "required_pairs": 1,
        "max_symmetry_error_dbu": 0,
        "width_dbu": 68,
        "height_dbu": 28,
    }
    assert (spec, plan) == originals


@pytest.mark.parametrize(
    ("axis", "first", "second"),
    [
        ("x", "R0", "MY"),
        ("x", "MY", "R0"),
        ("x", "MX", "R180"),
        ("x", "R180", "MX"),
        ("y", "R0", "MX"),
        ("y", "MX", "R0"),
        ("y", "MY", "R180"),
        ("y", "R180", "MY"),
    ],
)
def test_reflection_uses_registered_axis_and_composed_orientation(
    axis: str, first: str, second: str
) -> None:
    spec, plan = _fixture()
    spec["instances"] = {key: _unit("device") for key in ("A", "B")}
    for item in spec["instances"].values():
        item["box"] = [-4, -6, 4, 6]
    spec["dummy_pairs"] = []
    spec["symmetry"][0]["axis"] = axis
    x, y = (12, 0) if axis == "x" else (0, 12)
    plan.update(
        guards=[], dummies=[], devices=[_pose("A", -x, -y, first), _pose("B", x, y, second)]
    )
    plan["symmetry"][0].update(axis=axis, center=0)
    assert check_placement(spec, plan)["symmetry_pairs"] == 1
    plan["devices"][1]["orientation"] = first
    with pytest.raises(Refused, match="draw_symmetry_orientation"):
        check_placement(spec, plan)
    spec["symmetry"][0]["relation"] = "same"
    assert check_placement(spec, plan)["symmetry_pairs"] == 1


def test_same_orientation_uses_outline_edges_instead_of_origin_average() -> None:
    spec, plan = _fixture()
    spec["symmetry"][0]["relation"] = "same"
    plan["devices"][1].update(orientation="R0", at=[16, 0])
    assert check_placement(spec, plan)["required_pairs"] == 1
    plan["symmetry"][0]["center"] = 8
    with pytest.raises(Refused, match="draw_symmetry_axis"):
        check_placement(spec, plan)


@pytest.mark.parametrize("center", [12, 11, True, 10.0])
def test_later_symmetric_dummies_cannot_hide_a_bad_device_axis(center: object) -> None:
    spec, plan = _fixture()
    plan["symmetry"][0]["center"] = center
    plan["symmetry"].append({"first": "L", "second": "R", "axis": "x", "center": 10})
    with pytest.raises(Refused, match="draw_symmetry_axis"):
        check_placement(spec, plan)


@pytest.mark.parametrize("key", ["devices", "guards", "dummies", "symmetry"])
@pytest.mark.parametrize("action", ["omit", "empty", "repeat"])
def test_no_implicit_placement_or_constraint_waivers(key: str, action: str) -> None:
    spec, plan = _fixture()
    if action == "omit":
        del plan[key]
    elif action == "empty":
        plan[key] = []
    else:
        plan[key].append(plan[key][0])
    with pytest.raises(Refused):
        check_placement(spec, plan)


def test_relabelled_instances_or_disallowed_orientation_never_count_as_coverage() -> None:
    spec, plan = _fixture()
    plan["devices"][0], plan["dummies"][0] = plan["dummies"][0], plan["devices"][0]
    with pytest.raises(Refused, match="draw_role_coverage"):
        check_placement(spec, plan)
    spec, plan = _fixture()
    spec["instances"]["B"]["orientations"] = ["R0"]
    with pytest.raises(Refused, match="draw_orientation"):
        check_placement(spec, plan)


@pytest.mark.parametrize(
    ("at", "reason"),
    [
        ([False, 0], "grid"),
        ([0.0, 0], "grid"),
        ([1, 0], "grid"),
        ([-40, 0], "outline"),
        ([12, 0], "instance_overlap"),
    ],
)
def test_off_grid_or_transformed_overlap_or_overhang(at: list[object], reason: str) -> None:
    spec, plan = _fixture()
    plan["devices"][0]["at"] = at
    with pytest.raises(Refused, match=f"draw_{reason}"):
        check_placement(spec, plan)


@pytest.mark.parametrize(
    "members",
    [[], ["A", "B", "L"], ["A", "B", "L", "R", "G"], ["A", "B", "L", "R", "L"], ["Missing"]],
)
def test_guard_authorizes_exactly_its_enclosed_members(members: list[str]) -> None:
    spec, plan = _fixture()
    spec["instances"]["G"]["contains"] = members
    with pytest.raises(Refused, match="draw_guard_membership|draw_instance_overlap"):
        check_placement(spec, plan)


@pytest.mark.parametrize("opening", [None, [0, 6, 62, 22], [4, 6, 60, 22], [4, 6, 54, 22]])
def test_missing_unframed_touching_or_clipped_guard_is_rejected(opening: list[int] | None) -> None:
    spec, plan = _fixture()
    spec["instances"]["G"]["opening"] = opening
    with pytest.raises(Refused, match="draw_guard"):
        check_placement(spec, plan)


@pytest.mark.parametrize("kind", ["access", "blockages"])
def test_guard_material_may_abut_but_never_enter_the_opening(kind: str) -> None:
    spec, plan = _fixture()
    spec["instances"]["G"][kind][0]["box"] = [2, 8, 6, 12]
    assert len(expand_plan(spec, plan)["instances"]) == 5
    with pytest.raises(Refused, match="draw_guard_opening"):
        check_placement(spec, plan)


@pytest.mark.parametrize(
    "case", ["omitted", "empty", "reuse", "role", "swap", "unbalanced", "row", "variant"]
)
def test_dummy_membership_and_physical_balance_are_required(case: str) -> None:
    spec, plan = _fixture()
    groups = spec["dummy_pairs"]
    if case == "omitted":
        del spec["dummy_pairs"]
    elif case == "empty":
        groups.clear()
    elif case == "reuse":
        groups.append(groups[0])
    elif case == "role":
        groups[0].update(left="A", first="L")
    elif case == "swap":
        groups[0].update(left="R", right="L")
    elif case == "unbalanced":
        plan["dummies"][0]["at"][0] += 2
    elif case == "row":
        for dummy in plan["dummies"]:
            dummy["at"][1] += 2
    else:
        spec["instances"]["R"]["variant"] = "Other"
    with pytest.raises(Refused, match="draw_dummy_pairs|draw_placement_invalid"):
        check_placement(spec, plan)


@pytest.mark.parametrize("case", ["reversed", "duplicate", "self", "axis", "variant", "tilted"])
def test_bad_or_extra_pair_never_substitutes_for_required_evidence(case: str) -> None:
    spec, plan = _fixture()
    pair = plan["symmetry"][0]
    if case == "reversed":
        pair.update(first="B", second="A")
    elif case == "duplicate":
        plan["symmetry"].append(dict(pair, first="B", second="A"))
    elif case == "self":
        pair["second"] = "A"
    elif case == "axis":
        pair["axis"] = "y"
    elif case == "variant":
        spec["symmetry"] = []
        spec["instances"]["B"]["variant"] = "Distinct"
    else:
        spec["symmetry"] = []
        plan["devices"][1].update(orientation="R180", at=[20, 4])
    with pytest.raises(Refused, match="draw_symmetry"):
        check_placement(spec, plan)
