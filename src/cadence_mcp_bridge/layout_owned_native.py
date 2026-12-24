"""Generate a fixed create-once program and an independent read-only verifier.

No launcher, path, registration, resource authority or user program is supplied
here. The caller holds the exclusive operator lock over both invocations.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Self

from pydantic import model_validator

from cadence_mcp_bridge import _layout_geometry as geometry
from cadence_mcp_bridge import _layout_rendering as render
from cadence_mcp_bridge.layout_owned import (
    Catalog,
    Device,
    Label,
    Layout,
    Object,
    Path,
    Point,
    Rect,
    Via,
    bounds,
    validate_layout,
)
from cadence_mcp_bridge.layout_v2_models import SchematicCDF
from cadence_mcp_bridge.variable_contracts import BindingName, VariableModel, canonical_digest


class OwnedTarget(VariableModel):
    library: BindingName
    cell: BindingName
    schematic_library: BindingName
    schematic_cell: BindingName
    technology_library: BindingName

    @model_validator(mode="after")
    def exclusive(self) -> Self:
        if self.library in (self.schematic_library, self.technology_library):
            raise ValueError("owned_protected_library")
        return self


class _Materialization(VariableModel):
    target: OwnedTarget
    catalog: Catalog
    layout: Layout


def owned_digest(target: OwnedTarget, catalog: Catalog, layout: Layout) -> str:
    return canonical_digest(_Materialization(target=target, catalog=catalog, layout=layout))


def _cdf(obj: Device, catalog: Catalog) -> SchematicCDF:
    cdf = catalog.device(obj.variant).cdf
    if cdf is None:
        raise ValueError("owned_abstract_device")
    return cdf


def _number(n: int, catalog: Catalog) -> str:
    return str(render.coordinate(n, catalog.dbu_per_um))  # type: ignore[no-untyped-call]


def _create(item: Object, catalog: Catalog) -> str:
    def point(p: Point) -> str:
        return f"list({_number(p[0], catalog)} {_number(p[1], catalog)})"

    start = ""
    if isinstance(item, Device):
        cdf = _cdf(item, catalog)
        params = geometry.parameters(render, cdf.model_dump(mode="json"))  # type: ignore[no-untyped-call]
        start = (
            f'master=dbOpenCellViewByType("{cdf.master.library}" "{cdf.master.cell}" '
            '"layout" "maskLayout" "r")\n'
            'unless(master && master~>isParamCell mcpLayoutFail("owned_pcell_required"))\n'
        )
        create = f'dbCreateParamInst(cv master "{cdf.schematic_name}" {point(item.at)} '
        create += f'"R0" 1 {params})\nunless(dbClose(master) mcpLayoutFail("owned_master_close"))'
    elif isinstance(item, Via):
        via = catalog.via(item.variant)
        start = (
            f'viaDef=techFindViaDefByName(techGetTechFile(cv) "{via.definition}")\n'
            'unless(viaDef mcpLayoutFail("owned_missing_via"))\n'
        )
        create = f'dbCreateVia(cv viaDef {point(item.at)} "R0" nil)'
    else:
        layer = catalog.layer(item.layer)
        purpose = layer.label_purpose if isinstance(item, Label) else layer.purpose
        lpp = f'list("{item.layer}" "{purpose}")'
        if isinstance(item, Rect):
            box = f"list({point(item.box[:2])} {point(item.box[2:])})"
            create = f"dbCreateRect(cv {lpp} {box})"
        elif isinstance(item, Path):
            points = " ".join(map(point, item.points))
            width = _number(item.width, catalog)
            create = f'dbCreatePath(cv {lpp} list({points}) {width} "truncate")'
        else:
            height = _number(catalog.grid, catalog)
            create = f'dbCreateLabel(cv {lpp} {point(item.at)} "{item.name}" '
            create += f'"centerCenter" "R0" "roman" {height})'
    return (
        start + f"created={create}\n"
        'unless(created mcpLayoutFail("owned_create"))\n'
        f'unless(dbReplaceProp(created "mcpLayoutObjectId" "string" "{item.object_id}") '
        'mcpLayoutFail("owned_tag"))'
    )


_COLLECT = r"""
when(cv~>terminals || cv~>nets || cv~>mosaics mcpLayoutFail("owned_extra_objects"))
foreach(inst cv~>instances
  unless(inst~>master~>superMaster mcpLayoutFail("owned_unregistered_instance")))
foreach(s cv~>shapes
  when(s~>pin mcpLayoutFail("owned_unregistered_pin"))
  case(s~>objType
    ("rect"
      printf("R|%s|%s|%s" mcpLayoutId(s) s~>layerName s~>purpose)
      mcpLayoutBox(s~>bBox dbu)
      printf("\n"))
    ("label"
      unless(s~>orient=="R0" && round(s~>height*dbu)==grid
        mcpLayoutFail("owned_label_style"))
      printf("L|%s|%s|%s|%s|%d|%d\n" mcpLayoutId(s) s~>layerName s~>purpose
        s~>theLabel round(xCoord(s~>xy)*dbu) round(yCoord(s~>xy)*dbu)))
    ("path" t)
    (t mcpLayoutFail("owned_unknown_shape"))))
mcpV2Collect(cv devices)
"""


def render_owned(
    target: OwnedTarget, catalog: Catalog, layout: Layout, *, read_only: bool = False
) -> bytes:
    """No edit-in-place operation. The caller selects a new, exclusive registered target."""
    # Revalidate the whole graph even if Python callers used model_copy without validation.
    data = _Materialization.model_validate(
        _Materialization(target=target, catalog=catalog, layout=layout).model_dump()
    )
    target, catalog, layout = data.target, data.catalog, data.layout
    validate_layout(layout, catalog)
    if any(d.cdf and d.cdf.master.library == target.library for d in catalog.devices):
        raise ValueError("owned_protected_library")
    digest = owned_digest(target, catalog, layout)
    cell = f'"{target.library}" "{target.cell}" "layout"'
    rows = [
        _cdf(d, catalog).model_dump(mode="json") for d in layout.objects if isinstance(d, Device)
    ]
    table = geometry.placement_table(render, {"placements": rows})  # type: ignore[no-untyped-call]
    pairs = " ".join(
        f'list("{lpp.layer}" "{p}")'
        for lpp in catalog.layers
        for p in (lpp.purpose, lpp.label_purpose)
        if p is not None
    )
    lines = [
        render.PRELUDE + render.GEOMETRY_PRELUDE,
        f"devices={table}",
        f'mcpV2Source("{target.schematic_library}" "{target.schematic_cell}" devices)',
    ]
    if not read_only:
        lines.append(f'when(ddGetObj({cell}) mcpLayoutFail("owned_destination_exists"))')
    mode = "r" if read_only else "a"
    lines.extend(
        [
            f'cv=dbOpenCellViewByType({cell} "maskLayout" "{mode}")',
            'unless(cv mcpLayoutFail("owned_open_failed"))',
            f'mcpLayoutCheckLayerPolicy(cv "{target.technology_library}" list({pairs}))',
            f"dbu={catalog.dbu_per_um}",
            f"grid={catalog.grid}",
            "unless(cv~>DBUPerUU==dbu && "
            "abs(techGetMfgGridResolution(techGetTechFile(cv))*dbu-grid)<0.0000001 "
            'mcpLayoutFail("owned_scale"))',
        ]
    )
    if read_only:
        lines.extend([f'printf("MCP_OWNED_OPEN|{digest}\\n")', _COLLECT])
        final = "END"
    else:
        lines.append(
            "when(cv~>instances || cv~>shapes || cv~>vias || cv~>terminals || "
            'cv~>nets || cv~>mosaics mcpLayoutFail("owned_nonempty"))'
        )
        lines.extend(_create(obj, catalog) for obj in layout.objects)
        lines.append('unless(dbSave(cv) mcpLayoutFail("owned_save_failed"))')
        final = "SAVED"
    lines.extend(
        [
            'unless(dbClose(cv) mcpLayoutFail("owned_close_failed"))',
            f'printf("MCP_OWNED_{final}|{digest}\\n")',
            "exit()",
        ]
    )
    script = "\n".join(lines).encode("ascii")
    if len(script) > 1_048_576:
        raise ValueError("owned_program_limit")
    return bytes(render.execution_script(script))  # type: ignore[no-untyped-call]


def _rows(output: bytes) -> list[str]:
    if len(output) > 1_048_576 or b"\0" in output or b"MCP_LAYOUT_ERROR" in output:
        raise ValueError("owned_invalid_output")
    lines = output.decode("ascii").replace("\r\n", "\n").split("\n")
    if any("\r" in line or len(line) > 4096 for line in lines):
        raise ValueError("owned_frame_limit")
    return lines


_RECORDS = ("R|", "L|", "W|", "V|", "J|", "A|")


def validate_saved(output: bytes, target: OwnedTarget, catalog: Catalog, layout: Layout) -> None:
    digest = owned_digest(target, catalog, layout)
    prefixes = ("MCP_", "END_LAYOUT_", *_RECORDS)
    if [s for s in _rows(output) if s.startswith(prefixes)] != [f"MCP_OWNED_SAVED|{digest}"]:
        raise ValueError("owned_save_receipt")


def _row(*fields: object) -> str:
    return "|".join(map(str, fields))


def validate_reopen(output: bytes, target: OwnedTarget, catalog: Catalog, layout: Layout) -> Layout:
    """Compare the independent read frame as an unordered, exact multiset of physical rows."""
    validate_layout(layout, catalog)
    digest = owned_digest(target, catalog, layout)
    lines = _rows(output)
    markers = [s for s in lines if s.startswith(("MCP_", "END_LAYOUT_"))]
    if markers != [
        f"MCP_OWNED_OPEN|{digest}",
        "MCP_LAYOUT_GEOMETRY|2",
        "END_LAYOUT_GEOMETRY",
        f"MCP_OWNED_END|{digest}",
    ]:
        raise ValueError("owned_missing_frame")
    start, divider, end, finish = map(lines.index, markers)
    if end + 1 != finish or any(
        row.startswith(_RECORDS) for row in (*lines[:start], *lines[finish + 1 :])
    ):
        raise ValueError("owned_incomplete_frame")
    shapes: list[str] = []
    geometry_rows: list[str] = []
    params: dict[str, Decimal] = {}
    for obj in layout.objects:
        oid = obj.object_id
        if isinstance(obj, Rect):
            shapes.append(_row("R", oid, obj.layer, catalog.layer(obj.layer).purpose, *obj.box))
        elif isinstance(obj, Label):
            purpose = catalog.layer(obj.layer).label_purpose
            shapes.append(_row("L", oid, obj.layer, purpose, obj.name, *obj.at))
        elif isinstance(obj, Path):
            vertices = [n for point in obj.points for n in point]
            geometry_rows.append(
                _row(
                    "W",
                    oid,
                    obj.layer,
                    catalog.layer(obj.layer).purpose,
                    obj.width,
                    *bounds(obj, catalog),
                    *vertices,
                )
            )
        elif isinstance(obj, Via):
            geometry_rows.append(
                _row(
                    "V",
                    oid,
                    catalog.via(obj.variant).definition,
                    "R0",
                    *obj.at,
                    *bounds(obj, catalog),
                )
            )
        else:
            cdf = _cdf(obj, catalog)
            geometry_rows.append(
                _row(
                    "J",
                    oid,
                    cdf.schematic_name,
                    cdf.master.library,
                    cdf.master.cell,
                    "R0",
                    *obj.at,
                    *bounds(obj, catalog),
                )
            )
            for p in cdf.effective_cdf:
                params[_row("A", oid, p.name, p.value_type)] = Decimal(p.value)
    actual: list[str] = []
    for line in lines[divider + 1 : end]:
        if line.startswith("A|"):
            key, _, value = line.rpartition("|")
            if key not in params or value != format(float(params.pop(key)), ".15g"):
                raise ValueError("owned_unexpected_parameter")
        else:
            actual.append(line)
    if (
        params
        or sorted(lines[start + 1 : divider]) != sorted(shapes)
        or sorted(actual) != sorted(geometry_rows)
    ):
        raise ValueError("owned_reopen_difference")
    return layout
