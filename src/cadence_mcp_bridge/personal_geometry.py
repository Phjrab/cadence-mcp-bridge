"""Single-layer complementary switch geometry for a privately registered site.

The public inputs here are host-side Python objects, never a command surface.
The operator supplies measured master geometry and fixed data. No file I/O,
process, external template, path lookup or private code is involved.
"""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from itertools import combinations
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, Field, model_validator

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import DBU, ZERO_DIGEST, PositiveDBU
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, VariableModel

type _Data = dict[str, Any]
type _Point = Annotated[list[DBU], Field(min_length=2, max_length=2)]
type _Pair = Annotated[list[BindingName], Field(min_length=2, max_length=2)]
type _Tag = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,54}$")]
_INVALID = (TypeError, KeyError, ValueError, IndexError, ArithmeticError, AttributeError)


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("personal_geometry_invalid")


def _box(values: list[int]) -> list[int]:
    _require(len(values) == 4 and values[0] < values[2] and values[1] < values[3])
    return values


type _Box = Annotated[list[DBU], Field(min_length=4, max_length=4), AfterValidator(_box)]


class _Parameter(VariableModel):
    name: BindingName
    kind: Literal["int", "float", "string"]
    value: DBU | Annotated[str, Field(max_length=64)]

    @model_validator(mode="after")
    def typed(self) -> Self:
        if self.kind == "int":
            _require(type(self.value) is int)
        elif self.kind == "float":
            _require(
                isinstance(self.value, str)
                and bool(re.fullmatch(r"-?[0-9]{1,10}\.[0-9]{1,18}", self.value))
            )
            _require(Decimal(str(float(self.value))) == Decimal(self.value))
        else:
            _require(
                isinstance(self.value, str)
                and bool(re.fullmatch(r"[A-Za-z0-9_+-][A-Za-z0-9_+.-]{0,63}", self.value))
            )
        return self

    def literal(self) -> str:
        value = f'"{self.value}"' if self.kind == "string" else str(self.value)
        return f'list("{self.name}" "{self.kind}" {value})'

    def numeric_or_token(self) -> int | float | str:
        return float(self.value) if self.kind == "float" else self.value

    def readback(self) -> str:
        if self.kind == "string":
            return str(self.value)
        return str(round(Decimal(self.value) * 10**12))


class _Device(VariableModel):
    master: BindingName
    well: BindingName
    bounds: _Box
    pins: Annotated[dict[BindingName, _Box], Field(min_length=5, max_length=5)]
    parameters: Annotated[list[_Parameter], Field(min_length=1, max_length=64)]


class _Rules(VariableModel):
    width: PositiveDBU
    gap: PositiveDBU
    area: Annotated[int, Field(gt=0, le=(2**31 - 1) ** 2)]
    grid: PositiveDBU
    well_width: PositiveDBU
    conditional_width: PositiveDBU
    conditional_length: PositiveDBU
    conditional_space: PositiveDBU


class _Roles(VariableModel):
    lower: BindingName
    upper: BindingName
    signals: _Pair
    controls: _Pair
    ground: BindingName
    power: BindingName
    first: BindingName
    second: BindingName
    gate: BindingName
    body: BindingName

    @property
    def orientations(self) -> dict[str, str]:
        return {self.lower: "R0", self.upper: "MY"}

    @property
    def pins(self) -> tuple[str, ...]:
        return self.first, self.second, self.gate, self.body


class _Ids(VariableModel):
    wires: Annotated[list[_Tag], Field(min_length=8, max_length=8)]
    ports: Annotated[list[_Tag], Field(min_length=6, max_length=6)]


class _Target(VariableModel):
    library: BindingName
    path: Annotated[str, Field(max_length=1024)]

    @model_validator(mode="after")
    def literal_path(self) -> Self:
        parts = self.path.split("/")
        _require(
            parts[0] == ""
            and parts[-1] == self.library
            and all(
                re.fullmatch(r"[A-Za-z0-9_.#-]+", part) and part not in (".", "..")
                for part in parts[1:]
            )
        )
        return self


class _Geometry(VariableModel):
    scale: Annotated[int, Field(gt=0, le=10**9)]
    grid: PositiveDBU
    layer: BindingName
    rules: _Rules
    roles: _Roles
    ids: _Ids
    technology: BindingName
    technology_path: Annotated[str, Field(max_length=1024)]
    terminals: dict[BindingName, dict[BindingName, BindingName]]
    ports: dict[BindingName, Literal["input", "inputOutput"]]
    devices: dict[BindingName, _Device]
    detached_parameter: BindingName
    detached_value: BindingName
    preview_sha256: Digest
    rule_pack: Digest

    @model_validator(mode="after")
    def consistent(self) -> Self:
        r = self.roles
        _Target(library=self.technology, path=self.technology_path)
        _require(ZERO_DIGEST not in (self.preview_sha256, self.rule_pack))
        _require(self.grid == self.rules.grid and self.rules.width % (2 * self.grid) == 0)
        _require(self.rules.conditional_space >= self.rules.gap)
        nets = {r.power, r.ground, *r.signals, *r.controls}
        _require(len(nets) == 6 and set(self.ports) == nets and len(set(r.pins)) == 4)
        _require(
            all(
                d == ("input" if net in r.controls else "inputOutput")
                for net, d in self.ports.items()
            )
        )
        _require(
            len(self.devices) == 2
            and set(self.devices) == set(self.terminals) == set(r.orientations)
        )
        _require(
            len(set([*self.ids.wires, *self.ids.ports, *("label_" + p for p in self.ids.ports)]))
            == 20
        )
        keys = None
        for i, name in enumerate(r.orientations):
            device = self.devices[name]
            _require(
                self.terminals[name]
                == dict(
                    zip(
                        r.pins,
                        (r.signals[i], r.signals[1 - i], r.controls[i], (r.ground, r.power)[i]),
                        strict=True,
                    )
                )
            )
            _require(set(device.pins) == {*r.pins, device.well})
            params = {p.name: p for p in device.parameters}
            _require(len(params) == len(device.parameters))
            _require(keys is None or keys == set(params))
            keys = set(params)
            _require(
                self.detached_parameter in params
                and params[self.detached_parameter].kind == "string"
                and params[self.detached_parameter].value == self.detached_value
            )
            _require(all(c % self.grid == 0 for rect in device.pins.values() for c in rect))
        return self


class _Wire(VariableModel):
    id: _Tag
    net: BindingName
    layer: BindingName
    box: _Box
    current_na: Literal["UNVERIFIED"]


class _Port(VariableModel):
    id: _Tag
    name: BindingName
    direction: Literal["input", "inputOutput"]
    wire: _Tag
    at: _Point


class _Layout(VariableModel):
    scale: PositiveDBU
    grid: PositiveDBU
    devices: dict[BindingName, _Point]
    orient: dict[BindingName, Literal["R0", "MY"]]
    device_boxes: dict[BindingName, _Box]
    absolute_pins: dict[BindingName, dict[BindingName, _Box]]
    expected_parameters: dict[BindingName, dict[BindingName, int | float | str]]
    terminals: dict[BindingName, dict[BindingName, BindingName]]
    wires: Annotated[list[_Wire], Field(min_length=8, max_length=8)]
    ports: Annotated[list[_Port], Field(min_length=6, max_length=6)]
    vias: Annotated[list[None], Field(max_length=0)]
    rule_pack: Digest
    current_capacity: Literal["UNVERIFIED"]
    matching: Annotated[list[None], Field(max_length=0)]
    sensitive_nets: _Pair
    clock_nets: _Pair
    signal_flow: Literal["bidirectional"]
    preview_sha256: Digest


def _move(box: list[int], xy: list[int], orient: str) -> list[int]:
    left, bottom, right, top = box
    if orient == "MY":
        left, right = -right, -left
    x, y = xy
    return [left + x, bottom + y, right + x, top + y]


def _fixed(g: _Geometry, at: dict[str, list[int]]) -> _Data:
    r = g.roles
    _require(set(at) == set(g.devices) and all(v % g.grid == 0 for xy in at.values() for v in xy))
    return {
        "scale": g.scale,
        "grid": g.grid,
        "devices": at,
        "orient": r.orientations,
        "device_boxes": {name: d.bounds for name, d in g.devices.items()},
        "absolute_pins": {
            name: {k: _move(b, at[name], r.orientations[name]) for k, b in d.pins.items()}
            for name, d in g.devices.items()
        },
        "expected_parameters": {
            name: {v.name: v.numeric_or_token() for v in d.parameters}
            for name, d in g.devices.items()
        },
        "terminals": g.terminals,
        "vias": [],
        "rule_pack": g.rule_pack,
        "current_capacity": "UNVERIFIED",
        "matching": [],
        "sensitive_nets": r.signals,
        "clock_nets": r.controls,
        "signal_flow": "bidirectional",
        "preview_sha256": g.preview_sha256,
    }


def _pad(p: _Port, half: int) -> list[int]:
    x, y = p.at
    return [x - half, y - half, x + half, y + half]


def _inside(outer: list[int], inner: list[int]) -> bool:
    return all(outer[i] <= inner[i] < inner[i + 2] <= outer[i + 2] for i in (0, 1))


def _checked(g: _Geometry, data: _Data) -> _Layout:
    z = _Layout.model_validate(data)
    _require(z.model_dump(exclude={"wires", "ports"}) == _fixed(g, z.devices))
    wires = {w.id: w for w in z.wires}
    _require(set(wires) == set(g.ids.wires) and {p.id for p in z.ports} == set(g.ids.ports))
    _require({p.name: p.direction for p in z.ports} == g.ports)
    for w in z.wires:
        _require(w.layer == g.layer and w.net in g.ports and all(c % g.grid == 0 for c in w.box))
    for p in z.ports:
        _require(wires[p.wire].net == p.name and all(c % g.grid == 0 for c in p.at))
        _require(_inside(wires[p.wire].box, _pad(p, g.rules.width // 2)))
    return z


def _plan(g: _Geometry) -> _Layout:
    r = g.roles
    w, grid, gap = g.rules.width, g.grid, g.rules.gap
    half = w // 2

    def up(n: int, d: int = 1) -> int:
        return -(-n // (d * grid)) * grid

    def middle(box: list[int]) -> int:
        return (box[0] + box[2] + grid) // (2 * grid) * grid

    lower, upper = g.devices[r.lower], g.devices[r.upper]
    n, p = lower.pins, upper.pins
    length = up(g.rules.area, w)
    lead = 2 * length
    x = 3 * w - lower.bounds[0]
    y = w + 3 * gap + lead - n[r.gate][1]
    mirror_x = x + middle(n[r.first]) + middle(p[r.second])
    _require(mirror_x == x + middle(n[r.second]) + middle(p[r.first]))
    above = y + n[r.first][3] + length - 2 * grid - p[r.second][1]
    at = {r.lower: [x, y], r.upper: [mirror_x, above]}
    fields = _fixed(g, at)
    low, high = (fields["absolute_pins"][key] for key in (r.lower, r.upper))
    right = max(_move(d.bounds, at[k], r.orientations[k])[2] for k, d in g.devices.items()) + 3 * w
    rail = high[r.gate][3] + lead + 3 * gap
    wires: list[_Wire] = []
    ports: list[_Port] = []

    def add(net: str, box: list[int], point: list[int] | None = None) -> None:
        wire = _Wire(
            id=g.ids.wires[len(wires)], layer=g.layer, net=net, box=box, current_na="UNVERIFIED"
        )
        wires.append(wire)
        if point is not None:
            ports.append(
                _Port(
                    id=g.ids.ports[len(ports)],
                    name=net,
                    direction=g.ports[net],
                    wire=wire.id,
                    at=point,
                )
            )

    def column(net: str, cx: int, b: int, t: int, pin: int | None = None) -> None:
        add(net, [cx - half, b, cx + half, t], None if pin is None else [cx, pin])

    bx, tx = middle(low[r.body]), middle(high[r.body])
    add(r.ground, [0, 0, right, w], [bx, half])
    add(r.power, [0, rail, right, rail + w], [tx, rail + half])
    column(r.ground, bx, half, low[r.body][1] + w)
    column(r.power, tx, high[r.body][3] - w, rail + half)
    for net, a, b in ((r.signals[0], r.first, r.second), (r.signals[1], r.second, r.first)):
        _require(low[a][::2] == high[b][::2])
        start, stop = low[a][3] - grid, high[b][1] + grid
        column(net, middle(low[a]), start, stop, up(start + stop, 2))
    bottom, top = low[r.gate][1], high[r.gate][3]
    column(r.controls[0], middle(low[r.gate]), bottom - lead, bottom + grid, bottom - lead + 2 * w)
    column(r.controls[1], middle(high[r.gate]), top - grid, top + lead, top + lead - 2 * w)
    return _checked(g, dict(fields, wires=wires, ports=ports))


def plan(site: _Data) -> _Data:
    """Build a fresh placement using only pre-placement master and schematic observations."""
    try:
        return _plan(_Geometry.model_validate(site["geometry"])).model_dump(mode="json")
    except _INVALID:
        raise LayoutRejected("personal_geometry_plan") from None


def _overlap(a: list[int], b: list[int], axis: int) -> int:
    return min(a[axis + 2], b[axis + 2]) - max(a[axis], b[axis])


def _width(b: list[int]) -> int:
    return min(b[2] - b[0], b[3] - b[1])


def _connected(boxes: list[list[int]]) -> bool:
    if not boxes:
        return False
    pending = list(boxes)
    reached = [pending.pop()]
    while pending:
        for i, b in enumerate(pending):
            for a in reached:
                dx, dy = _overlap(a, b, 0), _overlap(a, b, 1)
                if min(dx, dy) >= 0 and max(dx, dy) > 0:
                    reached.append(pending.pop(i))
                    break
            else:
                continue
            break
        else:
            return False
    return True


def _audit(g: _Geometry, z: _Layout) -> list[str]:
    r, rule = g.roles, g.rules
    failures: set[str] = set()
    shapes: list[tuple[str, str, list[int]]] = []
    routes: dict[str, list[list[int]]] = {net: [] for net in g.ports}

    def check(passed: bool, code: str, subject: str) -> None:
        if not passed:
            failures.add(f"{code}:{subject}")

    for name, device in g.devices.items():
        pins = z.absolute_pins[name]
        well = pins[device.well]
        check(_inside(well, pins[r.body]), "body_in_well", name)
        if name == r.upper:
            check(_width(well) >= rule.well_width, "well_width", name)
        for term, net in g.terminals[name].items():
            shapes.append((name + "." + term, net, pins[term]))
    for wire in z.wires:
        box = wire.box
        check(_width(box) >= rule.width, "min_width", wire.id)
        check((box[2] - box[0]) * (box[3] - box[1]) >= rule.area, "min_area", wire.id)
        shapes.append((wire.id, wire.net, box))
        routes[wire.net].append(box)

    for net in g.ports:
        check(_connected([box for _, n, box in shapes if n == net]), "connected", net)
    for (left, na, a), (right, nb, b) in combinations(shapes, 2):
        if na == nb:
            continue
        dx, dy = _overlap(a, b, 0), _overlap(a, b, 1)
        gap_sq = min(dx, 0) ** 2 + min(dy, 0) ** 2
        guarded = (
            max(_width(a), _width(b)) > rule.conditional_width
            and min(dx, dy) <= 0
            and max(dx, dy) > rule.conditional_length
        )
        minimum = rule.conditional_space if guarded else rule.gap
        check(
            gap_sq >= minimum**2,
            "conditional_spacing" if guarded else "min_spacing",
            left + "|" + right,
        )
        if (na in r.signals and nb in r.controls) or (nb in r.signals and na in r.controls):
            check(gap_sq > 0, "control_signal_intersection", left + "|" + right)

    for net in r.signals:
        check(len(routes[net]) == 1, "single_straight_route", net)
        if len(routes[net]) != 1:
            continue
        track = routes[net][0]
        ends = [
            z.absolute_pins[name][term]
            for name, pins in g.terminals.items()
            for term, n in pins.items()
            if n == net
        ]
        low, high = sorted(ends, key=lambda b: b[1])
        gap = high[1] - low[3]
        check(gap > 0 and _overlap(low, high, 0) >= g.grid, "aligned_terminals", net)
        check(
            all(_overlap(track, b, j) >= g.grid for b in ends for j in (0, 1)),
            "terminal_overlap",
            net,
        )
        span = (track[2] - track[0]) * g.grid
        steps = max((gap + g.grid - 1) // g.grid + 2, (rule.area + span - 1) // span)
        check(track[3] - track[1] == steps * g.grid, "straight_min_length", net)

    ports = {p.name: p.at for p in z.ports}
    for i, rail in enumerate((r.ground, r.power)):
        edge = max if i else min
        j = 3 if i else 1
        extreme = edge(box[j] for _, _, box in shapes)
        check(
            any(b[j] == extreme and b[2] - b[0] >= b[3] - b[1] for b in routes[rail]),
            "outer_supply_rail",
            rail,
        )
        check(
            all(
                (ports[rail][1] > pt[1] if i else ports[rail][1] < pt[1])
                for name, pt in ports.items()
                if name != rail
            ),
            "outer_supply_pin",
            rail,
        )
        net = r.controls[i]
        gate = z.absolute_pins[(r.lower, r.upper)[i]][r.gate]
        bound = edge(b[j] for _, n, b in shapes if n in r.signals)
        check(
            all(b[1] >= bound if i else b[3] <= bound for b in routes[net]),
            "outside_signal_channel",
            net,
        )
        check(ports[net][1] >= gate[1] if i else ports[net][1] <= gate[3], "outward_control", net)
    return sorted(failures)


def audit(site: _Data, z: _Data) -> list[str]:
    """Mandatory geometry findings only. Current capacity remains unverified."""
    try:
        g = _Geometry.model_validate(site["geometry"])
        return _audit(g, _checked(g, z))
    except _INVALID:
        return ["invalid_geometry_or_registration"]


def _columns(*values: object) -> str:
    return "|".join(str(v) for v in values)


def _instance_rows(g: _Geometry, name: str, at: list[int]) -> list[str]:
    device = g.devices[name]
    orientation = g.roles.orientations[name]
    rows = [
        _columns(
            "LY06_INSTANCE",
            name,
            g.technology,
            device.master,
            orientation,
            *at,
            *_move(device.bounds, at, orientation),
        )
    ]
    rows.extend(
        _columns("LY06_TERM", name, t, *_move(device.pins[t], at, orientation))
        for t in g.roles.pins
    )
    rows.extend(_columns("LY06_CDF", name, p.name, p.readback()) for p in device.parameters)
    return rows


def _destination(site: _Data, rev: int, g: _Geometry) -> tuple[_Target, str]:
    entries = site["targets"]
    _require(type(entries) is list and type(rev) is int and 1 <= rev <= len(entries))
    targets = [_Target.model_validate(t) for t in entries]
    _require(len({t.library for t in targets}) == len(targets))
    _require(
        all(
            t.library != g.technology
            and not t.path.startswith(g.technology_path + "/")
            and not g.technology_path.startswith(t.path + "/")
            for t in targets
        )
    )
    cell = site["cell"]
    _require(type(cell) is str and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_#-]{0,63}", cell)))
    return targets[rev - 1], str(cell)


def _drawing(g: _Geometry, z: _Layout) -> tuple[list[str], list[str]]:
    def unit(value: int) -> str:
        result = Decimal(value) / g.scale
        _require(result * g.scale == value)
        return format(result, "f")

    def point(x: int, y: int) -> str:
        return f"list({unit(x)} {unit(y)})"

    commands: list[str] = []
    expected: list[str] = []
    for name, orientation in g.roles.orientations.items():
        device = g.devices[name]
        args = " ".join(v.literal() for v in device.parameters)
        at = z.devices[name]
        commands.extend(
            [
                f'master=dbOpenCellViewByType("{g.technology}" "{device.master}" '
                '"layout" "maskLayout" "r")',
                'unless(master && master~>isParamCell error("master"))',
                f'inst=dbCreateParamInst(cv master "{name}" {point(*at)} '
                f'"{orientation}" 1 list({args}))',
                'unless(inst && dbClose(master) error("instance"))',
            ]
        )
        expected.extend(_instance_rows(g, name, at))

    def rectangle(ident: str, purpose: str, box: list[int]) -> None:
        corners = f"list({point(box[0], box[1])} {point(box[2], box[3])})"
        commands.extend(
            [
                f'fig=dbCreateRect(cv list("{g.layer}" "{purpose}") {corners})',
                f'pgMark(fig "{ident}")',
            ]
        )
        expected.append(_columns("LY06_RECT", ident, g.layer, purpose, *box))

    for wire in z.wires:
        rectangle(wire.id, "drawing", wire.box)
    half = g.rules.width // 2
    for pad in z.ports:
        name = pad.name
        commands.extend(
            [
                f'net=dbCreateNet(cv "{name}")',
                f'term=dbCreateTerm(net "{name}" "{pad.direction}")',
            ]
        )
        rectangle(pad.id, "pin", _pad(pad, half))
        commands.extend(
            [
                f'unless(term && dbCreatePin(net fig "{name}" term) error("pin"))',
                f'fig=dbCreateLabel(cv list("{g.layer}" "label") {point(*pad.at)} "{name}" '
                f'"centerCenter" "R0" "roman" {unit(half)})',
                f'pgMark(fig "label_{pad.id}")',
            ]
        )
        expected.extend(
            [
                _columns("LY06_LABEL", "label_" + pad.id, g.layer, "label", name, *pad.at),
                _columns("LY06_PIN", pad.id, name, name, pad.direction),
            ]
        )
    _require(len(set(expected)) == len(expected))
    return commands, sorted(expected)


def _readback(g: _Geometry) -> str:
    terminals = " ".join(f'"{key}"' for key in g.roles.pins)
    params = " ".join(f'"{key.name}"' for key in g.devices[g.roles.lower].parameters)
    return rf'''
procedure(pgTag(obj)
 let((tag)
  tag=dbFindProp(obj "mcpLayoutObjectId")
  unless(tag error("missing tag"))
  tag~>value))
procedure(pgBounds(box units)
 printf("|%d|%d|%d|%d\n"
  round(xCoord(car(box))*units) round(yCoord(car(box))*units)
  round(xCoord(cadr(box))*units) round(yCoord(cadr(box))*units)))
procedure(pgInstance(obj units)
 let((master pinTerm contact shape prop)
  master=obj~>master
  printf("LY06_INSTANCE|%s|%s|%s|%s|%d|%d" obj~>name obj~>libName obj~>cellName
   obj~>orient round(xCoord(obj~>xy)*units) round(yCoord(obj~>xy)*units))
  pgBounds(obj~>bBox units)
  foreach(pinTerm master~>terminals
   when(member(pinTerm~>name list({terminals}))
    foreach(contact pinTerm~>pins
     foreach(shape contact~>figs
      when(shape~>layerName=="{g.layer}"
       printf("LY06_TERM|%s|%s" obj~>name pinTerm~>name)
       pgBounds(dbTransformBBox(shape~>bBox obj~>transform) units))))))
  foreach(prop master~>parameters~>value
   when(member(prop~>name list({params}))
    printf("LY06_CDF|%s|%s|" obj~>name prop~>name)
    if(stringp(prop~>value)
     then printf("%s\n" prop~>value)
     else printf("%.0f\n" prop~>value*1.0e12))))))
procedure(pgRead(view units)
 let((obj pinTerm contact shape)
  when(view~>vias error("unexpected via"))
  foreach(obj view~>instances pgInstance(obj units))
  foreach(shape view~>shapes
   case(shape~>objType
    ("rect"
     printf("LY06_RECT|%s|%s|%s" pgTag(shape) shape~>layerName shape~>purpose)
     pgBounds(shape~>bBox units))
    ("label"
     printf("LY06_LABEL|%s|%s|%s|%s|%d|%d\n" pgTag(shape) shape~>layerName
       shape~>purpose shape~>theLabel round(xCoord(shape~>xy)*units)
       round(yCoord(shape~>xy)*units)))
    (t error("unexpected shape"))))
  foreach(pinTerm view~>terminals
   foreach(contact pinTerm~>pins
    foreach(shape contact~>figs
     printf("LY06_PIN|%s|%s|%s|%s\n" pgTag(shape) pinTerm~>name
       pinTerm~>net~>name pinTerm~>direction))))
  t))
'''


def _program(g: _Geometry, target: _Target, cell: str, actions: list[str] | None) -> bytes:
    identity = f'"{target.library}" "{cell}" "layout"'
    prologue = _readback(g)
    setup = ""
    finish = ""
    if actions is not None:
        prologue += """
procedure(pgMark(obj id)
 unless(obj && dbReplaceProp(obj "mcpLayoutObjectId" "string" id) error("tag"))
 obj)
"""
        setup = (
            f'when(ddGetObj({identity}) error("existing view"))\n'
            f'  unless(techBindTechFile(lib "{g.technology}") error("bind"))'
        )
        mode = "a"
        body = (
            "when(cv~>instances || cv~>shapes || cv~>vias || cv~>nets || cv~>terminals "
            'error("nonempty view"))\n  ' + "\n  ".join(actions)
        )
        finish = 'unless(dbSave(cv) error("save"))'
    else:
        mode = "r"
        body = 'unless(cv~>mode=="r" error("read only"))'
    program = (
        prologue
        + rf'''
procedure(pgRun()
 let((lib tech file cv master inst net term fig)
  printf("LY06_BEGIN|1\n")
  lib=ddGetObj("{target.library}")
  tech=ddGetObj("{g.technology}")
  unless(lib && equal(ddGetObjReadPath(lib) "{target.path}")
   && equal(ddGetObjWritePath(lib) "{target.path}") error("destination"))
  unless(tech && equal(ddGetObjReadPath(tech) "{g.technology_path}") error("technology"))
  {setup}
  file=techGetTechFile(lib)
  unless(file && eq(file techGetTechFile(tech)) error("tech file"))
  cv=dbOpenCellViewByType({identity} "maskLayout" "{mode}")
  unless(cv && cv~>libName=="{target.library}" && cv~>cellName=="{cell}"
   && cv~>viewName=="layout" && round(cv~>DBUPerUU)=={g.scale} error("identity"))
  {body}
  pgRead(cv {g.scale})
  {finish}
  unless(dbClose(cv) error("close"))
  printf("LY06_END|1\n")
  t))
if(errset(pgRun() t) then exit(0) else exit(1))
'''
    )
    _require(program.count("(") == program.count(")"))
    return program.encode("ascii")


def render(site: _Data, z: _Data, rev: int) -> tuple[bytes, bytes, list[str]]:
    """Return one fresh-view program, a separate read-only program and expected rows.

    Geometry controls may deliberately fail audit. Admission and selection of an
    approved control are responsibilities of the enclosing session.
    """
    try:
        g = _Geometry.model_validate(site["geometry"])
        target, cell = _destination(site, rev, g)
        commands, rows = _drawing(g, _checked(g, z))
        return _program(g, target, cell, commands), _program(g, target, cell, None), rows
    except _INVALID:
        raise LayoutRejected("personal_geometry_render") from None


def _frame(stage: _Data) -> list[str]:
    _require(stage["complete"] is True and stage["errors"] == [])
    rows = stage["lines"]
    _require(type(rows) is list and 2 < len(rows) <= 256)
    _require(rows[0] == "LY06_BEGIN|1" and rows[-1] == "LY06_END|1")
    _require(
        all(
            type(row) is str and len(row) <= 512 and row.isascii() and row.isprintable()
            for row in rows
        )
    )
    _require(len(set(rows)) == len(rows))
    return sorted(rows[1:-1])


def _measured(values: list[str], grid: int) -> list[int]:
    numbers = list(map(int, values))
    _require([str(v) for v in numbers] == values)
    _require(all(abs(v) < 2**31 and v % grid == 0 for v in numbers))
    return numbers


def _inventory(g: _Geometry, rows: list[str]) -> _Data:
    contacts: dict[str, dict[str, list[int]]] = {name: {} for name in g.devices}
    placements: dict[str, list[int]] = {}
    devices: list[str] = []
    wire_boxes: dict[str, list[int]] = {}
    pads: dict[str, list[int]] = {}
    pins: dict[str, str] = {}
    labels: list[str] = []
    for row in rows:
        kind, *fields = row.split("|")
        if kind in ("LY06_INSTANCE", "LY06_TERM", "LY06_CDF"):
            devices.append(row)
            name = fields[0]
            _require(name in contacts)
            if kind == "LY06_INSTANCE":
                _require(name not in placements and len(fields) == 10)
                placements[name] = _measured(fields[4:6], g.grid)
            elif kind == "LY06_TERM":
                terminal = fields[1]
                _require(terminal not in contacts[name])
                contacts[name][terminal] = _box(_measured(fields[2:], g.grid))
        elif kind == "LY06_RECT":
            tag, layer, purpose, *values = fields
            _require(bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,54}", tag)))
            _require(layer == g.layer and purpose in ("drawing", "pin"))
            _require(tag not in wire_boxes and tag not in pads)
            collection = wire_boxes if purpose == "drawing" else pads
            collection[tag] = _box(_measured(values, g.grid))
        elif kind == "LY06_PIN":
            tag, name, net, direction = fields
            _require(name == net and name not in pins and g.ports[name] == direction)
            pins[name] = tag
        elif kind == "LY06_LABEL":
            labels.append(row)
        else:
            raise ValueError("unknown_readback_row")

    _require(set(placements) == set(g.devices))
    _require(
        Counter(devices)
        == Counter(row for name, at in placements.items() for row in _instance_rows(g, name, at))
    )
    _require(set(pins) == set(g.ports) and set(pads) == set(g.ids.ports) == set(pins.values()))
    _require(set(g.ids.wires) <= set(wire_boxes) and len(wire_boxes) <= len(g.ids.wires) + 1)
    _require(len(set(map(tuple, wire_boxes.values()))) == len(wire_boxes))
    expected = []
    for name, tag in pins.items():
        box = pads[tag]
        _require(box[2] - box[0] == box[3] - box[1] == g.rules.width)
        _require(any(_inside(b, box) for b in wire_boxes.values()))
        center = [(box[i] + box[i + 2]) // 2 for i in (0, 1)]
        _require("label_" + tag not in wire_boxes)
        expected.append(_columns("LY06_LABEL", "label_" + tag, g.layer, "label", name, *center))
    _require(Counter(labels) == Counter(expected))
    return {
        "layer": g.layer,
        "conductors": sorted(wire_boxes.values()),
        "device_contacts": contacts,
        "ports": {n: pads[k] for n, k in pins.items()},
    }


def observe(site: _Data, guest: _Data) -> _Data:
    """Decode the two independent readings into solver input, without wire identities or nets.

    The enclosing session must also compare both inventories with its intended plan.
    This projection uses only measured shapes and trusted master identities.
    """
    try:
        g = _Geometry.model_validate(site["geometry"])
        _require(guest["state"] == "complete" and guest["stable"] is True)
        _require(guest["separate_reopen"] is True and guest["previous_preserved"] is True)
        rows = _frame(guest["reopen-clean"])
        _require(rows == _frame(guest["create-clean"]))
        return _inventory(g, rows)
    except _INVALID:
        raise LayoutRejected("personal_geometry_observation") from None
