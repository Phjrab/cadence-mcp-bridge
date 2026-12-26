"""Fixed OA programs and measured readback for the registered two-layer MOS profile.

The service admits a destination before executing the two programs in separate
processes. It compares both complete frames with the expected rows. No script,
path, master, via definition or device parameter is selected by an MCP caller.
"""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal, Inexact, localcontext

from cadence_mcp_bridge import personal_routing
from cadence_mcp_bridge.personal_geometry import (
    _INVALID,
    _box,
    _columns,
    _measured,
    _move,
    _Parameter,
    _require,
    _Target,
)
from cadence_mcp_bridge.personal_registration import Data, Refused

_MAX_ROWS = 1536
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,54}")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_#-]{0,63}")


def _target(site: Data, rev: int) -> _Target:
    entries = site["targets"]
    _require(type(entries) is list and type(rev) is int and 1 <= rev <= len(entries) <= 128)
    _require(type(site["cell"]) is str and _NAME.fullmatch(site["cell"]) is not None)
    targets = [_Target.model_validate(entry) for entry in entries]
    g = site["geometry"]
    tech = _Target(library=g["technology"], path=g["technology_path"])
    libraries = [tech, *targets]
    _require(len({entry.library for entry in libraries}) == len(libraries))
    for lib in libraries:
        _require(not any(other.path.startswith(lib.path + "/") for other in libraries))
    reference = site.get("reports", {}).get("schematic_library")
    _require(all(t.library != reference for t in targets))
    return targets[rev - 1]


def _parameters(device: Data) -> list[_Parameter]:
    params = [_Parameter.model_validate(item) for item in device["parameters"]]
    _require(len({p.name for p in params}) == len(params))
    for param in params:
        if param.kind != "string":
            _require(format(float(param.value) * 1.0e12, ".0f") == param.readback())
    return params


def _device_rows(site: Data, name: str, at: list[int]) -> list[str]:
    dev = site["schematic"]["devices"][name]
    orient = dev["orient"]
    _require(orient in ("R0", "MY"))
    bounds = _move(dev["bounds"], at, orient)
    rows = [
        _columns(
            "LY06_INSTANCE",
            name,
            site["geometry"]["technology"],
            dev["master"],
            orient,
            *at,
            *bounds,
        )
    ]
    for term in ("D", "G", "S", "B"):
        rows.append(_columns("LY06_TERM", name, term, *_move(dev["pins"][term], at, orient)))
    rows.extend(_columns("LY06_CDF", name, p.name, p.readback()) for p in _parameters(dev))
    return rows


def _via_box(g: Data, at: list[int]) -> list[int]:
    # This profile admits square, symmetric default vias only. Reject any
    # observed difference, including a larger footprint from extra shapes.
    via = g["rules"]["via"]
    _require(via["cut"] % 2 == 0)
    radius = via["cut"] // 2 + via["enclosure"]
    x, y = at
    return [x - radius, y - radius, x + radius, y + radius]


def _center(box: list[int], grid: int) -> list[int]:
    side = box[2] - box[0]
    _require(side == box[3] - box[1] and side % (2 * grid) == 0)
    return [box[0] + side // 2, box[1] + side // 2]


def _drawing(site: Data, z: Data) -> tuple[list[str], list[str], str]:
    g = site["geometry"]
    actions: list[str] = []
    rows: list[str] = []
    parameters = []

    def unit(v: int) -> str:
        with localcontext() as context:
            context.prec = 64
            context.traps[Inexact] = True
            return format(Decimal(v) / g["scale"], "f")

    def point(x: int, y: int) -> str:
        return f"list({unit(x)} {unit(y)})"

    def rect(key: str, layer: str, purpose: str, box: list[int]) -> None:
        corners = f"list({point(*box[:2])} {point(*box[2:])})"
        actions.extend(
            [
                f'fig=dbCreateRect(cv list("{layer}" "{purpose}") {corners})',
                f'pgMark(fig "{key}")',
            ]
        )
        rows.append(_columns("LY06_RECT", key, layer, purpose, *box))

    for name, dev in sorted(site["schematic"]["devices"].items()):
        at = z["devices"][name]
        args = "\n   ".join(p.literal() for p in _parameters(dev))
        parameters.append(f'list("{name}" list({args}))')
        actions.extend(
            [
                f'master=dbOpenCellViewByType("{g["technology"]}" "{dev["master"]}" '
                '"layout" "maskLayout" "r")',
                'unless(master && master~>isParamCell error("master"))',
                f'inst=dbCreateParamInst(cv master "{name}" {point(*at)} '
                f'"{dev["orient"]}" 1 list({args}))',
                'unless(inst && dbClose(master) error("placement"))',
            ]
        )
        rows.extend(_device_rows(site, name, at))

    for wire in z["wires"]:
        rect(wire["id"], wire["layer"], "drawing", wire["box"])
    for body in personal_routing.bulk_contacts(site):
        if body["box"] != body["original"]:
            rect(body["id"], body["layer"], "drawing", body["box"])
    if z["vias"]:
        actions.extend(
            [
                f'viaDef=techFindViaDefByName(file "{g["via_name"]}")',
                'unless(viaDef error("via definition"))',
            ]
        )
    for via in z["vias"]:
        key, at = via["id"], via["at"]
        actions.extend(
            [
                f'fig=dbCreateVia(cv viaDef {point(*at)} "R0" nil)',
                f'pgMark(fig "{key}")',
            ]
        )
        rows.append(_columns("LY06_VIA", key, g["via_name"], "R0", *at, *_via_box(g, at)))
    for port in z["ports"]:
        key, name, direction = port["id"], port["name"], port["direction"]
        box = port["box"]
        at = _center(box, g["rules"]["grid"])
        actions.extend(
            [
                f'net=dbCreateNet(cv "{name}")',
                f'term=dbCreateTerm(net "{name}" "{direction}")',
            ]
        )
        rect(key, "Metal2", "pin", box)
        actions.extend(
            [
                f'unless(term && dbCreatePin(net fig "{name}" term) error("pin"))',
                f'fig=dbCreateLabel(cv list("Metal2" "label") {point(*at)} "{name}" '
                f'"centerCenter" "R0" "roman" {unit(at[0] - box[0])})',
                f'pgMark(fig "label_{key}")',
            ]
        )
        rows.extend(
            [
                _columns("LY06_LABEL", "label_" + key, "Metal2", "label", name, *at),
                _columns("LY06_PIN", key, name, name, direction),
            ]
        )
    if anchor := personal_routing.ground_label(site):
        ground, x, y = anchor
        actions.extend(
            [
                f'fig=dbCreateLabel(cv list("Metal2" "label") {point(x, y)} "{ground}" '
                f'"centerCenter" "R0" "roman" {unit(x)})',
                'pgMark(fig "global_return")',
            ]
        )
        rows.append(_columns("LY06_LABEL", "global_return", "Metal2", "label", ground, x, y))
    _require(len(rows) == len(set(rows)) <= _MAX_ROWS - 2)
    return actions, sorted(rows), "list(" + "\n  ".join(parameters) + ")"


_READER = r"""
procedure(pgTag(obj)
 let((tag)
  tag=dbFindProp(obj "mcpLayoutObjectId")
  unless(tag && stringp(tag~>value) error("missing tag"))
  tag~>value))
procedure(pgBounds(box units)
 printf("|%d|%d|%d|%d\n"
  round(xCoord(car(box))*units) round(yCoord(car(box))*units)
  round(xCoord(cadr(box))*units) round(yCoord(cadr(box))*units)))
procedure(pgInstance(obj units devices)
 let((master pinTerm contact shape spec row props found value)
  master=obj~>master
  row=assoc(obj~>name devices)
  unless(row && master~>superMaster && obj~>viewName=="layout" error("unregistered instance"))
  unless(length(master~>terminals)==4 error("terminal count"))
  printf("LY06_INSTANCE|%s|%s|%s|%s|%d|%d" obj~>name obj~>libName obj~>cellName
   obj~>orient round(xCoord(obj~>xy)*units) round(yCoord(obj~>xy)*units))
  pgBounds(obj~>bBox units)
  foreach(pinTerm master~>terminals
   when(member(pinTerm~>name list("D" "G" "S" "B"))
    foreach(contact pinTerm~>pins
     foreach(shape contact~>figs
      when(shape~>layerName=="Metal1"
       unless(shape~>objType=="rect" error("unsupported contact"))
       printf("LY06_TERM|%s|%s" obj~>name pinTerm~>name)
       pgBounds(dbTransformBBox(shape~>bBox obj~>transform) units))))))
  props=master~>parameters~>value
  foreach(spec cadr(row)
   found=setof(p props equal(p~>name car(spec)))
   unless(length(found)==1 error("parameter missing"))
   value=car(found)~>value
   unless(equal(value caddr(spec)) &&
    case(cadr(spec) ("string" stringp(value)) ("int" fixp(value)) ("float" floatp(value)))
    error("parameter mismatch"))
   printf("LY06_CDF|%s|%s|" obj~>name car(spec))
   if(stringp(value)
    then printf("%s\n" value)
    else printf("%.0f\n" value*1.0e12)))))
procedure(pgRead(view units devices)
 let((obj shape via header pinTerm contact)
  unless(null(view~>mosaics) && length(view~>instances)==length(devices) &&
   length(view~>vias)<=128 && length(view~>shapes)<=576 && length(view~>terminals)<=32
   error("inventory outside profile"))
  foreach(obj view~>instances pgInstance(obj units devices))
  foreach(via view~>vias
   header=via~>viaHeader
   unless(header && !header~>overrideParams && via~>orient=="R0" error("nondefault via"))
   printf("LY06_VIA|%s|%s|%s|%d|%d" pgTag(via) header~>viaDef~>name via~>orient
    round(xCoord(via~>origin)*units) round(yCoord(via~>origin)*units))
   pgBounds(via~>bBox units))
  foreach(shape view~>shapes
   case(shape~>objType
    ("rect"
     printf("LY06_RECT|%s|%s|%s" pgTag(shape) shape~>layerName shape~>purpose)
     pgBounds(shape~>bBox units))
    ("label"
     unless(shape~>orient=="R0" && shape~>justify=="centerCenter" error("label placement"))
     printf("LY06_LABEL|%s|%s|%s|%s|%d|%d\n" pgTag(shape) shape~>layerName
       shape~>purpose shape~>theLabel round(xCoord(shape~>xy)*units)
       round(yCoord(shape~>xy)*units)))
    (t error("unexpected shape"))))
  foreach(pinTerm view~>terminals
   unless(pinTerm~>pins error("missing pin"))
   foreach(contact pinTerm~>pins
    foreach(shape contact~>figs
     printf("LY06_PIN|%s|%s|%s|%s\n" pgTag(shape) pinTerm~>name
       pinTerm~>net~>name pinTerm~>direction))))
  t))
"""


def _program(site: Data, target: _Target, params: str, actions: list[str] | None) -> bytes:
    g, cell = site["geometry"], site["cell"]
    identity = f'"{target.library}" "{cell}" "layout"'
    prologue, setup, finish = _READER, "", ""
    mode = "r"
    body = 'unless(cv~>mode=="r" error("read only"))'
    if actions is not None:
        mode = "a"
        prologue += """
procedure(pgMark(obj id)
 unless(obj && dbReplaceProp(obj "mcpLayoutObjectId" "string" id) error("tag"))
 obj)
"""
        setup = (
            f'when(ddGetObj({identity}) error("existing view"))\n'
            f'  unless(techBindTechFile(lib "{g["technology"]}") error("bind"))'
        )
        body = (
            "when(cv~>mosaics || cv~>instances || cv~>shapes || cv~>vias || "
            "cv~>nets || cv~>terminals "
            'error("nonempty view"))\n  ' + "\n  ".join(actions)
        )
        finish = 'unless(dbSave(cv) error("save"))'
    program = (
        prologue
        + rf'''
procedure(pgRun()
 let((lib tech file cv master inst net term fig viaDef)
  printf("LY06_BEGIN|1\n")
  lib=ddGetObj("{target.library}")
  tech=ddGetObj("{g["technology"]}")
  unless(lib && equal(ddGetObjReadPath(lib) "{target.path}")
   && equal(ddGetObjWritePath(lib) "{target.path}") error("destination"))
  unless(tech && equal(ddGetObjReadPath(tech) "{g["technology_path"]}") error("technology"))
  {setup}
  file=techGetTechFile(lib)
  unless(file && eq(file techGetTechFile(tech)) error("tech file"))
  cv=dbOpenCellViewByType({identity} "maskLayout" "{mode}")
  unless(cv && cv~>libName=="{target.library}" && cv~>cellName=="{cell}"
   && cv~>viewName=="layout" && cv~>DBUPerUU=={g["scale"]} error("identity"))
  {body}
  pgRead(cv {g["scale"]} {params})
  {finish}
  unless(dbClose(cv) error("close"))
  printf("LY06_END|1\n")
  t))
if(errset(pgRun() t) then exit(0) else exit(1))
'''
    )
    _require(program.count("(") == program.count(")") and len(program) <= 1 << 20)
    return program.encode("ascii")


def render(site: Data, z: Data, rev: int) -> tuple[bytes, bytes, list[str]]:
    """Generate one creation program, an independent read-only program and the inventory."""
    try:
        personal_routing.validate(site, z)
        target = _target(site, rev)
        actions, rows, params = _drawing(site, z)
        _inventory(site, rows)
        return _program(site, target, params, actions), _program(site, target, params, None), rows
    except _INVALID:
        raise Refused("personal_oa_render") from None


def _frame(stage: Data) -> list[str]:
    _require(stage["complete"] is True and stage["errors"] == [])
    rows = stage["lines"]
    _require(type(rows) is list and 2 < len(rows) <= _MAX_ROWS)
    _require(rows[0] == "LY06_BEGIN|1" and rows[-1] == "LY06_END|1")
    _require(
        all(
            type(row) is str and len(row) <= 512 and row.isascii() and row.isprintable()
            for row in rows
        )
    )
    _require(len(set(rows)) == len(rows))
    return sorted(rows[1:-1])


def _inventory(site: Data, rows: list[str]) -> Data:
    g, source = site["geometry"], site["schematic"]
    grid = g["rules"]["grid"]
    devices: list[str] = []
    contacts: dict[str, dict[str, list[int]]] = {name: {} for name in source["devices"]}
    placed: dict[str, list[int]] = {}
    wires: list[Data] = []
    vias: list[list[int]] = []
    pads: dict[str, list[int]] = {}
    supplements = {
        b["id"]: (b["layer"], b["box"])
        for b in personal_routing.bulk_contacts(site)
        if b["box"] != b["original"]
    }
    pins: dict[str, str] = {}
    labels: list[str] = []
    tags = set()
    for row in rows:
        kind, ident, *fields = row.split("|")
        if kind in ("LY06_INSTANCE", "LY06_TERM", "LY06_CDF"):
            _require(ident in contacts)
            devices.append(row)
            if kind == "LY06_INSTANCE":
                _require(ident not in placed and len(fields) == 9)
                placed[ident] = _measured(fields[3:5], grid)
                _box(_measured(fields[5:], grid))
            elif kind == "LY06_TERM":
                pin, *values = fields
                _require(pin not in contacts[ident])
                contacts[ident][pin] = _box(_measured(values, grid))
            continue
        if kind == "LY06_PIN":
            name, net, direction = fields
            _require(name == net and name not in pins and source["ports"][name] == direction)
            pins[name] = ident
            continue
        _require(ident not in tags)
        tags.add(ident)
        if kind == "LY06_LABEL":
            labels.append(row)
            continue
        _require(_ID.fullmatch(ident) is not None)
        if kind == "LY06_RECT":
            layer, purpose, *values = fields
            box = _box(_measured(values, grid))
            if ident in supplements:
                _require(purpose == "drawing" and supplements.pop(ident) == (layer, box))
            elif purpose == "drawing":
                _require(layer in ("Metal1", "Metal2"))
                wires.append({"layer": layer, "box": box})
            else:
                _require(layer == "Metal2" and purpose == "pin")
                pads[ident] = box
        elif kind == "LY06_VIA":
            definition, orient, *values = fields
            _require(definition == g["via_name"] and orient == "R0" and len(values) == 6)
            at = _measured(values[:2], grid)
            _require(_box(_measured(values[2:], grid)) == _via_box(g, at))
            vias.append(at)
        else:
            raise ValueError("unknown_record")
    _require(not supplements and set(placed) == set(contacts))
    _require(
        Counter(devices)
        == Counter(row for name, at in placed.items() for row in _device_rows(site, name, at))
    )
    _require(set(pins) == set(source["ports"]) and len(pins) == len(pads))
    _require(set(pins.values()) == set(pads))
    _require(0 < len(wires) <= 512 and len(vias) <= 128)
    _require(len({(w["layer"], *w["box"]) for w in wires}) == len(wires))
    _require(len(set(map(tuple, vias))) == len(vias))
    ports: Data = {}
    expected = []
    if anchor := personal_routing.ground_label(site):
        ground, x, y = anchor
        _require(
            any(
                w["layer"] == "Metal2"
                and w["box"][0] < x < w["box"][2]
                and w["box"][1] < y < w["box"][3]
                for w in wires
            )
        )
        expected.append(_columns("LY06_LABEL", "global_return", "Metal2", "label", ground, x, y))
    for name, key in pins.items():
        box = pads[key]
        center = _center(box, grid)
        expected.append(_columns("LY06_LABEL", "label_" + key, "Metal2", "label", name, *center))
        ports[name] = {"layer": "Metal2", "box": box}
    _require(Counter(labels) == Counter(expected))
    return {
        "wires": sorted(wires, key=lambda w: (w["layer"], w["box"])),
        "vias": sorted(vias),
        "device_contacts": contacts,
        "ports": ports,
    }


def observe(site: Data, guest: Data) -> Data:
    """Compare both inventories and project measured shapes, including open wires.

    The service matches these frames to a specific plan separately. Enclosure,
    connectivity and other electrical checks belong to the physical audit.
    """
    try:
        personal_routing.validate_site(site)
        _require(guest["state"] == "complete" and guest["stable"] is True)
        _require(guest["previous_preserved"] is True and guest["separate_reopen"] is True)
        rows = _frame(guest["reopen-clean"])
        _require(rows == _frame(guest["create-clean"]))
        return _inventory(site, rows)
    except _INVALID:
        raise Refused("personal_oa_observation") from None
