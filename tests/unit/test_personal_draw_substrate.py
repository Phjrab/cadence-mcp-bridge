"""Synthetic host checks for a dedicated physical return. No native calls."""

from copy import deepcopy

import pytest

from cadence_mcp_bridge import personal_draw
from cadence_mcp_bridge.personal_draw_connectivity import check_wiring
from cadence_mcp_bridge.personal_draw_data import expand_plan, plan_schema, validate_spec
from cadence_mcp_bridge.personal_draw_oa import check_frames, render
from cadence_mcp_bridge.personal_draw_placement import check_placement
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _sample() -> tuple[Data, Data]:
    rules = {"width": 2, "space": 2, "area": 4}
    access = [
        dict(terminal="First", net="A", layer="Bus", box=[0, 2, 4, 6]),
        dict(terminal="Second", net="B", layer="Bus", box=[16, 2, 20, 6]),
    ]
    stack = dict(
        lower="Base",
        upper="Bus",
        cut_layer="Hole",
        space=2,
        bottom=[-2, -2, 2, 2],
        top=[-2, -2, 2, 2],
        cut=[-1, -1, 1, 1],
        enclosures=[
            dict(layer="Shell", net="Ref", box=[-6, -6, 6, 6], space=2),
            dict(layer="Cover", net="Ref", box=[-7, -7, 7, 7], space=2),
        ],
    )
    spec: Data = dict(
        grid=1,
        outline=[0, 0, 96, 64],
        separation=0,
        nets={"A": "signal", "B": "signal", "Ref": "ground"},
        layers={"Base": rules.copy(), "Bus": rules.copy()},
        vias={"Body": stack},
        instances={
            "Unit": dict(
                role="device",
                variant="Pair",
                orientations=["R0"],
                box=[0, 0, 20, 12],
                access=access,
                blockages=[],
                opening=None,
                contains=[],
            )
        },
        pins={n: dict(net=n, layers=["Bus"], direction="inputOutput") for n in ("A", "B", "Ref")},
        symmetry=[],
        dummy_pairs=[],
        substrate_contact={"pin": "Ref", "via": "Body"},
    )
    plan: Data = dict(
        version=1,
        devices=[dict(id="Unit", at=[8, 12], orientation="R0")],
        guards=[],
        dummies=[],
        symmetry=[],
        routes=[
            dict(net="Ref", layer="Base", width=6, points=[[48, 17], [48, 19]]),
            dict(net="Ref", layer="Bus", width=6, points=[[48, 18], [64, 18]]),
        ],
        vias=[dict(net="Ref", via="Body", at=[48, 18])],
        pins=[
            dict(id=n, net=n, layer="Bus", box=box)
            for n, box in (
                ("A", [8, 14, 12, 18]),
                ("B", [24, 14, 28, 18]),
                ("Ref", [60, 16, 64, 20]),
            )
        ],
    )
    return spec, plan


def _check(spec: Data, plan: Data) -> Data:
    inventory = expand_plan(spec, plan)
    check_placement(spec, plan)
    return check_wiring(spec, inventory)


def test_return_is_one_physical_endpoint_not_an_extra_device_terminal() -> None:
    spec, plan = _sample()
    before = deepcopy((spec, plan))
    result = _check(spec, plan)
    assert (result["nets"], result["terminals"], result["pins"], result["vias"]) == (3, 2, 3, 1)
    assert before == (spec, plan)
    assert len(spec["instances"]) == 1
    assert set(plan_schema()["properties"]) == set(plan)
    assert len(plan) == 8
    # An ordinary masked stack by itself never confers an endpoint.
    del spec["substrate_contact"]
    with pytest.raises(Refused, match="draw_missing_terminal"):
        _check(spec, plan)
    # The legacy two-port device still needs no extra geometry.
    del spec["nets"]["Ref"], spec["pins"]["Ref"], spec["vias"]["Body"]
    plan["routes"].clear()
    plan["vias"].clear()
    plan["pins"].pop()
    plain = _check(spec, plan)
    assert (plain["nets"], plain["terminals"], plain["pins"], plain["vias"]) == (2, 2, 2, 0)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        [],
        {},
        {"via": "Body"},
        {"pin": "Ref"},
        {"pin": True, "via": "Body"},
        {"pin": "Ref", "via": "Absent"},
        {"pin": "A", "via": "Body"},
        {"pin": "Ref", "via": "Body", "skip": True},
    ],
)
def test_operator_only_exact_declaration(bad: object) -> None:
    spec, plan = _sample()
    plan["substrate_contact"] = spec["substrate_contact"]
    with pytest.raises(Refused, match="draw_fields"):
        expand_plan(spec, plan)
    spec["substrate_contact"] = bad
    with pytest.raises(Refused):
        validate_spec(spec)


@pytest.mark.parametrize(
    "bad",
    [
        "role",
        "extra_pin",
        "lower_pin",
        "direction",
        "pretend_terminal",
        "bare",
        "wrong_mask_net",
        "mask_layer",
        "mask_box",
        "wrong_label",
    ],
)
def test_no_implied_substrate_from_names_roles_or_masks(bad: str) -> None:
    s, _ = _sample()
    stack = s["vias"]["Body"]
    if bad == "role":
        s["nets"]["Ref"] = "supply"
    elif bad == "extra_pin":
        s["pins"]["Other"] = deepcopy(s["pins"]["Ref"])
    elif bad == "lower_pin":
        s["pins"]["Ref"]["layers"] = ["Base"]
    elif bad == "direction":
        s["pins"]["Ref"]["direction"] = "output"
    elif bad == "pretend_terminal":
        s["instances"]["Unit"]["access"].append(
            dict(terminal="Third", net="Ref", layer="Bus", box=[8, 2, 12, 6])
        )
    elif bad == "bare":
        del stack["enclosures"]
    elif bad == "wrong_mask_net":
        s["nets"]["Other"] = "ground"
        for mask in stack["enclosures"]:
            mask["net"] = "Other"
    elif bad == "mask_layer":
        stack["enclosures"][0]["layer"] = "Bus"
    elif bad == "mask_box":
        stack["enclosures"][1]["box"] = [-1, -1, 1, 1]
    elif bad == "wrong_label":
        s["pins"]["Ref"]["net"] = "A"
    else:
        raise AssertionError(bad)
    with pytest.raises(Refused):
        validate_spec(s)


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ("alias", "draw_substrate_template"),
        ("other_stack", "draw_substrate_template"),
        ("pin_only", "draw_substrate_open"),
        ("missing_pin", "draw_missing_pin"),
        ("missing_bottom", "draw_substrate_landing"),
        ("missing_top", "draw_substrate_landing"),
        ("extra_contact", "draw_substrate_landing"),
        ("duplicate_stack", "draw_substrate_template"),
        ("outside_mask", "draw_substrate_landing"),
        ("branch_open", "draw_open_net"),
        ("uncovered_pin", "draw_pin_open"),
        ("short", "draw_short"),
        ("plate_open", "draw_missing_terminal"),
        ("wrong_net", "draw_mask_net"),
        ("broken_landing", "draw_substrate_landing"),
        ("corner", "draw_corner_contact"),
    ],
)
def test_actual_stack_and_single_connected_port(bad: str, reason: str) -> None:
    s, p = _sample()
    stack = s["vias"]["Body"]
    if bad == "wrong_net":
        p["vias"][0]["net"] = "A"
    elif bad == "broken_landing":
        p["routes"][0]["points"] = [[40, 17], [40, 19]]
    elif bad == "corner":
        p["routes"][1]["points"] = [[48, 18], [50, 18]]
        p["routes"].append(dict(net="Ref", layer="Bus", width=6, points=[[56, 24], [64, 24]]))
        p["pins"][-1]["box"] = [60, 22, 64, 26]
    elif bad == "alias":
        s["vias"]["Alias"] = deepcopy(stack)
        p["vias"][0]["via"] = "Alias"
    elif bad == "other_stack":
        s["vias"]["Ordinary"] = {k: v for k, v in stack.items() if k != "enclosures"}
        p["vias"][0]["via"] = "Ordinary"
    elif bad == "pin_only":
        p["vias"].clear()
        p["routes"].pop(0)
    elif bad == "missing_pin":
        p["pins"].pop()
    elif bad == "missing_bottom":
        p["routes"].pop(0)
    elif bad == "missing_top":
        p["routes"].pop()
        p["pins"][-1]["box"] = [46, 16, 50, 20]
    elif bad == "duplicate_stack":
        p["vias"].append(deepcopy(p["vias"][0]))
    elif bad == "extra_contact":
        p["vias"].append(dict(net="Ref", via="Body", at=[80, 18]))
        p["routes"][1]["points"][1][0] = 80
        p["routes"].append(dict(net="Ref", layer="Base", width=6, points=[[80, 17], [80, 19]]))
    elif bad == "outside_mask":
        p["routes"][0]["points"] = [[48, 10], [48, 26]]
    elif bad == "branch_open":
        # Pin fully covered on a remote island. The tap itself remains complete.
        p["routes"][1]["points"] = [[48, 18], [50, 18]]
        p["routes"].append(dict(net="Ref", layer="Bus", width=6, points=[[60, 18], [64, 18]]))
    elif bad == "uncovered_pin":
        p["pins"][-1]["box"] = [66, 16, 70, 20]
    elif bad == "short":
        p["routes"][1]["points"][0][0] = 26
    elif bad == "plate_open":
        del s["pins"]["A"]
        p["pins"].pop(0)
    else:
        raise AssertionError(bad)
    with pytest.raises(Refused, match=reason):
        _check(s, p)


def test_expansion_binds_the_template_name_and_wiring_checks_for_aliases() -> None:
    spec, plan = _sample()
    spec["vias"]["Alias"] = deepcopy(spec["vias"]["Body"])
    plan["vias"][0]["via"] = "Alias"
    with pytest.raises(Refused, match="draw_substrate_template"):
        expand_plan(spec, plan)
    plan["vias"][0]["via"] = "Body"
    inventory = expand_plan(spec, plan)
    with pytest.raises(Refused, match="draw_substrate_template"):
        check_wiring(spec, inventory)


def test_reordered_masks_do_not_make_a_distinct_dedicated_template() -> None:
    spec, plan = _sample()
    stack = spec["vias"]["Body"]
    stack["enclosures"][0]["space"] = 3
    alias = deepcopy(stack)
    alias["enclosures"].reverse()
    spec["vias"]["Alias"] = alias
    with pytest.raises(Refused, match="draw_substrate_template"):
        _check(spec, plan)

    # A different footprint on one mask is physically distinct.
    alias["enclosures"][0]["box"][0] -= 1
    assert _check(spec, plan)["vias"] == 1


def test_dedicated_inventory_preserves_mask_order_and_ids() -> None:
    spec, plan = _sample()
    inventory = expand_plan(spec, plan)
    rows = inventory["rectangles"]
    rows[-2], rows[-1] = rows[-1], rows[-2]
    with pytest.raises(Refused, match="draw_mask_binding"):
        check_wiring(spec, inventory)
    rows[-2]["id"], rows[-1]["id"] = rows[-1]["id"], rows[-2]["id"]
    with pytest.raises(Refused, match="draw_via_template"):
        check_wiring(spec, inventory)


def test_single_mask_contact_needs_full_upper_landing_coverage() -> None:
    spec, plan = _sample()
    spec["vias"]["Body"]["enclosures"].pop()
    assert _check(spec, plan)["vias"] == 1
    # The wire still touches the pad and covers the pin, but misses one pad edge.
    plan["routes"][1]["points"][0][0] = 50
    with pytest.raises(Refused, match="draw_substrate_landing"):
        _check(spec, plan)


@pytest.mark.parametrize("masked", [False, True])
@pytest.mark.parametrize("position", [0, 1])
def test_independent_ground_via_never_supplies_an_endpoint(masked: bool, position: int) -> None:
    spec, plan = _sample()
    spec["nets"]["A"] = "ground"
    other = deepcopy(spec["vias"]["Body"])
    if masked:
        for enclosure in other["enclosures"]:
            enclosure["net"] = "A"
        # Ordinary vias retain their ordered template matching.
        alias = deepcopy(other)
        alias["enclosures"].reverse()
        alias["enclosures"][0]["space"] = 3
        spec["vias"]["LinkAlias"] = alias
    else:
        del other["enclosures"]
    spec["vias"]["Link"] = other
    plan["routes"].append(dict(net="A", layer="Base", width=6, points=[[10, 15], [10, 17]]))
    plan["vias"].insert(position, dict(net="A", via="Link", at=[10, 16]))
    result = _check(spec, plan)
    assert (result["terminals"], result["pins"], result["vias"]) == (2, 3, 2)
    del spec["pins"]["A"]
    plan["pins"].pop(0)
    with pytest.raises(Refused, match="draw_missing_terminal"):
        _check(spec, plan)


def test_wire_chain_must_reach_the_registered_landing() -> None:
    spec, plan = _sample()
    plan["routes"][1]["points"] = [[48, 18], [52, 18]]
    lead = dict(net="Ref", layer="Bus", width=6, points=[[58, 18], [64, 18]])
    plan["routes"].append(lead)
    assert _check(spec, plan)["wires"] == 3
    # The label stays fully covered, but the two islands are now separated.
    plan["routes"][-1]["points"][0][0] = 60
    with pytest.raises(Refused, match="draw_open_net"):
        _check(spec, plan)


@pytest.mark.parametrize("suffix", ["bottom", "cut", "top", "enclosure0", "enclosure1"])
def test_stack_identity_and_relative_positions_are_verified(suffix: str) -> None:
    spec, plan = _sample()
    inventory = expand_plan(spec, plan)
    row = next(r for r in inventory["rectangles"] if r["id"] == "V0_" + suffix)
    row["id"] = "Other"
    with pytest.raises(Refused):
        check_wiring(spec, inventory)
    row["id"] = "V0_" + suffix
    row["box"][0] += 1
    with pytest.raises(Refused):
        check_wiring(spec, inventory)


def _drawing() -> tuple[Data, Data]:
    spec, plan = _sample()
    unit = spec["instances"]["Unit"]
    params = [dict(name="Count", kind="int", value=1)]
    geom = dict(
        library="Catalog",
        cell="Pair",
        kind="primitive",
        scale=10,
        box=unit["box"],
        terminals=sorted([a["terminal"], "Blue", "pin", *a["box"]] for a in unit["access"]),
    )
    binding = dict(
        kind="primitive",
        parameters_sha256=sha(params),
        geometry_sha256=sha(geom),
    )
    site: Data = dict(
        drawing=spec,
        cell="Sample",
        source_sha256="1" * 64,
        reports={"schematic_library": "Source"},
        geometry=dict(scale=10, rule_pack="2" * 64),
        drawing_bindings=dict(
            source_library="Source",
            source_path="/toy/Source",
            cell="Sample",
            source_sha256="1" * 64,
            pack_sha256="2" * 64,
            spec_sha256=sha(spec),
            variants={"Pair": binding},
        ),
        drawing_oa=dict(
            technology="Catalog",
            libraries={"Source": "/toy/Source", "Catalog": "/toy/Catalog"},
            layers=dict(Base="Red", Bus="Blue", Hole="Green", Shell="Gold", Cover="Silver"),
            variants={
                "Pair": dict(library="Catalog", cell="Pair", purpose="pin", parameters=params)
            },
        ),
        targets=[dict(library="Copy", path="/toy/Copy")],
    )
    return site, plan


def test_binding_rejects_retarget_even_if_the_stack_is_equivalent() -> None:
    site, plan = _drawing()
    spec = site["drawing"]
    spec["vias"]["Other"] = spec["vias"].pop("Body")
    spec["substrate_contact"]["via"] = "Other"
    plan["vias"][0]["via"] = "Other"
    with pytest.raises(Refused, match="draw_scope_changed"):
        personal_draw.compile_plan(site, plan)


@pytest.mark.parametrize("kind", ["bottom", "top", "cut", "enclosure", "pin", "wire"])
def test_missing_contact_shapes_in_both_inventories_are_refused(kind: str) -> None:
    site, plan = _drawing()
    compiled = personal_draw.compile_plan(site, plan)
    inv = compiled["inventory"]
    frame: Data = dict(
        complete=True,
        errors=[],
        target="Copy",
        cell="Sample",
        layout_sha256="3" * 64,
        masters={
            "Unit": {
                k: v
                for k, v in site["drawing_bindings"]["variants"]["Pair"].items()
                if k.endswith("_sha256")
            }
        },
        inventory=inv,
        other_objects=[],
    )
    guest: Data = dict(
        separate_reopen=True,
        created_exclusive=True,
        target_absent_before=True,
        copy_target="Copy",
        copy_cell="Sample",
        copy_revision=1,
        saved_layout_sha256="3" * 64,
        readback_layout_sha256="3" * 64,
        plan_sha256=compiled["plan_sha256"],
        binding_sha256=compiled["binding_sha256"],
        saved=dict(deepcopy(frame), session_sha256="4" * 64),
        reopened=dict(deepcopy(frame), session_sha256="5" * 64),
    )
    assert personal_draw.read_drawing(site, deepcopy(guest), compiled, "Copy", 1) == inv
    reused = deepcopy(guest)
    reused["reopened"]["session_sha256"] = reused["saved"]["session_sha256"]
    with pytest.raises(Refused, match="draw_session_reused"):
        personal_draw.read_drawing(site, reused, compiled, "Copy", 1)
    for phase in ("reopened", "saved"):
        damaged = deepcopy(guest)
        seen = damaged[phase]["inventory"]
        if kind == "pin":
            seen["pins"].pop()
        else:
            rows = seen["rectangles"]
            rows.remove(next(r for r in rows if r["kind"] == kind))
        with pytest.raises(Refused):
            check_wiring(site["drawing"], seen)
        with pytest.raises(Refused, match="draw_reopen_mismatch"):
            personal_draw.read_drawing(site, damaged, compiled, "Copy", 1)


def test_contact_records_are_bound_to_both_expected_native_frames() -> None:
    site, plan = _drawing()
    _, _, expected = render(site, plan, 1)

    def frame(phase: str, rows: list[str]) -> Data:
        return dict(complete=True, errors=[], lines=[f"DOA_BEGIN|1|{phase}", *rows, "DOA_END|1"])

    check_frames(expected, frame("create", expected), frame("reopen", expected[::-1]))
    for label in ("r_V0_cut", "r_V0_enclosure0", "r_V0_enclosure1", "p_Ref", "l_Ref"):
        row = next(r for r in expected if f"|{label}|" in r)
        damaged = [r if r != row else row.replace("|Ref|", "|A|") for r in expected]
        assert damaged != expected
        for create, reopen in ((damaged, expected), (expected, damaged), (damaged, damaged)):
            with pytest.raises(Refused, match="draw_oa_observation"):
                check_frames(expected, frame("create", create), frame("reopen", reopen))
