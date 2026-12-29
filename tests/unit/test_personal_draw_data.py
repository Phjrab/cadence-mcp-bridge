"""Fictional registration and plan. Electrical and placement review are separate."""

import json
import re
from copy import deepcopy

import pytest

from cadence_mcp_bridge.personal_draw_data import (
    expand_plan,
    plan_schema,
    transform,
    validate_plan,
)
from cadence_mcp_bridge.personal_registration import Data, Refused


def _instance(role: str) -> Data:
    return {
        "role": role,
        "variant": "Tiny",
        "box": [-6, -6, 6, 6],
        "orientations": ["R0", "MY"],
        "access": [
            {"terminal": "Stub", "layer": "Lower", "net": "Blue", "box": [-6, -4, -2, 0]},
            {"terminal": "Stub", "layer": "Upper", "net": "Blue", "box": [-4, 0, 0, 4]},
        ],
        "blockages": [{"layer": "Join", "box": [0, 0, 4, 4]}],
        "opening": None,
        "contains": [],
    }


def _site() -> Data:
    frame = dict(
        _instance("guard"),
        variant="Frame",
        box=[-60, -40, 60, 40],
        access=[],
        blockages=[],
        opening=[-54, -34, 54, 34],
        contains=["A", "B", "Left", "Right"],
    )
    return {
        "grid": 2,
        "outline": [-72, -52, 72, 52],
        "nets": {"Blue": "sensitive", "Red": "clock"},
        "separation": 6,
        "layers": {
            "Lower": {"width": 4, "space": 2, "area": 8},
            "Upper": {"width": 4, "space": 2, "area": 8},
        },
        "vias": {
            "Link": {
                "lower": "Lower",
                "upper": "Upper",
                "cut_layer": "Join",
                "cut": [-2, -2, 2, 2],
                "bottom": [-4, -6, 4, 6],
                "top": [-6, -4, 6, 4],
                "space": 2,
            }
        },
        "instances": {
            "A": _instance("device"),
            "B": _instance("device"),
            "Left": _instance("dummy"),
            "Right": _instance("dummy"),
            "Ring": frame,
        },
        "pins": {
            "Out": {"net": "Blue", "layers": ["Upper"], "direction": "output"},
            "In": {"net": "Red", "layers": ["Lower"], "direction": "input"},
        },
        "symmetry": [{"first": "A", "second": "B", "axis": "x", "relation": "reflected"}],
        "dummy_pairs": [{"left": "Left", "right": "Right", "first": "A", "second": "B"}],
    }


def _plan() -> Data:
    return {
        "version": 1,
        "devices": [
            {"id": "B", "at": [12, 0], "orientation": "MY"},
            {"id": "A", "at": [-12, 0], "orientation": "R0"},
        ],
        "dummies": [
            {"id": "Left", "at": [-36, 0], "orientation": "R0"},
            {"id": "Right", "at": [36, 0], "orientation": "MY"},
        ],
        "guards": [{"id": "Ring", "at": [0, 0], "orientation": "R0"}],
        "symmetry": [{"first": "A", "second": "B", "axis": "x", "center": 0}],
        "routes": [
            {
                "net": "Blue",
                "layer": "Upper",
                "width": 8,
                "points": [[20, 20], [-10, 20], [-10, -8]],
            },
            {"net": "Red", "layer": "Lower", "width": 4, "points": [[20, -16], [32, -16]]},
        ],
        "vias": [{"net": "Blue", "via": "Link", "at": [-10, -8]}],
        "pins": [
            {"id": "In", "net": "Red", "layer": "Lower", "box": [24, -18, 28, -14]},
            {"id": "Out", "net": "Blue", "layer": "Upper", "box": [16, 16, 20, 20]},
        ],
    }


def test_detached_ordered_projection_with_square_caps_and_asymmetric_pads() -> None:
    site, plan = _site(), _plan()
    validate_plan(plan)
    output = expand_plan(site, plan)
    assert set(output) == {"instances", "rectangles", "pins"}
    assert output["instances"] == plan["devices"] + plan["dummies"] + plan["guards"]
    assert output["pins"] == plan["pins"]
    assert output["rectangles"] == [
        {"id": "W0_0", "net": "Blue", "layer": "Upper", "kind": "wire", "box": [-14, 16, 24, 24]},
        {"id": "W0_1", "net": "Blue", "layer": "Upper", "kind": "wire", "box": [-14, -12, -6, 24]},
        {"id": "W1_0", "net": "Red", "layer": "Lower", "kind": "wire", "box": [18, -18, 34, -14]},
        {
            "id": "V0_bottom",
            "net": "Blue",
            "layer": "Lower",
            "kind": "bottom",
            "box": [-14, -14, -6, -2],
        },
        {"id": "V0_top", "net": "Blue", "layer": "Upper", "kind": "top", "box": [-16, -12, -4, -4]},
        {"id": "V0_cut", "net": "Blue", "layer": "Join", "kind": "cut", "box": [-12, -10, -8, -6]},
    ]
    output["instances"][0]["at"][0] = 0
    output["pins"][0]["box"][1] = 0
    assert plan == _plan() and site == _site()


def test_empty_optional_collections_and_additional_constraints() -> None:
    site, plan = _site(), _plan()
    del site["instances"]["Ring"]
    site.update(vias={}, pins={}, nets={"Blue": "signal"}, separation=0)
    for row in site["instances"].values():
        row["blockages"] = []
    plan.update(guards=[], routes=[], pins=[], vias=[])
    plan["symmetry"].append({"first": "Left", "second": "Right", "axis": "x", "center": 0})
    assert expand_plan(site, plan)["rectangles"] == []


def test_schema_is_inline_closed_and_has_no_site_fields() -> None:
    schema = plan_schema()
    assert set(schema["required"]) == set(_plan()) == set(schema["properties"])
    assert "$ref" not in json.dumps(schema)
    assert schema["additionalProperties"] is False
    selector = schema["properties"]["devices"]["items"]["properties"]["id"]
    assert re.search(selector["not"]["pattern"], "A\n") is not None
    assert re.search(selector["not"]["pattern"], "A_2") is None
    for field, rows in _plan().items():
        if field == "version":
            assert schema["properties"][field]["const"] == 1
            continue
        item = schema["properties"][field]["items"]
        assert item["additionalProperties"] is False
        assert set(item["required"]) == set(rows[0]) == set(item["properties"])
    schema["properties"].clear()
    assert plan_schema()["properties"]


@pytest.mark.parametrize(
    ("orientation", "expected"),
    [
        ("R0", [11, 22, 13, 24]),
        ("MY", [7, 22, 9, 24]),
        ("MX", [11, 16, 13, 18]),
        ("R180", [7, 16, 9, 18]),
    ],
)
def test_orient_about_origin_before_translation(orientation: str, expected: list[int]) -> None:
    assert transform([1, 2, 3, 4], [10, 20], orientation) == expected


def test_transform_does_not_clip_or_coerce() -> None:
    with pytest.raises(Refused):
        transform([0, 0, 2, 2], [100_000_000, 0], "R0")
    with pytest.raises(Refused):
        transform([0, 0, 2, 2], [0, 0], "R90")


@pytest.mark.parametrize(
    "bad",
    [
        "X()",
        "A\n",
        "A.B",
        "A/B",
        "A\\B",
        "x+y",
        "A;B",
        "x y",
        "$x",
        "_x",
        "a" * 49,
        "",
        "é",
        3,
        None,
        [],
        {},
    ],
)
def test_client_selectors_are_only_bounded_ascii_ids(bad: object) -> None:
    for section, field in (
        ("devices", "id"),
        ("routes", "net"),
        ("routes", "layer"),
        ("pins", "id"),
        ("vias", "via"),
    ):
        plan = _plan()
        plan[section][0][field] = bad
        with pytest.raises(Refused, match=r"^draw_identifier$"):
            validate_plan(plan)


def test_closed_records_and_no_client_execution_or_policy_overrides() -> None:
    for section in ("devices", "dummies", "guards", "symmetry", "pins", "routes", "vias"):
        plan = _plan()
        row = plan[section][0]
        for key in row:
            reduced = deepcopy(plan)
            del reduced[section][0][key]
            with pytest.raises(Refused, match=r"^draw_fields$"):
                validate_plan(reduced)
        row["variant"] = "other"
        with pytest.raises(Refused, match=r"^draw_fields$"):
            validate_plan(plan)
    for key in ("command", "waivers", "output", "source", "path", "rules", "operation", "target"):
        with pytest.raises(Refused, match=r"^draw_fields$"):
            expand_plan(_site(), dict(_plan(), **{key: "outside"}))


@pytest.mark.parametrize("bad", [True, False, "2", 2.0, 2**53, None, (), {}, [2]])
def test_no_numeric_coercion_or_unsafe_errors(bad: object) -> None:
    plan = _plan()
    for values, key in (
        (plan, "version"),
        (plan["routes"][0], "width"),
        (plan["symmetry"][0], "center"),
    ):
        original = values[key]
        values[key] = bad
        with pytest.raises(Refused, match=r"^draw_integer$"):
            validate_plan(plan)
        values[key] = original
    plan["pins"][0]["box"][0] = bad
    with pytest.raises(Refused, match=r"^draw_integer$"):
        validate_plan(plan)


@pytest.mark.parametrize(
    ("section", "change"),
    [
        ("devices", {"id": "Left"}),
        ("devices", {"id": "Unknown"}),
        ("devices", {"orientation": "MX"}),
        ("devices", {"at": [72, 0]}),
        ("devices", {"at": (2, 0)}),
        ("devices", {"at": [1, 0]}),
        ("symmetry", {"second": "A"}),
        ("symmetry", {"axis": "y"}),
        ("symmetry", {"center": 100_000_001}),
        ("routes", {"width": 0}),
        ("routes", {"width": 2}),
        ("routes", {"width": 5}),
        ("routes", {"width": 6}),
        ("routes", {"net": "Unknown"}),
        ("routes", {"layer": "Join"}),
        ("routes", {"points": [[0, 0]]}),
        ("routes", {"points": [[0, 0], [0, 0]]}),
        ("routes", {"points": [[0, 0], [2, 2]]}),
        ("routes", {"points": [[0, 0], [3, 0]]}),
        ("routes", {"points": [[0, 0], [70, 0]]}),
        ("routes", {"points": [[0, 0], [100_000_000, 0]]}),
        ("vias", {"via": "Unknown"}),
        ("vias", {"net": "Unknown"}),
        ("vias", {"at": [70, 0]}),
        ("vias", {"at": [1, 0]}),
        ("vias", {"cut": [0, 0, 2, 2]}),
        ("pins", {"id": "Out"}),
        ("pins", {"id": "Unknown"}),
        ("pins", {"net": "Blue"}),
        ("pins", {"layer": "Upper"}),
        ("pins", {"box": [0, 0, 2, 0]}),
        ("pins", {"box": [0, 0, 3, 2]}),
        ("pins", {"box": [0, 0, 74, 8]}),
        ("pins", {"box": [2, 4, 0, 6]}),
    ],
)
def test_invalid_geometry_or_substituted_bindings(section: str, change: Data) -> None:
    plan = _plan()
    plan[section][0].update(change)
    with pytest.raises(Refused, match=r"^draw_[a-z_]+$"):
        expand_plan(_site(), plan)


def test_required_membership_and_role_are_exact() -> None:
    for section in ("devices", "guards", "dummies", "pins", "symmetry"):
        plan = _plan()
        plan[section].pop()
        with pytest.raises(Refused):
            expand_plan(_site(), plan)
    plan = _plan()
    plan["devices"], plan["dummies"] = plan["dummies"], plan["devices"]
    with pytest.raises(Refused, match="draw_instance"):
        expand_plan(_site(), plan)


def test_reject_inconsistent_or_open_registration() -> None:
    def alterations(site: Data) -> list[tuple[Data, str, object]]:
        cell = site["instances"]["A"]
        return [
            (site, "command", "untrusted"),
            (site, "grid", False),
            (site, "separation", 0),
            (site["layers"]["Upper"], "space", 0),
            (site["nets"], "Blue", "Unknown"),
            (site["vias"]["Link"], "lower", "Upper"),
            (site["vias"]["Link"], "space", 0),
            (site["vias"]["Link"], "cut_layer", "Lower"),
            (site["vias"]["Link"], "cut", [-6, -2, 6, 2]),
            (site["vias"]["Link"], "top", [0, 0, 0, 0]),
            (site["vias"]["Link"], "extra", 1),
            (cell, "variant", "V()"),
            (cell, "opening", [0, 0, 2, 2]),
            (cell, "contains", ["B"]),
            (cell, "orientations", ["R0", "R0"]),
            (cell, "orientations", ["R0", "R90"]),
            (cell["access"][1], "net", "Red"),
            (cell["access"][0], "layer", "Join"),
            (cell["access"][0], "terminal", "A()"),
            (cell["access"][0], "box", [0, 0, 8, 2]),
            (cell["blockages"][0], "layer", "Unknown"),
            (site["pins"]["In"], "layers", ["Join"]),
            (site["pins"]["Out"], "direction", "Unknown"),
            (site["dummy_pairs"][0], "right", "Left"),
            (site["symmetry"][0], "relation", "Free"),
        ]

    site = _site()
    for obj, key, bad in alterations(site):
        before = dict(obj)
        obj[key] = bad
        with pytest.raises(Refused) as caught:
            expand_plan(site, _plan())
        assert re.fullmatch("draw_[a-z_]+", str(caught.value))
        obj.clear()
        obj.update(before)


def test_limits_apply_to_sum_across_rows_and_roles() -> None:
    plan = _plan()
    route = dict(plan["routes"][0], points=[[0, 0], [2, 0], [4, 0]])
    plan["routes"] = [route] * 2048
    validate_plan(plan)
    plan["routes"][0] = dict(route, points=[*route["points"], [6, 0]])
    with pytest.raises(Refused, match="draw_count"):
        validate_plan(plan)
    plan = _plan()
    plan["dummies"] = [{"id": f"D{i}", "at": [0, 0], "orientation": "R0"} for i in range(510)]
    with pytest.raises(Refused, match="draw_count"):
        validate_plan(plan)
    site = _site()
    shapes = site["instances"]["A"]["blockages"]
    site["instances"]["A"]["blockages"] = shapes * 8192
    with pytest.raises(Refused, match="draw_count"):
        expand_plan(site, _plan())
