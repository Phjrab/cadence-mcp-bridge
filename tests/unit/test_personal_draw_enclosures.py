"""Synthetic process masks on registered ground contacts. No native programs run."""

from copy import deepcopy

import pytest
from test_layout_assura_reports import _CSM, _MATCH, _TRANSCRIPT
from test_personal_draw_oa import _frame, _site
from test_personal_draw_reports import _drawing
from test_personal_reports import _records

from cadence_mcp_bridge import personal_draw
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_bindings import drawing_layers, semantic_markers
from cadence_mcp_bridge.personal_draw_connectivity import check_wiring
from cadence_mcp_bridge.personal_draw_data import expand_plan, validate_spec
from cadence_mcp_bridge.personal_draw_identity import geometry_key
from cadence_mcp_bridge.personal_draw_oa import check_frames, render
from cadence_mcp_bridge.personal_registration import Data, Refused, sha
from cadence_mcp_bridge.personal_reports import parse


def _masked(*, macros: bool = False) -> tuple[Data, Data]:
    site, plan = _site(macros=macros)
    spec = site["drawing"]
    spec["nets"]["N"] = "ground"
    spec["vias"]["Jump"]["enclosures"] = [
        dict(layer="DemoFoil", box=[-3, -3, 3, 3], space=2, net="N"),
        dict(layer="Border", box=[-4, -4, 4, 4], space=3, net="N"),
    ]
    site["drawing_oa"]["layers"].update(DemoFoil="Amber", Border="Violet")
    site["drawing_bindings"]["spec_sha256"] = sha(spec)
    return site, plan


def test_fixed_masks_are_named_and_do_not_change_the_conductor_graph() -> None:
    site, plan = _masked(macros=True)
    spec = site["drawing"]
    before = deepcopy((site, plan))
    result = personal_draw.compile_plan(site, plan)
    rows = result["inventory"]["rectangles"]
    assert rows[-2:] == [
        dict(id="V0_enclosure0", kind="enclosure", layer="DemoFoil", box=[17, 3, 23, 9], net="N"),
        dict(id="V0_enclosure1", kind="enclosure", layer="Border", box=[16, 2, 24, 10], net="N"),
    ]
    assert before == (site, plan)
    for count in (1, 0):
        if count:
            spec["vias"]["Jump"]["enclosures"].pop()
        else:
            del spec["vias"]["Jump"]["enclosures"]
        expanded = expand_plan(spec, plan)
        assert expanded["rectangles"] == rows[: 5 + count]
        assert check_wiring(spec, expanded) == result["wiring"]
        assert geometry_key(expanded) != result["geometry_sha256"]
    with pytest.raises(Refused, match="draw_scope_changed"):
        personal_draw.compile_plan(site, plan)


@pytest.mark.parametrize(
    "change",
    [
        dict(layer="Low"),
        dict(layer="Opening"),
        dict(layer="DemoFoil"),
        dict(layer="unsafe name"),
        dict(net="Unknown"),
        dict(net="Other"),
        dict(space=0),
        dict(space=True),
        dict(box=[-1, -5, 5, 5]),
        dict(box=[-3, -4, 4, 4.5]),
        dict(extra=True),
    ],
)
def test_closed_registration_with_distinct_layers_and_one_ground(change: Data) -> None:
    site, _ = _masked()
    spec = site["drawing"]
    spec["nets"]["Other"] = "ground"
    spec["vias"]["Jump"]["enclosures"][1].update(change)
    with pytest.raises(Refused):
        validate_spec(spec)
    with pytest.raises(Refused):
        drawing_layers(site)


def test_masks_require_valid_stack_grid_and_unambiguous_layer_role() -> None:
    site, _ = _masked()
    spec = site["drawing"]
    via = spec["vias"]["Jump"]
    masks = via.pop("enclosures")
    for invalid in (None, [], masks[0], [masks[0], masks[1], dict(masks[0], layer="Extra")]):
        via["enclosures"] = invalid
        with pytest.raises(Refused):
            validate_spec(spec)
    via["enclosures"] = masks
    spec["nets"]["N"] = "supply"
    with pytest.raises(Refused, match="draw_mask_net"):
        validate_spec(spec)
    spec["nets"]["N"] = "ground"
    spec["vias"]["Later"] = dict(via, cut_layer="Border")
    del spec["vias"]["Later"]["enclosures"]
    with pytest.raises(Refused, match="draw_mask_layer"):
        validate_spec(spec)
    del spec["vias"]["Later"]
    spec["grid"] = 2
    via["cut"] = [-2, -2, 2, 2]
    with pytest.raises(Refused, match="draw_grid"):
        validate_spec(spec)


def test_client_can_only_select_a_registered_contact_on_its_ground() -> None:
    site, plan = _masked()
    spec = site["drawing"]
    spec["nets"]["Other"] = "ground"
    changes: list[Data] = [
        dict(net="Other"),
        dict(via="Unknown"),
        dict(enclosures=[]),
        dict(layer="Border"),
        dict(at=[3, 6]),
    ]
    for change in changes:
        edited = deepcopy(plan)
        edited["vias"][0].update(change)
        with pytest.raises(Refused):
            expand_plan(spec, edited)
    plan["routes"][0]["layer"] = "Border"
    with pytest.raises(Refused, match="draw_route_binding"):
        expand_plan(spec, plan)
    spec["pins"]["Start"]["layers"] = ["Border"]
    with pytest.raises(Refused, match="draw_selection"):
        validate_spec(spec)


def test_mixed_stacks_and_maximum_mask_spacing_even_on_the_same_net() -> None:
    site, plan = _masked()
    spec = site["drawing"]
    second = deepcopy(spec["vias"]["Jump"])
    spec["vias"]["Small"] = second
    second["enclosures"].pop()
    second["enclosures"][0]["space"] = 5
    spec["vias"]["Plain"] = dict(second)
    del spec["vias"]["Plain"]["enclosures"]
    plan["routes"][0]["points"][-1] = [38, 6]
    plan["routes"][1]["points"][-1] = [38, 6]
    plan["vias"].extend(
        [dict(via="Small", net="N", at=[31, 6]), dict(via="Plain", net="N", at=[38, 6])]
    )
    assert check_wiring(spec, expand_plan(spec, plan))["vias"] == 3
    plan["vias"][1]["at"][0] -= 1
    with pytest.raises(Refused, match="draw_mask_spacing"):
        check_wiring(spec, expand_plan(spec, plan))


def test_mirrored_mask_blockage_and_uncovered_landing_fail() -> None:
    site, plan = _masked()
    spec = site["drawing"]
    obstacles = spec["instances"]["B"]["blockages"]
    obstacles.append(dict(layer="Border", box=[8, 0, 9, 2]))
    assert check_wiring(spec, expand_plan(spec, plan))["vias"] == 1
    obstacles[0]["box"][2] = 10
    with pytest.raises(Refused, match="draw_blockage"):
        check_wiring(spec, expand_plan(spec, plan))
    obstacles.clear()
    plan["routes"][0]["points"][-1] = [16, 6]
    spec["layers"]["Low"]["space"] = 1
    with pytest.raises(Refused, match="draw_via_open"):
        check_wiring(spec, expand_plan(spec, plan))


def test_independent_graph_check_rejects_moved_missing_and_unbound_masks() -> None:
    site, plan = _masked()
    spec = site["drawing"]
    inventory = expand_plan(spec, plan)
    a, b = inventory["rectangles"][-2:]
    for tail in (
        [],
        [a],
        [b, a],
        [a, b, dict(b, id="Extra")],
        [a, dict(b, id="Replaced")],
        [a, dict(b, box=[16, 2, 24, 11])],
        [a, dict(b, layer="Unknown")],
        [a, dict(b, kind="cut")],
        [a, dict(b, net="Other")],
    ):
        with pytest.raises(Refused):
            check_wiring(spec, dict(inventory, rectangles=inventory["rectangles"][:-2] + tail))
    spec["vias"]["Ambiguous"] = deepcopy(spec["vias"]["Jump"])
    spec["vias"]["Ambiguous"]["enclosures"][1]["space"] += 1
    with pytest.raises(Refused, match="draw_via_template"):
        check_wiring(spec, inventory)


def test_physical_mapping_and_both_independent_observations_are_exact() -> None:
    site, plan = _masked(macros=True)
    create, reopen, rows = render(site, plan, 1)
    observed = [
        "DOA_R|r_V0_enclosure0|Amber|drawing|N|17|3|23|9",
        "DOA_R|r_V0_enclosure1|Violet|drawing|N|16|2|24|10",
    ]
    for row in observed:
        assert row in rows and row.encode() in create and row.encode() in reopen
    assert b'doaTag(fig "r_V0_enclosure1")' in create and b"dbCreate" not in reopen
    check_frames(rows, _frame(rows), _frame(rows[::-1], "reopen"))
    for phase in ("create", "reopen"):
        for replacement in ("", observed[0], observed[1].replace("Violet", "Ink")):
            saved, opened = _frame(rows), _frame(rows, "reopen")
            frame = saved if phase == "create" else opened
            frame["lines"].remove(observed[1])
            if replacement:
                frame["lines"].insert(1, replacement)
            with pytest.raises(Refused, match="draw_oa_observation"):
                check_frames(rows, saved, opened)
    layers = site["drawing_oa"]["layers"]
    del layers["Border"]
    with pytest.raises(Refused, match="draw_oa_registration"):
        render(site, plan, 1)
    for alias in ("Ink", "dOt", "Amber"):
        layers["Border"] = alias
        with pytest.raises(Refused, match="draw_oa_registration"):
            render(site, plan, 1)


def test_reopened_mask_markers_and_lvs_are_bound_to_registered_layers() -> None:
    site, guest, readback = _drawing(cut=True)
    model, plan = _masked()
    site["drawing"] = model["drawing"]
    measured = expand_plan(site["drawing"], plan)
    _, lvs, layout = _records(_TRANSCRIPT, _CSM, _MATCH, lvs=True)
    for observation in (readback, layout):
        for key in ("create-clean", "reopen-clean"):
            observation[key] = personal_draw._frame(site, measured)
    drc = parse(site, guest, readback, "drc", 1, drawing=True)
    assert {m["rule"] for m in semantic_markers(site, drc)} == {"spacing"}
    personal_draw.relate(site, drc, measured)
    assert [m["object_ids"] for m in drc["markers"]] == 2 * [["route.V0_enclosure0"]]
    assert parse(site, lvs, layout, "lvs", 1, drawing=True)["verdict"] == "MATCH"
    del site["drawing"]["vias"]["Jump"]["enclosures"]
    for kind, witness, frames in (("drc", guest, readback), ("lvs", lvs, layout)):
        with pytest.raises(LayoutRejected):
            parse(site, witness, frames, kind, 1, drawing=True)
