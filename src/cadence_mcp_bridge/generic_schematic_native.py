"""Compile the native writer and detached reader from one information-preserving declaration."""

from __future__ import annotations

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase

from cadence_mcp_bridge import m2_inverter
from cadence_mcp_bridge._generic_schematic_skill import COMMON, NUMERIC, READ, WRITE
from cadence_mcp_bridge._readable_wire_skill import ANNOTATIONS, PRELUDE
from cadence_mcp_bridge.generic_schematic_display import native_geometry, prepare_sheet
from cadence_mcp_bridge.generic_schematic_glyph import GLYPH, differential_segments
from cadence_mcp_bridge.generic_schematic_master import ExternalMaster
from cadence_mcp_bridge.operator_locations import DesignLocation
from cadence_mcp_bridge.research_circuit import (
    Child,
    Circuit,
    Instance,
    Mos,
    VoltageSource,
    passive_mapping,
)


def il(value: object) -> str:
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    if isinstance(value, (tuple, list)):
        return "list(" + " ".join(il(x) for x in value) + ")"
    if value is None:
        return "nil"
    return format(value, ".12g")


def ident(i: Instance, location: DesignLocation) -> tuple[str, str, dict[str, str]]:
    if isinstance(i, Child):
        return location.design_library, i.circuit, {}
    if isinstance(i, Mos):
        g = i.geometry
        o = g.generation_observation
        if not o or i.spectre is None:
            raise ValueError("missing qualified MOS geometry")
        return (
            i.master.library,
            i.master.cell,
            dict(
                w=eng(g.w.metres()),
                fw=eng(g.fw.metres()),
                l=eng(g.length.metres()),
                m=str(g.multiplier),
                fingers=str(g.fingers),
                model=i.spectre.model,
                **o.junctions.model_dump(by_alias=True),
            ),
        )
    if isinstance(i, VoltageSource):
        if i.dc_variable or i.dc_v is None:
            raise ValueError("only numeric source bias accepted by this operator profile")
        q = {"vdc": eng(i.dc_v)}
        if Decimal(i.ac_magnitude_v):
            q["acm"] = eng(i.ac_magnitude_v)
        if Decimal(i.ac_phase_deg):
            q["acp"] = eng(i.ac_phase_deg)
        if i.pulse:
            s = i.pulse
            q.update(
                {
                    k: eng(v)
                    for k, v in dict(
                        v1=s.low_v,
                        v2=s.high_v,
                        td=s.delay_s,
                        tr=s.rise_s,
                        tf=s.fall_s,
                        pw=s.width_s,
                        per=s.period_s,
                    ).items()
                }
            )
        return "analogLib", "vpulse" if i.pulse else "vdc", q
    c, _, key, _, _, value = passive_mapping(i)
    return "analogLib", c, {key: eng(value)}


def eng(v: str | Decimal) -> str:
    d = Decimal(v)
    if not d:
        return "0"
    scales = {-15: "f", -12: "p", -9: "n", -6: "u", -3: "m", 0: "", 3: "k", 6: "M"}
    e = min(6, max(-15, (d.copy_abs().adjusted() // 3) * 3))
    return format(d.scaleb(-e).normalize(), "f") + scales[e]


def compile_native(
    case: GenericSchematicCase, stage: str, op: str, *, location: DesignLocation
) -> tuple[bytes, str]:
    return compile_native_cells(case.definition.circuits, stage, op, location=location)


def compile_native_cells(
    cells: Sequence[Circuit],
    stage: str,
    op: str,
    *,
    location: DesignLocation,
    external_masters: Sequence[ExternalMaster] = (),
) -> tuple[bytes, str]:
    from uuid import UUID

    from cadence_mcp_bridge.generic_schematic_master import EXTERNAL_CHECK

    if stage not in ("save", "reopen") or str(UUID(op)) != op:
        raise ValueError("invalid native stage or operation identity")
    ordered = {}
    remain = {c.name: c for c in cells}
    attached = {m.cell: m for m in external_masters}
    external_checks = {}
    if not remain or len(remain) != len(cells) or len(attached) != len(external_masters):
        raise ValueError("duplicate or empty native cell set")
    required = {i.circuit for c in cells for i in c.instances if i.kind == "child"} - remain.keys()
    if required != attached.keys():
        raise ValueError("expected exactly the external child-master scope")
    for c in cells:
        for inst in c.instances:
            if inst.kind == "child" and inst.circuit in attached:
                m = attached[inst.circuit]
                prof = c.readability
                if not prof or m.frame not in prof.symbols:
                    raise ValueError("display and external master frame differ")
                external_checks[m.cell] = m.skill_check(prof.style.grid)
    while remain:
        available = [
            c
            for c in remain.values()
            if all(
                i.circuit in ordered or i.circuit in attached
                for i in c.instances
                if i.kind == "child"
            )
        ]
        if not available:
            raise ValueError("recursive master dependency")
        for c in available:
            ordered[c.name] = c
            del remain[c.name]
    save = stage == "save"
    marker = ("GENERIC_OA_SAVED|" if save else "GENERIC_OA_REOPENED|") + op
    glyphs = {
        c.name: differential_segments(c.symbol) for c in cells if c.symbol and c.symbol.differential
    }
    stage_source = WRITE if save else READ
    if glyphs:
        stage_source = stage_source.replace("sy grid height", "sy grid height glyph")
        stage_source = stage_source.replace(
            'm2Require(dbCreateRect(cv list("device" "drawing") sy))',
            "if(glyph then foreach(edge glyph m2Require("
            'dbCreateLine(cv list("device" "drawing") edge))) '
            'else m2Require(dbCreateRect(cv list("device" "drawing") sy)))',
        ).replace(
            'list(0 0) name "centerCenter"',
            'list(0 0) if(glyph then "OTA" else name) "centerCenter"',
        )
        stage_source = stage_source.replace(
            "pbSymbolCheck(cv ports)", "pbSymbolCheck(cv ports) when(glyph gsGlyphCheck(cv glyph))"
        )

    # Substitute only fixed trusted forms before including any caller data.
    def bind(form: str) -> str:
        return form.replace('"@DESIGN_LIBRARY@"', il(location.design_library)).replace(
            '"@DESIGN_PATH@"', il(location.library_path)
        )

    body = [
        m2_inverter._PRELUDE,
        PRELUDE,
        ANNOTATIONS,
        NUMERIC,
        bind(COMMON),
        *([GLYPH] if glyphs else []),
        bind(stage_source),
        *([bind(EXTERNAL_CHECK)] if attached else []),
        "procedure(gsMain() let((out) pbLibrary() ptNumericProof()",
        *(external_checks[name] for name in sorted(external_checks)),
    ]
    if not save:
        body.append(
            'out=m2Require(outfile("reopened.txt")) fprintf(out "GENERIC_READBACK|' + op + '\\n")'
        )
    for c in ordered.values():
        sheet = prepare_sheet(c)
        shape = native_geometry(sheet)
        c = sheet.cell
        rows = []
        for i in c.instances:
            lib, master, params = ident(i, location)
            pt = i.placement.origin
            rows.append(
                [
                    i.name,
                    master,
                    [float(pt.x), float(pt.y)],
                    i.placement.orientation,
                    list(map(list, params.items())),
                    shape["contacts"][i.name],
                    lib,
                ]
            )
        if any(p.name != p.net for p in c.ports):
            raise ValueError("port/net aliases require explicit net attachment")
        assert c.readability is not None
        args = [
            c.name,
            rows,
            shape["ports"],
            shape["edges"],
            shape["spans"],
            shape["dots"],
            shape["notes"],
            shape["symbol_box"],
            float(c.readability.style.grid),
            float(Decimal(c.readability.style.grid) * c.readability.style.text_height),
        ]
        body.append(
            ("pbSave(" if save else "pbRead(")
            + " ".join(map(il, args))
            + (" " + il(glyphs.get(c.name)) if glyphs else "")
            + ("" if save else " out")
            + ")"
        )
    if not save:
        body.append('fprintf(out "COMPLETE\\n") m2Require(close(out))')
    owned = il(list(ordered))
    body.append('printf("' + marker + '\\n") drain(poport) t))')
    body.append(
        "procedure(gsDiscard() let((views) pbLibrary() views=setof(v dbGetOpenCellViews() "
        "v~>libName=="
        + il(location.design_library)
        + " && member(v~>cellName "
        + owned
        + ') && member(v~>viewName list("schematic" "symbol")) && v~>mode!="r") '
        "foreach(v views dbPurge(v)) t))"
    )
    body += [
        "let((rs) rs=errset(gsMain() t) if(and(rs car(rs)) then exit(0) else gsDiscard() exit(2)))"
    ]
    return ("\n".join(body) + "\n").encode("ascii"), marker
