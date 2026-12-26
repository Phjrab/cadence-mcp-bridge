"""Synthetic drawing novelty checks against exact integer cell occupancy."""

from copy import deepcopy
from random import Random

import pytest
from test_personal_draw_connectivity import _pair

from cadence_mcp_bridge.personal_draw_data import expand_plan
from cadence_mcp_bridge.personal_draw_identity import geometry_key
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _rect(box: list[int], name: str = "Piece") -> Data:
    return {"id": name, "box": box, "layer": "Plane", "net": "Trace", "kind": "wire"}


def _image(boxes: list[list[int]]) -> Data:
    return {
        "instances": [],
        "pins": [],
        "rectangles": [_rect(box, f"Tile{i}") for i, box in enumerate(boxes)],
    }


def test_split_reversed_and_renumbered_expansion_is_the_same_physical_drawing() -> None:
    spec, plan = _pair()
    first = expand_plan(spec, plan)
    unchanged = deepcopy(first)
    plan["routes"][0]["points"].insert(1, [14, 6])
    for route in plan["routes"]:
        route["points"].reverse()
    plan["routes"].reverse()
    plan["pins"].reverse()
    plan["devices"].reverse()
    second = expand_plan(spec, plan)
    second["rectangles"].reverse()
    for index, row in enumerate(second["rectangles"]):
        row["id"] = f"Renamed{index}"
    assert sha(first) != sha(second)
    assert geometry_key(first) == geometry_key(second)
    assert first == unchanged


def test_hidden_edges_and_simultaneous_starts_and_ends_disappear() -> None:
    solid = _image([[-8, -4, 14, 6]])
    tiles = [
        [-8, -4, 2, 6],
        [2, -4, 14, 1],
        [2, 1, 14, 6],
        [-1, -3, 7, 5],
        [-4, -1, 10, 2],
    ]
    expected = geometry_key(solid)
    assert geometry_key(_image(tiles)) == expected
    assert geometry_key(_image(tiles * 36)) == expected
    # One cell survives neither neighboring tile nor either overlay.
    tiles[1][2] -= 1
    assert geometry_key(_image(tiles)) != expected


def test_registration_identity_pose_and_port_binding_are_preserved() -> None:
    spec, plan = _pair()
    original = expand_plan(spec, plan)
    key = geometry_key(original)
    for kind, field, value in (
        ("instances", "id", "Other"),
        ("instances", "at", [5, 4]),
        ("instances", "orientation", "MX"),
        ("pins", "id", "OtherPin"),
        ("pins", "net", "Rebound"),
        ("pins", "layer", "OtherLayer"),
        ("pins", "box", [4, 4, 8, 7]),
        ("rectangles", "box", [5, 5, 21, 8]),
        ("rectangles", "net", "Rebound"),
        ("rectangles", "layer", "OtherLayer"),
    ):
        changed = deepcopy(original)
        changed[kind][0][field] = value
        assert geometry_key(changed) != key, (kind, field)


def test_via_roles_and_cut_survive_a_covering_metal_overlay() -> None:
    spec, plan = _pair()
    image = expand_plan(spec, plan)
    key = geometry_key(image)
    rows = image["rectangles"]
    landing = next(row for row in rows if row["kind"] == "bottom")
    rows.append(dict(landing, kind="wire", id="Covered", box=[18, 5, 22, 7]))
    assert geometry_key(image) == key
    for kind in ("bottom", "top", "cut"):
        changed = deepcopy(image)
        row = next(r for r in changed["rectangles"] if r["kind"] == kind)
        row["kind"] = "wire"
        assert geometry_key(changed) != key
    cut = next(row for row in rows if row["kind"] == "cut")
    cut["box"][0] += 1
    assert geometry_key(image) != key


def test_equal_area_bounds_and_axis_projections_do_not_hide_a_moved_hole() -> None:
    frame = [[0, 0, 9, 1], [0, 8, 9, 9], [0, 1, 1, 8], [8, 1, 9, 8]]
    left = [*frame, [2, 2, 4, 7]]
    right = [*frame, [5, 2, 7, 7]]
    assert geometry_key(_image(left)) != geometry_key(_image(right))
    assert geometry_key(_image(frame)) != geometry_key(_image([[0, 0, 9, 9]]))


def test_small_unions_match_independent_raster_and_detect_every_added_cell() -> None:
    rng = Random(13)
    for _ in range(64):
        boxes = []
        occupied: set[tuple[int, int]] = set()
        for _ in range(12):
            x, y = rng.randrange(-5, 5), rng.randrange(-5, 5)
            u, v = x + rng.randrange(1, 5), y + rng.randrange(1, 5)
            boxes.append([x, y, u, v])
            occupied.update((a, b) for a in range(x, u) for b in range(y, v))
        cells = [[a, b, a + 1, b + 1] for a, b in sorted(occupied)]
        key = geometry_key(_image(boxes))
        assert geometry_key(_image(cells)) == key
        assert geometry_key(_image(cells[1:])) != key


def test_many_crossings_and_large_extents_do_not_require_grid_allocation() -> None:
    extent = 90_000_000
    bars = [
        rect
        for x in range(0, 6144, 3)
        for rect in ([x, -extent, x + 2, extent], [-extent, x, extent, x + 2])
    ]
    image = _image(bars)
    key = geometry_key(image)
    assert len(key) == 64 and geometry_key(_image(bars[::-1])) == key
    image["rectangles"][0]["box"][1] += 1
    assert geometry_key(image) != key


def test_malformed_or_oversized_inventories_fail_closed() -> None:
    for image in (
        dict(_image([]), unknown=[]),
        _image([[2, 3, 2, 4]]),
        _image([[False, 3, 7, 8]]),
        _image([[1, 2, 9, 5]] * 7169),
        dict(_image([]), rectangles=[dict(_rect([1, 2, 9, 5]), kind="opaque")]),
    ):
        with pytest.raises(Refused, match="draw_identity_inventory"):
            geometry_key(image)
