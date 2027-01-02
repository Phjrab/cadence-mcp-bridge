"""Fixed, operator-only OA creation and independent readback programs.

The operator holds an exclusive, newly reserved target library for the whole
operation, verifies real filesystem identities, and measures source, master and
saved file hashes separately. The programs only attest object inventories.
They never open a master for editing or bind a library to a new technology.

drawing_oa registers technology, libraries (read-only name to path), layers
(logical to physical, fixed drawing/pin/label purposes), and variants. Each
variant identifies library, cell, terminal purpose, and every typed parameter.
A plain child additionally carries the independently qualified layout digest.
"""

from __future__ import annotations

import re
from decimal import Decimal, Inexact, localcontext
from itertools import combinations
from typing import Any, Self

from pydantic import model_validator

from . import personal_draw
from .personal_draw_data import _box, enclosure_layers, transform
from .personal_geometry import _Parameter, _Target
from .personal_registration import Data, Refused, require, sha

_INVALID = "draw_oa_registration"
_LIMIT = 1 << 20


def _name(value: object) -> str:
    if type(value) is not str or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,63}", value):
        raise Refused(_INVALID)
    return value


def _keys(record: Data, expected: set[str]) -> None:
    require(type(record) is dict and record.keys() == expected, _INVALID)


def _target(site: Data, rev: int) -> tuple[_Target, list[_Target]]:
    personal_draw.check_registration(site)
    oa, bound, spec = site["drawing_oa"], site["drawing_bindings"], site["drawing"]
    _keys(oa, {"libraries", "technology", "variants", "layers"})
    _keys(oa["variants"], set(bound["variants"]))
    needed = set(spec["layers"]) | {v["cut_layer"] for v in spec["vias"].values()}
    masks = enclosure_layers(spec)
    needed.update(masks)
    _keys(oa["layers"], needed)
    require(len({_name(v) for v in oa["layers"].values()}) == len(needed), _INVALID)
    if masks:
        physical = [v.casefold() for v in oa["layers"].values()]
        require(all(physical.count(oa["layers"][k].casefold()) == 1 for k in masks), _INVALID)
    _name(site["cell"])
    source, tech = _name(bound["source_library"]), _name(oa["technology"])
    names = {source, tech} | {_name(m["library"]) for m in oa["variants"].values()}
    _keys(oa["libraries"], names)
    require(source != tech and oa["libraries"][source] == bound["source_path"], _INVALID)
    libraries = [_Target(library=n, path=oa["libraries"][n]) for n in sorted(names)]
    targets = site["targets"]
    require(
        type(targets) is list and type(rev) is int and 1 <= rev <= len(targets) <= 128, _INVALID
    )
    copies = [_Target.model_validate(row) for row in targets]
    for entry in copies:
        _name(entry.library)
    for a, b in combinations(libraries + copies, 2):
        require(
            a.library != b.library
            and a.path != b.path
            and not a.path.startswith(b.path + "/")
            and not b.path.startswith(a.path + "/"),
            "draw_oa_alias",
        )
    return copies[rev - 1], libraries


class _MeasuredParameter(_Parameter):
    """A measured master can expose empty defaults and binary64 values."""

    def round_trip_literal(self) -> str | None:
        """Accept a native 17-digit observation when the legacy format cannot retain it."""
        if self.kind != "float" or not isinstance(self.value, str):
            return None
        token = self.value
        if not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,20})?(?:e[+-][0-9]{2})?", token):
            return None
        value = float(token)
        if token != format(value, ".17g") or abs(value * 1.0e12) >= 2**52:
            return None
        # Keep the established literal and integer receipt for ordinary decimals.
        scaled = Decimal(token) * 10**12
        if (
            "." in token
            and "e" not in token
            and Decimal(str(value)) == Decimal(token)
            and scaled == scaled.to_integral_value()
            and format(value * 1.0e12, ".0f") == str(round(scaled))
        ):
            return None
        plain = format(Decimal(repr(value)), "f")
        if "." not in plain:
            plain += ".0"
        require(len(plain) <= 64 and format(float(plain), ".17g") == token, "draw_oa_precision")
        return plain

    @model_validator(mode="after")
    def typed(self) -> Self:
        if (self.kind == "string" and self.value == "") or self.round_trip_literal() is not None:
            return self
        _Parameter.model_validate(self.model_dump())
        return self

    def literal(self) -> str:
        literal = self.round_trip_literal()
        if literal is None:
            return super().literal()
        return f'list("{self.name}" "float" {literal})'

    def readback(self) -> str:
        if self.round_trip_literal() is not None:
            return f"g{self.value}"
        return super().readback()


def _native_float(p: _Parameter) -> bool:
    return isinstance(p, _MeasuredParameter) and p.round_trip_literal() is not None


def _parameters(master: Data, bound: Data) -> list[_Parameter]:
    kind = bound["kind"]
    fields = {"library", "cell", "purpose", "parameters"}
    if kind == "primitive":
        fields.update({"instance_properties", "nonrouting_pins"}.intersection(master))
    if kind == "child":
        fields.add("layout_sha256")
        fields.update({"measured_box"}.intersection(master))
        require(master["layout_sha256"] == bound["layout_sha256"], "draw_oa_child")
    _keys(master, fields)
    require(master["purpose"] in ("pin", "drawing"), _INVALID)
    data = master["parameters"]
    require(
        type(data) is list and len(data) <= 64 and bool(data) == (kind == "primitive"), _INVALID
    )
    model = _MeasuredParameter if "instance_properties" in master else _Parameter
    params = sorted((model.model_validate(p) for p in data), key=lambda p: p.name)
    require(len({_name(p.name) for p in params}) == len(params), _INVALID)
    for p in params:
        if p.kind == "float" and not _native_float(p):
            scaled = Decimal(p.value) * 10**12
            require(
                scaled == scaled.to_integral_value()
                and abs(scaled) < 2**52
                and format(float(p.value) * 1.0e12, ".0f") == p.readback(),
                "draw_oa_precision",
            )
    entries = [p.model_dump() for p in params]
    digest = sha(entries)
    if "instance_properties" in master:
        names = master["instance_properties"]
        require(type(names) is list and len(names) <= len(params), _INVALID)
        selected = {_name(n) for n in names}
        require(len(selected) == len(names) and selected <= {p.name for p in params}, _INVALID)
        digest = sha(dict(parameters=entries, instance_properties=sorted(selected)))
    require(digest == bound["parameters_sha256"], "draw_oa_parameters")
    return params


def _contacts(master: Data, layers: Data, device: Data, grid: int) -> list[list[Any]]:
    purpose = master["purpose"]
    contacts = personal_draw.access_faces(device, layers, purpose)
    # An extra physical face may attest an existing terminal. It can never
    # remove routable geometry, expose a cut or introduce a new terminal.
    extras = master.get("nonrouting_pins", [])
    require(type(extras) is list and len(extras) <= 256, _INVALID)
    names = {p["terminal"] for p in device["access"]}
    reserved = {name.casefold() for name in layers.values()}
    for p in extras:
        _keys(p, {"terminal", "layer", "box"})
        layer, terminal = _name(p["layer"]), _name(p["terminal"])
        require(terminal in names and layer.casefold() not in reserved, _INVALID)
        contacts.append([terminal, layer, purpose, *_box(p["box"], grid, device["box"])])
    require(len(set(map(tuple, contacts))) == len(contacts), _INVALID)
    return sorted(contacts)


def _row(*items: object) -> str:
    return "|".join(map(str, items))


def _instance(site: Data, pose: Data, scale: int) -> tuple[list[str], str, Data, list[str]]:
    oa = site["drawing_oa"]
    name, at, orient = pose["id"], pose["at"], pose["orientation"]
    device = site["drawing"]["instances"][name]
    variant = device["variant"]
    master = oa["variants"][variant]
    bound = site["drawing_bindings"]["variants"][variant]
    library, cell = _name(master["library"]), _name(master["cell"])
    require((library, cell) != (site["reports"]["schematic_library"], site["cell"]), _INVALID)
    require((device["role"] in ("dummy", "guard")) == (bound["kind"] == "macro"), _INVALID)
    params = _parameters(master, bound)
    contacts = _contacts(master, oa["layers"], device, site["drawing"]["grid"])
    overrides = [p for p in params if p.name in master.get("instance_properties", [])]
    outline = personal_draw.check_master_geometry(
        device, master, bound, scale, contacts, site["drawing"]["grid"]
    )
    rows = [
        _row("DOA_I", name, library, cell, orient, *at, *transform(outline, at, orient)),
        *(
            _row("DOA_T", name, term, layer, purpose, *transform(box, at, orient))
            for term, layer, purpose, *box in contacts
        ),
        *(
            _row(tag, name, p.name, p.kind, p.readback() if p.kind == "float" else p.value)
            for tag, inventory in [("DOA_P", params), ("DOA_O", overrides)]
            for p in inventory
        ),
    ]

    def literals(items: list[_Parameter]) -> str:
        return "list(" + " ".join(p.literal() for p in items) + ")"

    native = [p.name for p in params if _native_float(p)]
    return rows, f"list({literals(params)} {literals(overrides)})", master, native


def _drawing(
    site: Data, inventory: Data, scale: int, target: _Target
) -> tuple[list[str], list[str], list[str]]:
    layers, spec = site["drawing_oa"]["layers"], site["drawing"]
    rows = [_row("DOA_V", target.library, site["cell"], scale)]
    checks: list[str] = []
    actions: list[str] = []

    def unit(n: int) -> str:
        with localcontext() as ctx:
            ctx.prec = 48
            ctx.traps[Inexact] = True
            return format(Decimal(n) / scale, "f")

    def point(x: int, y: int) -> str:
        return f"list({unit(x)} {unit(y)})"

    def rect(tag: str, layer: str, purpose: str, net: str, box: list[int]) -> None:
        corners = f"list({point(*box[:2])} {point(*box[2:])})"
        actions.extend(
            [
                f'net=nets["{net}"]',
                f'fig=dbCreateRect(cv list("{layer}" "{purpose}") {corners})',
                f'doaTag(fig "{tag}")',
            ]
        )
        rows.append(_row("DOA_R", tag, layer, purpose, net, *box))

    for net in sorted(spec["nets"]):
        actions.append(f'unless(nets["{net}"]=dbCreateNet(cv "{net}") error("net"))')
        rows.append(_row("DOA_N", net))
    for pose in inventory["instances"]:
        measured, params, master, native = _instance(site, pose, scale)
        rows.extend(measured)
        require(len(rows) <= 16384, "draw_oa_size")
        key = pose["id"]
        checks.append(f'devices["{key}"]={params}')
        checks.extend(f'pending["g17|{key}|{param}"]=t' for param in native)
        args = f'cv master "{key}" {point(*pose["at"])} "{pose["orientation"]}" 1'
        actions.extend(
            [
                f'master=dbOpenCellViewByType("{master["library"]}" "{master["cell"]}" '
                '"layout" "maskLayout" "r")',
                f'unless(master && master~>mode=="r" && master~>libName=="{master["library"]}" '
                f'&& master~>cellName=="{master["cell"]}" && master~>viewName=="layout" '
                'error("master"))',
            ]
        )
        if master["parameters"]:
            actions.extend(
                [
                    'unless(master~>isParamCell error("PCell"))',
                    f'inst=dbCreateParamInst({args} car(devices["{key}"]))',
                ]
            )
        else:
            actions.extend(
                [
                    'when(master~>isParamCell || master~>superMaster error("plain master"))',
                    f"inst=dbCreateInst({args})",
                ]
            )
        if "layout_sha256" in master:
            checks.append(f'pending["child|{key}"]=t')
            links = personal_draw.child_connections(spec["instances"][key])
            for term, parent_net in sorted(links.items()):
                rows.append(_row("DOA_C", key, term, parent_net))
                actions.append(f'doaAttach(inst "{term}" nets["{parent_net}"])')
        actions.append('unless(inst && dbClose(master) error("instance"))')
    for r in inventory["rectangles"]:
        rect("r_" + r["id"], layers[r["layer"]], "drawing", r["net"], r["box"])
        actions.append('unless(dbAddFigToNet(fig net) error("wire net"))')
    for p in inventory["pins"]:
        key, layer, net = p["id"], layers[p["layer"]], p["net"]
        direction, box = spec["pins"][key]["direction"], p["box"]
        w, h = box[2] - box[0], box[3] - box[1]
        require(w % 2 == h % 2 == 0, "draw_oa_pin_center")
        x, y, height = box[0] + w // 2, box[1] + h // 2, min(w, h) // 2
        rect("p_" + key, layer, "pin", net, box)
        actions.extend(
            [
                f'term=dbCreateTerm(net "{key}" "{direction}")',
                f'unless(term && dbCreatePin(net fig "{key}" term) error("pin"))',
                f'fig=dbCreateLabel(cv list("{layer}" "label") {point(x, y)} "{net}" '
                f'"centerCenter" "R0" "roman" {unit(height)})',
                f'doaTag(fig "l_{key}")',
            ]
        )
        rows.extend(
            [
                _row("DOA_PIN", "p_" + key, key, net, direction),
                _row("DOA_L", "l_" + key, layer, "label", net, x, y, height),
            ]
        )
    require(0 < len(rows) == len(set(rows)) <= 16384, "draw_oa_inventory")
    require(sum(map(len, rows)) <= _LIMIT, "draw_oa_size")
    return actions, checks, sorted(rows)


# Records are consumed before printing. Unknown, duplicate and missing objects
# abort the transaction before dbSave and independently fail a read-only run.
_READER = r"""
procedure(doaEmit(pending line)
 unless(pending[line] error("unexpected object"))
 pending[line]=nil
 pending['remaining]=pending['remaining]-1
 printf("%s\n" line))
procedure(doaId(fig)
 let((tag)
  tag=dbFindProp(fig "mcpLayoutObjectId")
  unless(tag && stringp(tag~>value) error("missing tag"))
  tag~>value))
procedure(doaDbu(value units)
 let((scaled dbu)
  scaled=value*units
  unless(abs(scaled)<=100000001 error("coordinate range"))
  dbu=round(scaled)
  unless(abs(scaled-dbu)<0.000001 error("fractional database unit"))
  dbu))
procedure(doaBox(box units)
 sprintf(nil "%d|%d|%d|%d" doaDbu(xCoord(car(box)) units) doaDbu(yCoord(car(box)) units)
  doaDbu(xCoord(cadr(box)) units) doaDbu(yCoord(cadr(box)) units)))
procedure(doaParameters(obj params props tag pending)
 let((expected found value text)
  unless(length(props)==length(params) error("parameter count"))
  foreach(expected params
   found=setof(p props equal(p~>name car(expected)))
   unless(length(found)==1 error("missing parameter"))
   when(tag=="DOA_O" && !equal(car(found)~>valueType cadr(expected)) error("property type"))
   value=car(found)~>value
   unless(equal(value caddr(expected)) error("parameter mismatch"))
   text=case(cadr(expected)
    ("int" when(fixp(value) sprintf(nil "%d" value)))
    ("float" when(floatp(value)
      if(pending[sprintf(nil "g17|%s|%s" obj~>name car(expected))]
       then sprintf(nil "g%.17g" value)
       else sprintf(nil "%.0f" value*1.0e12))))
    ("string" when(stringp(value) value)))
   unless(text error("parameter type"))
   doaEmit(pending sprintf(nil "%s|%s|%s|%s|%s"
    tag obj~>name car(found)~>name cadr(expected) text)))))
procedure(doaReadChild(cv obj pending)
 let((master link term net)
  master=obj~>master
  unless(length(obj~>instTerms)==length(master~>terminals) error("child terminal count"))
  foreach(link obj~>instTerms
   term=link~>term
   net=link~>net
   unless(term && net && eq(dbFindTermByName(master term~>name) term)
    && eq(dbFindNetByName(cv net~>name) net) error("child connection"))
   doaEmit(pending sprintf(nil "DOA_C|%s|%s|%s" obj~>name term~>name net~>name)))))
procedure(doaInstance(obj units devices pending)
 let((master entry params props terminal pin fig)
  master=obj~>master
  entry=devices[obj~>name]
  unless(entry && master && obj~>viewName=="layout" && master~>viewName=="layout"
   && obj~>libName==master~>libName && obj~>cellName==master~>cellName
   && master~>DBUPerUU==units error("instance identity"))
  params=car(entry)
  if(params then
   unless(master~>superMaster && master~>superMaster~>libName==master~>libName
    && master~>superMaster~>cellName==master~>cellName
    && master~>superMaster~>viewName=="layout" error("missing submaster"))
   props=master~>parameters~>value
  else
   when(master~>superMaster || master~>isParamCell || master~>parameters error("plain master")))
  doaEmit(pending sprintf(nil "DOA_I|%s|%s|%s|%s|%d|%d|%s"
   obj~>name master~>libName master~>cellName obj~>orient
   doaDbu(xCoord(obj~>xy) units) doaDbu(yCoord(obj~>xy) units) doaBox(obj~>bBox units)))
  doaParameters(obj params props "DOA_P" pending)
  doaParameters(obj cadr(entry) obj~>prop "DOA_O" pending)
  foreach(terminal master~>terminals
   unless(terminal~>pins error("terminal without pins"))
   foreach(pin terminal~>pins
    unless(pin~>figs error("pin without figures"))
    foreach(fig pin~>figs
     unless(fig~>objType=="rect" error("terminal geometry"))
     doaEmit(pending sprintf(nil "DOA_T|%s|%s|%s|%s|%s"
      obj~>name terminal~>name fig~>layerName fig~>purpose
      doaBox(dbTransformBBox(fig~>bBox obj~>transform) units))))))))
procedure(doaRead(cv units devices pending)
 let((obj net fig terminal pin)
  unless(cv~>DBUPerUU==units error("layout scale"))
  doaEmit(pending sprintf(nil "DOA_V|%s|%s|%d" cv~>libName cv~>cellName units))
  when(cv~>mosaics || cv~>vias || cv~>figGroups || cv~>groups || cv~>markers
   error("unsupported object"))
  foreach(obj cv~>instances
   doaInstance(obj units devices pending)
   when(pending[sprintf(nil "child|%s" obj~>name)] doaReadChild(cv obj pending)))
  foreach(net cv~>nets doaEmit(pending sprintf(nil "DOA_N|%s" net~>name)))
  foreach(fig cv~>shapes
   case(fig~>objType
    ("rect"
     doaEmit(pending sprintf(nil "DOA_R|%s|%s|%s|%s|%s"
      doaId(fig) fig~>layerName fig~>purpose fig~>net~>name doaBox(fig~>bBox units))))
    ("label"
     unless(fig~>orient=="R0" && fig~>justify=="centerCenter" && fig~>font=="roman"
      error("label"))
     doaEmit(pending sprintf(nil "DOA_L|%s|%s|%s|%s|%d|%d|%d"
      doaId(fig) fig~>layerName fig~>purpose fig~>theLabel
      doaDbu(xCoord(fig~>xy) units) doaDbu(yCoord(fig~>xy) units) doaDbu(fig~>height units))))
    (t error("unknown shape"))))
  foreach(terminal cv~>terminals
   unless(length(terminal~>pins)==1 error("pin count"))
   pin=car(terminal~>pins)
   unless(length(pin~>figs)==1 && pin~>name==terminal~>name error("pin identity"))
   fig=car(pin~>figs)
   unless(fig~>objType=="rect" && eq(fig~>net terminal~>net) error("pin attachment"))
   doaEmit(pending sprintf(nil "DOA_PIN|%s|%s|%s|%s"
    doaId(fig) terminal~>name terminal~>net~>name terminal~>direction)))
  unless(pending['remaining]==0 error("missing object"))))
"""

_MARK = """
procedure(doaTag(fig tag)
 unless(fig && dbReplaceProp(fig "mcpLayoutObjectId" "string" tag) error("tag")))
"""


_ATTACH = r"""
procedure(doaAttach(inst terminal net)
 let((term link)
  unless(inst && net error("child target"))
  term=dbFindTermByName(inst~>master terminal)
  unless(term && !setof(it inst~>instTerms eq(it~>term term)) error("child terminal"))
  link=dbCreateConn(net inst term)
  unless(link && eq(link~>term term) && eq(link~>net net)
   && memq(link inst~>instTerms) error("child connection"))))
"""


def _version(rows: list[str]) -> int:
    return 2 if any(line.startswith("DOA_C|") for line in rows) else 1


def _program(
    target: _Target,
    libraries: list[_Target],
    tech: str,
    cell: str,
    scale: int,
    rows: list[str],
    checks: list[str],
    actions: list[str] | None,
) -> bytes:
    identity = f'"{target.library}" "{cell}" "layout"'
    setup = []
    for entry in libraries:
        setup.extend(
            [
                f'ref=ddGetObj("{entry.library}")',
                f'unless(ref && equal(ddGetObjReadPath(ref) "{entry.path}") error("reference"))',
            ]
        )
    setup.extend(
        [
            f'lib=ddGetObj("{target.library}")',
            f'unless(lib && equal(ddGetObjReadPath(lib) "{target.path}")',
            f' && equal(ddGetObjWritePath(lib) "{target.path}") error("destination"))',
            f'ref=ddGetObj("{tech}")',
            "unless(techGetTechFile(ref) && eq(techGetTechFile(ref) techGetTechFile(lib))",
            ' error("unbound technology"))',
            *checks,
            *[f'pending["{line}"]=t' for line in rows],
        ]
    )
    mode = "r"
    body = ['unless(cv~>mode=="r" error("read only"))']
    finish = ""
    if actions is not None:
        # The operator must retain an exclusive reservation across this
        # absence check and the append-mode open. Never select truncate mode.
        mode = "a"
        setup.append(f'when(ddGetObj({identity}) error("existing view"))')
        body = [
            'unless(cv~>mode=="a" error("append mode"))',
            "when(cv~>instances || cv~>mosaics || cv~>shapes || cv~>vias || "
            "cv~>nets || cv~>terminals || cv~>figGroups || cv~>groups || cv~>markers "
            'error("nonempty view"))',
            *actions,
        ]
        finish = 'unless(dbSave(cv) error("save"))'
    else:
        setup.append(f'unless(ddGetObj({identity}) error("missing view"))')
    version = _version(rows)
    program = (
        _READER
        + (_MARK if actions is not None else "")
        + (_ATTACH if actions is not None and version == 2 else "")
        + rf"""
procedure(doaRun()
 let((lib ref cv master inst net term fig devices pending nets)
  printf("DOA_BEGIN|{version}|{"create" if actions is not None else "reopen"}\n")
  devices=makeTable('devices nil)
  pending=makeTable('pending nil)
  nets=makeTable('nets nil)
  pending['remaining]={len(rows)}
  {"\n  ".join(setup)}
  cv=dbOpenCellViewByType({identity} "maskLayout" "{mode}")
  unless(cv && cv~>libName=="{target.library}" && cv~>cellName=="{cell}"
   && cv~>viewName=="layout" && cv~>DBUPerUU=={scale} error("identity"))
  {"\n  ".join(body)}
  doaRead(cv {scale} devices pending)
  {finish}
  unless(dbClose(cv) error("close"))
  printf("DOA_END|{version}\n")
  t))
if(errset(doaRun() t) then exit(0) else exit(1))
"""
    )
    require(len(program) <= _LIMIT and program.count("(") == program.count(")"), "draw_oa_program")
    return program.encode("ascii")


def render(site: Data, plan: Data, rev: int) -> tuple[bytes, bytes, list[str]]:
    """Compile locally and return create, read-only reopen and sorted expected records."""
    try:
        inventory = personal_draw.validate_geometry(site, plan)["inventory"]
        target, libraries = _target(site, rev)
        scale = site["geometry"]["scale"]
        require(type(scale) is int and 0 < scale <= 10**9, _INVALID)
        actions, checks, rows = _drawing(site, inventory, scale, target)
        require(all(re.fullmatch(r"[a-zA-Z0-9_#.+|\-]{1,512}", row) for row in rows), _INVALID)
        tech, cell = site["drawing_oa"]["technology"], site["cell"]
        return (
            _program(target, libraries, tech, cell, scale, rows, checks, actions),
            _program(target, libraries, tech, cell, scale, rows, checks, None),
            rows,
        )
    except Refused:
        raise
    except (KeyError, IndexError, AttributeError, TypeError, ArithmeticError, ValueError):
        raise Refused(_INVALID) from None


def check_frames(expected: list[str], saved: Data, reopened: Data) -> None:
    """Compare the two captured inventories with render's records, without issuing custody."""
    code = "draw_oa_observation"
    require(0 < len(expected) == len(set(expected)) <= 16384, code)
    version = _version(expected)
    for phase, frame in (("create", saved), ("reopen", reopened)):
        require(
            type(frame) is dict and frame.get("complete") is True and frame.get("errors") == [],
            code,
        )
        lines = frame.get("lines")
        require(
            type(lines) is list
            and len(lines) == len(expected) + 2
            and lines[0] == f"DOA_BEGIN|{version}|{phase}"
            and lines[-1] == f"DOA_END|{version}"
            and all(type(s) is str and len(s) <= 512 for s in lines)
            and sorted(lines[1:-1]) == expected,
            code,
        )
