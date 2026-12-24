"""Fictional, offline inventory changes and independent readback frames."""

from __future__ import annotations

from pathlib import Path as FilePath

import pytest
from pydantic import ValidationError

from cadence_mcp_bridge.layout_models import LayoutBBox, LayoutPoint
from cadence_mcp_bridge.layout_owned import (
    Add,
    Catalog,
    Delete,
    Device,
    DeviceSpec,
    Edit,
    Label,
    Layer,
    Layout,
    Move,
    Path,
    Rect,
    Resize,
    Via,
    ViaSpec,
    apply_edits,
    bounds,
    segments,
    validate_layout,
)
from cadence_mcp_bridge.layout_owned_native import (
    OwnedTarget,
    owned_digest,
    render_owned,
    validate_reopen,
    validate_saved,
)
from cadence_mcp_bridge.layout_rules import ObservedPCell, PCellParameter, read_rule_pack
from cadence_mcp_bridge.layout_v2_models import ParameterValue, SchematicCDF

TARGET = OwnedTarget(
    library="Trial",
    cell="Toy",
    schematic_library="Ref",
    schematic_cell="RefCell",
    technology_library="Tech",
)
SMALL = DeviceSpec(
    instance="Mock",
    variant="small",
    box=(0, 0, 8, 12),
    cdf=SchematicCDF(
        schematic_instance_id="first",
        schematic_name="Mock",
        master=ObservedPCell(
            master_id="toy",
            library="Parts",
            cell="Toy",
            parameters=(PCellParameter(name="span", value_type="int"),),
        ),
        effective_cdf=(ParameterValue(name="span", value_type="int", value="7"),),
        bbox_dbu=LayoutBBox(lower_left=LayoutPoint(x=0, y=0), upper_right=LayoutPoint(x=8, y=12)),
    ),
)
CAT = Catalog(
    dbu_per_um=100,
    grid=2,
    layers=tuple(
        Layer(layer=n, purpose="draw", label_purpose="pin", minimum_width=4)
        for n in ("A", "B", "C")
    ),
    pins=("Input", "Output"),
    vias=(
        ViaSpec(variant="low", definition="Low", lower="A", upper="B", box=(-2, -2, 2, 2)),
        ViaSpec(variant="tall", definition="Tall", lower="A", upper="B", box=(-4, -4, 4, 4)),
        ViaSpec(variant="other", definition="Other", lower="B", upper="C", box=(-4, -4, 4, 4)),
    ),
    devices=(
        SMALL,
        DeviceSpec(instance="Mock", variant="large", box=(0, 0, 8, 20)),
        DeviceSpec(instance="Mock2", variant="other", box=(0, 0, 8, 20)),
    ),
)
WIRE = Path(object_id="wire", layer="B", points=((0, 0), (10, 0), (10, 20)), width=4)
PLAN = Layout(
    objects=(
        Rect(object_id="rail", layer="A", box=(-4, -4, 40, 4)),
        WIRE,
        Device(object_id="dev", variant="small", at=(20, 20)),
        Via(object_id="join", variant="low", at=(0, 0)),
        Label(object_id="text", layer="A", name="Input", at=(2, 0)),
    )
)


def test_create_shift_resize_delete_across_fresh_inventories() -> None:
    original = Layout()
    plan = apply_edits(original, tuple(Add(item=o) for o in PLAN.objects), CAT, repair=False)
    assert plan == PLAN
    moved = apply_edits(
        plan,
        tuple(Move(object_id=o.object_id, delta=(2, -2)) for o in plan.objects),
        CAT,
        repair=True,
    )
    assert [bounds(o, CAT) for o in moved.objects] == [
        (22, 18, 30, 30),
        (0, -4, 4, 0),
        (-2, -6, 42, 2),
        (4, -2, 4, -2),
        (2, -4, 14, 18),
    ]
    resized = apply_edits(
        moved,
        (
            Resize(object_id="rail", box=(-10, -10, 12, 12)),
            Resize(object_id="wire", points=((0, 0), (8, 0)), width=8),
            Resize(object_id="join", variant="tall"),
            Resize(object_id="dev", variant="large"),
        ),
        CAT,
        repair=False,
    )
    assert [bounds(o, CAT) for o in resized.objects] == [
        (22, 18, 30, 38),
        (-2, -6, 6, 2),
        (-10, -10, 12, 12),
        (4, -2, 4, -2),
        (0, -4, 8, 4),
    ]
    empty = apply_edits(
        resized, tuple(Delete(object_id=o.object_id) for o in resized.objects), CAT, repair=False
    )
    assert empty == original
    assert plan == PLAN and bounds(WIRE, CAT) == (0, -2, 12, 20)
    assert segments(WIRE) == ((0, -2, 10, 2), (8, 0, 12, 20), (8, -2, 12, 2))


@pytest.mark.parametrize(
    "edit",
    [
        Move(object_id="join", delta=(0, 1)),
        Move(object_id="rail", delta=(0, 2147483646)),
        Delete(object_id="foreign"),
        Move(object_id="wire", delta=(0, 0)),
        Add(item=WIRE),
        Resize(object_id="rail", box=(0, 0, 20, 2)),
        Resize(object_id="join", variant="other"),
        Resize(object_id="join", width=8),
        Resize(object_id="dev", variant="other"),
        Resize(object_id="wire", width=6),
        Resize(object_id="wire", points=((0, 0), (8, 2))),
        Resize(object_id="wire", points=((0, 0), (8, 0), (10, 0))),
        Resize(object_id="wire", points=((0, 0), (8, 0), (8, 0))),
        Resize(object_id="wire", points=((0, 0), (9, 0), (9, 2), (20, 2))),
        Add(item=Device(object_id="extra", variant="large", at=(2, 0))),
        Add(item=Via(object_id="extra", variant="missing", at=(2, 0))),
        Add(item=Label(object_id="extra", layer="B", name="Input", at=(0, 0))),
        Add(item=Label(object_id="extra", layer="B", name="Output", at=(4, 10))),
        Add(item=Label(object_id="extra", layer="B", name="Unapproved", at=(0, 0))),
        Add(item=Rect(object_id="extra", layer="X", box=(0, 0, 4, 4))),
        Delete(object_id="rail"),
    ],
)
def test_reject_wrong_object_type_grid_binding_or_topology(edit: Edit) -> None:
    with pytest.raises(ValueError):
        apply_edits(PLAN, (edit,), CAT, repair=False)


@pytest.mark.parametrize(
    "edit",
    [
        Delete(object_id="dev"),
        Add(item=Device(object_id="replacement", variant="other", at=(20, 20))),
        Resize(object_id="dev", variant="large"),
    ],
)
def test_repair_locks_every_device_identity(edit: Edit) -> None:
    with pytest.raises(ValueError, match="device_locked"):
        apply_edits(PLAN, (edit,), CAT, repair=True)


def test_wire_input_strict_even_when_catalog_looks_valid() -> None:
    with pytest.raises(ValidationError):
        Label.model_validate_json(
            '{"object_id":"hint","layer":"A","name":"Input","at":[true,0],"script":"bad"}'
        )
    with pytest.raises(ValidationError):
        Resize(object_id="join", width=4, variant="tall")
    with pytest.raises(ValidationError):
        Layout(objects=(WIRE, WIRE))
    with pytest.raises(ValueError):
        apply_edits(PLAN, (), CAT, repair=True)
    with pytest.raises(ValueError):
        apply_edits(PLAN, (Delete(object_id="wire"), Add(item=WIRE)), CAT, repair=True)
    with pytest.raises(ValidationError):
        render_owned(TARGET.model_copy(update={"library": 'a")'}), CAT, PLAN)
    with pytest.raises(ValueError):
        render_owned(TARGET.model_copy(update={"library": "Ref"}), CAT, PLAN)
    with pytest.raises(ValueError):
        validate_layout(PLAN, CAT.model_copy(update={"grid": 3}))


def test_catalog_requires_observed_pairs_width_and_via_definition() -> None:
    pack, _ = read_rule_pack(FilePath("docs/examples/layout/synthetic-rule-pack-v1.json"))
    obs = pack.observed
    via = obs.vias[0]
    a, b = via.bbox_dbu.lower_left, via.bbox_dbu.upper_right
    cat = Catalog(
        dbu_per_um=obs.dbu_per_um,
        grid=obs.grid_dbu,
        layers=tuple(
            Layer(
                layer=p.layer,
                purpose=p.purpose,
                minimum_width=pack.minimum_width_dbu((p.layer, p.purpose)),
            )
            for p in obs.layers
        ),
        vias=(
            ViaSpec(
                variant=via.via_id,
                definition=via.definition,
                lower=via.lower.layer,
                upper=via.upper.layer,
                box=(a.x, a.y, b.x, b.y),
            ),
        ),
    )
    cat.check_pack(pack)
    with pytest.raises(ValueError, match="pack_via"):
        cat.model_copy(update={"vias": CAT.vias}).check_pack(pack)
    with pytest.raises(ValueError, match="pack_layer"):
        bad = cat.layers[0].model_copy(update={"minimum_width": cat.layers[0].minimum_width + 1})
        cat.model_copy(update={"layers": (bad,)}).check_pack(pack)
    with pytest.raises(ValueError, match="pack_pcell"):
        cat.model_copy(update={"devices": CAT.devices}).check_pack(pack)


DIGEST = owned_digest(TARGET, CAT, PLAN)
FRAME = f"""MCP_OWNED_OPEN|{DIGEST}
L|text|A|pin|Input|2|0
R|rail|A|draw|-4|-4|40|4
MCP_LAYOUT_GEOMETRY|2
V|join|Low|R0|0|0|-2|-2|2|2
J|dev|Mock|Parts|Toy|R0|20|20|20|20|28|32
A|dev|span|int|7
W|wire|B|draw|4|0|-2|12|20|0|0|10|0|10|20
END_LAYOUT_GEOMETRY
MCP_OWNED_END|{DIGEST}
""".encode("ascii")


def test_materialization_generates_separate_immutable_programs() -> None:
    write = render_owned(TARGET, CAT, PLAN)
    read = render_owned(TARGET, CAT, PLAN, read_only=True)
    assert write.index(b'when(ddGetObj("Trial"') < write.index(b'cv=dbOpenCellViewByType("Trial"')
    for command in (
        b"dbCreateRect",
        b"dbCreatePath",
        b"dbCreateLabel",
        b"dbCreateVia",
        b"dbCreateParamInst",
        b"dbReplaceProp",
        b"dbSave(cv)",
    ):
        assert command in write and command not in read
    assert b'dbOpenCellViewByType("Trial" "Toy" "layout" "maskLayout" "r")' in read
    assert b"mcpV2Collect(cv devices)" in read
    assert b"dbDelete" not in write
    assert b'mcpV2Source("Ref" "RefCell" devices)' in write
    saved = f"MCP_OWNED_SAVED|{DIGEST}\n".encode()
    validate_saved(saved, TARGET, CAT, PLAN)
    assert validate_reopen(FRAME, TARGET, CAT, PLAN) == PLAN
    with pytest.raises(ValueError):
        validate_saved(saved + saved, TARGET, CAT, PLAN)
    with pytest.raises(ValueError):
        validate_reopen(saved, TARGET, CAT, PLAN)
    with pytest.raises(ValueError):
        validate_reopen(FRAME, TARGET.model_copy(update={"cell": "Other"}), CAT, PLAN)


@pytest.mark.parametrize(
    "bad_frame",
    [
        FRAME + FRAME,
        FRAME + b"V|unexpected\n",
        b"L|unexpected\n" + FRAME,
        FRAME + b"\x00",
        FRAME + b"x" * 1_048_576,
        FRAME[:-9],
    ],
    ids=("duplicate", "trailing", "leading", "nul", "oversize", "truncated"),
)
def test_refuse_extra_truncated_or_unbounded_frames(bad_frame: bytes) -> None:
    with pytest.raises(ValueError):
        validate_reopen(bad_frame, TARGET, CAT, PLAN)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"Input", b"Output"),
        (b"pin", b"draw"),
        (b"40|4", b"42|4"),
        (b"R|rail", b"R|other"),
        (b"Low", b"Tall"),
        (b"R0", b"MX"),
        (b"Parts", b"Other"),
        (b"int|7", b"int|8"),
        (b"int|7", b"float|7"),
        (b"10|20", b"10|22"),
        (b"draw|4|0", b"draw|8|0"),
        (b"END_LAYOUT_GEOMETRY", b"truncated"),
        (b"W|wire", b"A|dev|span|int|7\nW|wire"),
        (b"R|rail", b"R|rail|A|draw|-4|-4|40|4\nR|rail"),
        (b"MCP_OWNED_END", b"MCP_LAYOUT_ERROR|failed\nMCP_OWNED_END"),
    ],
)
def test_frame_requires_exact_reopened_inventory(old: bytes, new: bytes) -> None:
    with pytest.raises(ValueError):
        validate_reopen(FRAME.replace(old, new), TARGET, CAT, PLAN)
