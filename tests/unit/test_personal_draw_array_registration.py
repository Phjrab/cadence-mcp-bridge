"""Exercise operator-defined arrays separately from the unchanged plan schema."""

from copy import deepcopy

import pytest
from test_personal_draw_arrays import border, example

from cadence_mcp_bridge.personal_draw_data import expand_plan, validate_spec
from cadence_mcp_bridge.personal_draw_placement import check_placement
from cadence_mcp_bridge.personal_registration import Data, Refused


def _registered() -> tuple[Data, Data]:
    arrays, poses = example()
    border(arrays, poses, "R0", "R0")
    instances: Data = {}
    plan: Data = dict(
        version=1, devices=[], guards=[], dummies=[], pins=[], symmetry=[], routes=[], vias=[]
    )
    for key, (orientation, box) in poses.items():
        dummy = key.startswith("D")
        net = "G" if dummy else "N" + key[0]
        instances[key] = dict(
            role="dummy" if dummy else "device",
            variant="FrameTile" if dummy else "Tile",
            box=[0, 0, 5, 7],
            orientations=["R0", "MY", "MX", "R180"],
            access=[
                dict(terminal="Hi", net=net, layer="Wire", box=[0, 0, 2, 2]),
                dict(terminal="Lo", net="G", layer="Wire", box=[3, 5, 5, 7]),
            ],
            blockages=[],
            contains=[],
            opening=None,
        )
        plan["dummies" if dummy else "devices"].append(
            dict(id=key, at=box[:2], orientation=orientation)
        )
    spec: Data = dict(
        grid=1,
        outline=[-100, -100, 100, 100],
        nets=dict(NA="signal", NB="signal", G="ground"),
        separation=0,
        layers=dict(Wire=dict(width=2, space=1, area=4)),
        vias={},
        instances=instances,
        pins={},
        symmetry=[],
        dummy_pairs=[],
        arrays=arrays,
    )
    return spec, plan


def test_full_ring_is_required_by_registration_only() -> None:
    spec, plan = _registered()
    validate_spec(spec)
    assert len(expand_plan(spec, plan)["instances"]) == 16
    metrics = check_placement(spec, plan)
    assert metrics["dummy_pairs"] == 0
    assert metrics["arrays"]["Bank"]["border_units"] == 12
    with pytest.raises(Refused):
        expand_plan(spec, dict(plan, arrays={}))
    with pytest.raises(Refused):
        expand_plan(spec, dict(plan, dummies=[]))
    # An operator omitting the border may never turn orphan dummies into free placements.
    spec["arrays"]["Bank"]["border"] = None
    with pytest.raises(Refused, match="draw_dummy_pairs"):
        check_placement(spec, plan)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("arrays", {}),
        ("arrays", None),
        ("arrays.Bank.rows", True),
        ("arrays.Bank.columns", 2.0),
        ("arrays.Bank.pitch", [4, 7]),
        ("arrays.Bank.pitch", [12, 0]),
        ("arrays.Bank.orientation", "any"),
        ("arrays.Bank.unit_value", 0),
        ("arrays.Bank.terminals", ["Hi", "Hi"]),
        ("arrays.Bank.groups.B.nets", ["G", "NB"]),
        ("arrays.Bank.groups.A.nets", ["G", "G"]),
        ("arrays.Bank.groups.B.total", 5),
        ("arrays.Bank.groups.A.members", ["A1", "A1"]),
        ("arrays.Bank.border.nets", ["G", "NA"]),
        ("arrays.Bank.border.members", ["A2"]),
        ("instances.A2.variant", "VariantB"),
        ("instances.A2.box", [-1, 0, 5, 7]),
        ("instances.A2.blockages", [dict(layer="Wire", box=[2, 2, 3, 3])]),
        ("instances.D1.role", "device"),
        ("instances.D5.variant", "Tile"),
    ],
)
def test_invalid_site_never_reaches_preview(path: str, value: object) -> None:
    spec, _ = _registered()
    target = spec
    *parents, key = path.split(".")
    for parent in parents:
        target = target[parent]
    target[key] = value
    with pytest.raises(Refused):
        validate_spec(spec)


def test_disjoint_members_and_fixed_plate_geometry() -> None:
    spec, _ = _registered()
    arrays = spec["arrays"]
    arrays["Other"] = deepcopy(arrays["Bank"])
    with pytest.raises(Refused, match="draw_array_members"):
        validate_spec(spec)
    del arrays["Other"]
    spec["dummy_pairs"] = [dict(left="D0", right="D1", first="A1", second="A2")]
    with pytest.raises(Refused, match="draw_array_members"):
        validate_spec(spec)
    spec["dummy_pairs"] = []
    ports = spec["instances"]["B2"]["access"]
    ports.reverse()
    validate_spec(spec)
    ports[0]["box"] = [2, 5, 5, 7]
    with pytest.raises(Refused, match="draw_array_unit"):
        validate_spec(spec)


def test_registration_checks_feasibility_per_group_and_for_the_ring() -> None:
    spec, _ = _registered()
    bank = spec["arrays"]["Bank"]
    roster = spec["instances"]
    roster["A1"]["orientations"] = ["MX"]
    roster["B1"]["orientations"] = ["R0"]
    with pytest.raises(Refused, match="draw_array_orientation"):
        validate_spec(spec)  # No common orientation across groups.
    bank["orientation"] = "opposite"
    validate_spec(spec)
    roster["A2"]["orientations"] = ["MX", "R180"]
    with pytest.raises(Refused, match="draw_array_orientation"):
        validate_spec(spec)  # A1 needs MY within its own group.
    roster["A2"]["orientations"] = ["MY"]
    for key in bank["border"]["members"][:7]:
        roster[key]["orientations"] = ["R0", "MX"]
    with pytest.raises(Refused, match="draw_array_orientation"):
        validate_spec(spec)  # Seven units can only use six positions.
    roster["D0"]["orientations"] = ["MY"]
    validate_spec(spec)


def test_enclosing_guard_and_foreign_device_between_units() -> None:
    spec, plan = _registered()
    instances = spec["instances"]
    instances["Wall"] = dict(
        role="guard",
        variant="Wrapper",
        box=[-60, -80, 20, 0],
        orientations=["R0"],
        access=[],
        blockages=[],
        opening=[-55, -75, 15, -5],
        contains=list(instances),
    )
    plan["guards"].append(dict(id="Wall", at=[0, 0], orientation="R0"))
    expand_plan(spec, plan)
    assert check_placement(spec, plan)["enclosed"] == 16

    instances["Extra"] = deepcopy(instances["A1"])
    instances["Wall"]["contains"].append("Extra")
    plan["devices"].append(dict(id="Extra", at=[-25, -53], orientation="R0"))
    expand_plan(spec, plan)
    with pytest.raises(Refused, match="draw_array_intrusion"):
        check_placement(spec, plan)
