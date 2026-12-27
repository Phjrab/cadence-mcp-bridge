"""Synthetic registration and OA witnesses for a child with an off-grid outline."""

from __future__ import annotations

import pytest
from test_personal_draw_oa import _frame, _site

from cadence_mcp_bridge.personal_draw import check_registration
from cadence_mcp_bridge.personal_draw_oa import _instance, check_frames, render
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _envelope() -> tuple[Data, Data]:
    site, plan = _site()
    drawing = site["drawing"]
    drawing["grid"] = 2
    drawing["vias"]["Jump"]["cut"] = [-2, -2, 2, 2]
    for route in plan["routes"]:
        route["width"] = 4
    child = drawing["instances"]["B"]
    child["box"] = [-2, -2, 16, 8]
    child["orientations"] = ["R0", "MX", "MY", "R180"]
    site["drawing_oa"]["variants"]["Child"]["measured_box"] = [-1, -1, 15, 7]
    _bind(site)
    return site, plan


def _bind(site: Data) -> None:
    master = site["drawing_oa"]["variants"]["Child"]
    bindings = site["drawing_bindings"]
    bindings["spec_sha256"] = sha(site["drawing"])
    bindings["variants"]["Child"]["geometry_sha256"] = sha(
        dict(
            library="Catalog",
            cell="Child",
            kind="child",
            scale=10,
            box=master["measured_box"],
            terminals=[["Tap", "Chalk", "pin", 0, 0, 4, 4]],
        )
    )


@pytest.mark.parametrize(
    ("orient", "expected"),
    [
        ("R0", "19|19|35|27"),
        ("MX", "19|13|35|21"),
        ("MY", "5|19|21|27"),
        ("R180", "5|13|21|21"),
    ],
)
def test_only_native_outline_is_transformed(orient: str, expected: str) -> None:
    site, _ = _envelope()
    check_registration(site)
    rows, *_ = _instance(site, dict(id="B", at=[20, 20], orientation=orient), 10)
    assert rows[0] == f"DOA_I|B|Catalog|Child|{orient}|20|20|{expected}"


@pytest.mark.parametrize("phase", [0, 1])
def test_native_sessions_reject_substitution_of_placement_envelope(phase: int) -> None:
    site, plan = _envelope()
    _, _, rows = render(site, plan, 1)
    native = "DOA_I|B|Catalog|Child|MY|36|4|21|3|37|11"
    assert native in rows
    sessions = [_frame(rows), _frame(rows, "reopen")]
    check_frames(rows, *sessions)
    faulty = sessions[phase]["lines"]
    faulty[faulty.index(native)] = "DOA_I|B|Catalog|Child|MY|36|4|20|2|38|12"
    with pytest.raises(Refused):
        check_frames(rows, *sessions)


@pytest.mark.parametrize(
    "bad",
    [
        [-3, -1, 15, 7],
        [-1, -1, 14, 7],
        [0, -1, 15, 7],
        [-1, -1, 15, 9],
        [False, -1, 15, 7],
        [-1.0, -1, 15, 7],
        [-1, -1, 15],
        [15, -1, -1, 7],
        None,
    ],
)
def test_only_exact_outward_rounding_is_accepted(bad: object) -> None:
    site, _ = _envelope()
    site["drawing_oa"]["variants"]["Child"]["measured_box"] = bad
    _bind(site)
    with pytest.raises(Refused):
        check_registration(site)


@pytest.mark.parametrize("field", ["access", "terminal_metal"])
def test_conductors_cannot_extend_into_reserved_space(field: str) -> None:
    site, _ = _envelope()
    child = site["drawing"]["instances"]["B"]
    if field == "access":
        child["access"][0]["box"] = [-2, 0, 4, 4]
    else:
        child[field] = [dict(terminal="Tap", layer="High", box=[-2, 0, 4, 4])]
    _bind(site)
    with pytest.raises(Refused, match="draw_bounds"):
        check_registration(site)


def test_measurements_are_for_registered_children_only() -> None:
    site, plan = _envelope()
    site["drawing_oa"]["variants"]["Tile"]["measured_box"] = [0, 0, 16, 8]
    with pytest.raises(Refused):
        render(site, plan, 1)
    site, plan = _envelope()
    plan["devices"][1]["measured_box"] = [-1, -1, 15, 7]
    with pytest.raises(Refused):
        render(site, plan, 1)
    site, _ = _envelope()
    site["drawing_oa"]["variants"]["Child"]["measured_box"] = [-2, -1, 15, 7]
    with pytest.raises(Refused, match="draw_oa_master"):
        check_registration(site)
