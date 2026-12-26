"""A bounded two-layer channel router for registered four-terminal MOS cells.

Each instance owns a separate fan-out region. The router searches for disjoint
lower-metal accesses to individual via columns, including lateral and bottom
detours around coincident pin columns. The upper metal has one track per net.
Only the registered contact rectangles are observable routing obstacles. These
checks do not replace PCell qualification, full DRC, LVS or current analysis.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from cadence_mcp_bridge.layout_models import ZERO_DIGEST, PositiveDBU
from cadence_mcp_bridge.personal_geometry import _Box, _Parameter, _Point, _Tag, _Target
from cadence_mcp_bridge.personal_registration import Data, Refused, require
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, VariableModel

type _Direction = Literal["input", "output", "inputOutput"]
type _Rect = tuple[int, int, int, int]
type _XY = tuple[int, int]
# A single trailing bang is reserved for the registered global return.
type _Net = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_#-]{0,63}!?$", max_length=64)]
_TERMS = ("D", "G", "S", "B")


class _Bulk(VariableModel):
    """Local implant and the independently qualified free window around B."""

    layer: BindingName
    box: _Box
    window: _Box


class _Mos(VariableModel):
    kind: Literal["nmos", "pmos"]
    terminals: Annotated[dict[BindingName, _Net], Field(min_length=4, max_length=4)]
    master: BindingName
    parameters: Annotated[list[_Parameter], Field(min_length=1, max_length=64)]
    bounds: _Box
    pins: Annotated[dict[BindingName, _Box], Field(min_length=4, max_length=4)]
    orient: Literal["R0", "MY"]
    bulk: _Bulk | None = None
    well: _Bulk | None = None


class _Schematic(VariableModel):
    source_sha256: Digest
    devices: Annotated[dict[BindingName, _Mos], Field(min_length=1, max_length=8)]
    ports: Annotated[dict[BindingName, _Direction], Field(min_length=1, max_length=32)]
    power: BindingName
    ground: _Net


class _Metal(VariableModel):
    width: PositiveDBU
    gap: PositiveDBU
    area: Annotated[int, Field(gt=0, le=(2**31 - 1) ** 2)]


class _Cut(VariableModel):
    cut: PositiveDBU
    gap: PositiveDBU
    enclosure: Annotated[int, Field(ge=0, lt=2**31)]


class _Rules(VariableModel):
    grid: PositiveDBU
    Metal1: _Metal
    Metal2: _Metal
    via: _Cut
    device_gap: PositiveDBU
    well_widths: Annotated[dict[BindingName, PositiveDBU], Field(max_length=2)] = {}
    bulk_areas: Annotated[
        dict[BindingName, Annotated[int, Field(gt=0, le=(2**31 - 1) ** 2)]],
        Field(max_length=2),
    ] = {}


class _Geometry(VariableModel):
    rule_pack: Digest
    scale: PositiveDBU
    technology: BindingName
    technology_path: Annotated[str, Field(max_length=1024)]
    via_name: BindingName
    rules: _Rules


class _Wire(VariableModel):
    id: _Tag
    net: _Net
    layer: Literal["Metal1", "Metal2"]
    box: _Box


class _Via(VariableModel):
    id: _Tag
    net: _Net
    at: _Point


class _Port(VariableModel):
    id: _Tag
    name: BindingName
    direction: _Direction
    layer: Literal["Metal2"]
    box: _Box


class _Layout(VariableModel):
    devices: dict[BindingName, _Point]
    orient: dict[BindingName, Literal["R0", "MY"]]
    absolute_pins: dict[BindingName, dict[BindingName, _Box]]
    wires: Annotated[list[_Wire], Field(min_length=1, max_length=512)]
    vias: Annotated[list[_Via], Field(max_length=128)]
    ports: Annotated[list[_Port], Field(min_length=1, max_length=32)]
    rule_pack: Digest
    current_capacity: Literal["UNVERIFIED"]


def _registration(site: Data) -> tuple[_Schematic, _Geometry]:
    # Preserve useful support boundaries without exposing raw schema errors.
    raw = site.get("schematic") if isinstance(site, dict) else None
    devices = raw.get("devices") if isinstance(raw, dict) else None
    require(isinstance(devices, dict) and 1 <= len(devices) <= 8, "routing_device_count")
    if isinstance(devices, dict):
        for entry in devices.values():
            require(
                isinstance(entry, dict) and entry.get("kind") in ("nmos", "pmos"), "routing_non_mos"
            )
            for key in ("pins", "terminals"):
                terminals = entry.get(key)
                require(
                    isinstance(terminals, dict) and set(terminals) == set(_TERMS),
                    "routing_terminals",
                )
    try:
        sch = _Schematic.model_validate(site.get("schematic"))
        geo = _Geometry.model_validate(site.get("geometry"))
        _Target(library=geo.technology, path=geo.technology_path)
    except (ValidationError, AttributeError):
        raise Refused("routing_registration") from None
    require(
        sch.source_sha256 == site.get("source_sha256")
        and ZERO_DIGEST not in (sch.source_sha256, geo.rule_pack),
        "routing_fingerprints",
    )
    grid = geo.rules.grid
    via = geo.rules.via
    require(via.cut % (2 * grid) == 0 and via.enclosure % grid == 0, "routing_via_grid")
    nets: Counter[str] = Counter()
    for dev in sch.devices.values():
        rail = sch.ground if dev.kind == "nmos" else sch.power
        require(dev.terminals["B"] == rail, "routing_body_rail")
        require(len({p.name for p in dev.parameters}) == len(dev.parameters), "routing_parameters")
        nets.update(dev.terminals.values())
        for box in dev.pins.values():
            require(
                all(dev.bounds[k] <= box[k] < box[k + 2] <= dev.bounds[k + 2] for k in (0, 1)),
                "routing_contacts_outside_device",
            )
        require(
            all(c % grid == 0 for b in (dev.bounds, *dev.pins.values()) for c in b),
            "routing_device_grid",
        )
    require(all(not n.endswith("!") or n == sch.ground for n in nets), "routing_global_net")
    global_return = sch.ground.endswith("!")
    if global_return:
        require(sch.ground[:-1] not in nets, "routing_ground_alias")
    bound = set(sch.ports) | ({sch.ground} if global_return else set())
    require(
        sch.ground != sch.power and {sch.ground, sch.power} <= bound <= set(nets),
        "routing_port_nets",
    )
    require(all(n in bound or count >= 2 for n, count in nets.items()), "routing_dangling_net")
    require(
        set(geo.rules.bulk_areas) == {d.bulk.layer for d in sch.devices.values() if d.bulk}
        and not {"Metal1", "Metal2", "Via"}.intersection(geo.rules.bulk_areas),
        "routing_bulk_layer",
    )
    require(
        set(geo.rules.well_widths) == {d.well.layer for d in sch.devices.values() if d.well}
        and not ({"Metal1", "Metal2", "Via"} | set(geo.rules.bulk_areas)).intersection(
            geo.rules.well_widths
        ),
        "routing_well_layer",
    )
    for dev in sch.devices.values():
        if dev.well:
            _well_box(dev, geo.rules)
        if dev.bulk:
            _bulk_box(dev, geo.rules)
    return sch, geo


def validate_site(site: Data) -> None:
    """Validate the registered routing inputs without generating any layout."""
    _registration(site)


def _ceil(value: int, step: int) -> int:
    return -(-value // step) * step


def _shift(box: list[int], orient: str, at: _XY) -> _Rect:
    left, bottom, right, top = box
    if orient == "MY":
        left, right = -right, -left
    x, y = at
    return left + x, bottom + y, right + x, top + y


def _bulk_box(dev: _Mos, rules: _Rules) -> list[int]:
    """Grow only inside the registered window. Never edit a master or move a pin."""
    bulk = dev.bulk
    if bulk is None:
        raise Refused("routing_bulk_missing")
    x, y, u, v = bulk.box
    a, b, c, d = bulk.window
    g = rules.grid
    for outer, inner in (
        (dev.bounds, bulk.window),
        (bulk.window, bulk.box),
        (bulk.box, dev.pins["B"]),
    ):
        require(
            all(outer[i] <= inner[i] < inner[i + 2] <= outer[i + 2] for i in (0, 1)),
            "routing_bulk_window",
        )
    require(all(k % g == 0 for k in (*bulk.box, *bulk.window)), "routing_bulk_grid")
    for key, pin in dev.pins.items():
        if key != "B":
            require(
                _apart((a, b, c, d), (pin[0], pin[1], pin[2], pin[3]), g), "routing_bulk_obstacle"
            )
    area = rules.bulk_areas[bulk.layer]
    require((c - a) * (d - b) >= area, "routing_bulk_capacity")
    # Prefer the existing width. Expand in X only if the full height cannot fit.
    width = max(u - x, _ceil(area, (d - b) * g) // (d - b))
    height = max(v - y, _ceil(area, width * g) // width)
    left = max(a, min(c - width, x - ((width - (u - x)) // (2 * g)) * g))
    bottom = max(b, min(d - height, y - ((height - (v - y)) // (2 * g)) * g))
    return [left, bottom, left + width, bottom + height]


def _well_box(dev: _Mos, rules: _Rules) -> list[int]:
    """Extend the measured well only within its qualified device-local window."""
    well = dev.well
    if well is None:
        raise Refused("routing_well_missing")
    require(dev.bulk is not None, "routing_well_body")
    g = rules.grid
    width = _ceil(rules.well_widths[well.layer], g)
    result = list(well.box)
    body = _bulk_box(dev, rules)
    require(all(v % g == 0 for v in (*well.box, *well.window)), "routing_well_grid")
    for axis in (0, 1):
        lo, hi = well.window[axis], well.window[axis + 2]
        start, end = well.box[axis], well.box[axis + 2]
        require(
            dev.bounds[axis]
            <= lo
            <= start
            <= body[axis]
            < body[axis + 2]
            <= end
            <= hi
            <= dev.bounds[axis + 2],
            "routing_well_window",
        )
        require(hi - lo >= width, "routing_well_capacity")
        if end - start < width:
            edge = start - ((width - end + start) // (2 * g)) * g
            result[axis] = max(lo, min(hi - width, edge))
            result[axis + 2] = result[axis] + width
    return result


def bulk_contacts(site: Data) -> list[Data]:
    """Locked, plan-independent B implants in the same frame as measured contacts."""
    sch, geo = _registration(site)
    channel = _place(sch, geo.rules)
    result: list[Data] = []
    for name, dev in sorted(sch.devices.items()):
        if dev.bulk is None:
            continue
        at = channel.positions[name]
        result.append(
            dict(
                id=f"bulk{len(result) + 1}",
                instance=name,
                layer=dev.bulk.layer,
                original=list(_shift(dev.bulk.box, dev.orient, at)),
                box=list(_shift(_bulk_box(dev, geo.rules), dev.orient, at)),
            )
        )
    for name, dev in sorted(sch.devices.items()):
        if dev.well is None:
            continue
        at = channel.positions[name]
        result.append(
            dict(
                id=f"bulk{len(result) + 1}",
                instance=name,
                layer=dev.well.layer,
                original=list(_shift(dev.well.box, dev.orient, at)),
                box=list(_shift(_well_box(dev, geo.rules), dev.orient, at)),
            )
        )
    return result


def _square(x: int, y: int, r: int) -> _Rect:
    return x - r, y - r, x + r, y + r


@dataclass(frozen=True)
class _Channel:
    rules: _Rules
    half: int
    pad: int
    track: int
    pitch: int
    positions: dict[str, _XY]
    pins: dict[str, dict[str, _Rect]]
    levels: dict[str, int]


def _place(sch: _Schematic, rules: _Rules) -> _Channel:
    grid = rules.grid
    lower, upper = rules.Metal1, rules.Metal2
    half = _ceil(lower.width, 2 * grid) // 2
    pad = rules.via.cut // 2 + rules.via.enclosure
    track = max(pad, _ceil(upper.width, 2 * grid) // 2)
    pitch = _ceil(
        max(2 * max(half, pad) + lower.gap, 2 * track + upper.gap, rules.via.cut + rules.via.gap),
        grid,
    )
    # Four available outside channels on either side and below each master.
    margin = (len(_TERMS) + 1) * pitch
    cursor = margin + 2 * track
    row_top = margin
    positions = {}
    pins = {}
    for name, dev in sorted(sch.devices.items()):
        left, bottom, right, top = _shift(dev.bounds, dev.orient, (0, 0))
        xy = cursor - left, margin - bottom
        require(all(abs(v) < 2**31 for v in _shift(dev.bounds, dev.orient, xy)), "routing_range")
        cursor += right - left + max(2 * margin, _ceil(rules.device_gap, grid))
        row_top = max(row_top, xy[1] + top)
        positions[name] = xy
        pins[name] = {t: _shift(dev.pins[t], dev.orient, xy) for t in _TERMS}
    # The vertical segment alone meets the registered lower-metal minimum area.
    first = row_top + pitch + _ceil(lower.area, 2 * half * grid) // (2 * half)
    # Outside tracks are reserved for the registered supply and return.
    all_nets = {net for d in sch.devices.values() for net in d.terminals.values()}
    nets = [sch.ground, *sorted(all_nets - {sch.ground, sch.power}), sch.power]
    levels = {net: first + i * pitch for i, net in enumerate(nets)}
    return _Channel(rules, half, pad, track, pitch, positions, pins, levels)


def _port_boxes(sch: _Schematic, c: _Channel) -> dict[str, list[int]]:
    return {net: list(_square(c.track, c.levels[net], c.track)) for net in sorted(sch.ports)}


def ground_label(site: Data) -> tuple[str, int, int] | None:
    """Derive the implicit return anchor independently of editable wire IDs."""
    sch, g = _registration(site)
    if not sch.ground.endswith("!"):
        return None
    channel = _place(sch, g.rules)
    return sch.ground, channel.track, channel.levels[sch.ground]


def validate(site: Data, z: Data) -> None:
    """Enforce immutable source, placement and port anchors, even for repairs.

    Wire/via inventories may change. A separate geometry and connectivity audit
    must check their electrical effect before admitting any repair.
    """
    sch, g = _registration(site)
    try:
        layout = _Layout.model_validate(z)
    except ValidationError:
        raise Refused("routing_layout") from None
    c = _place(sch, g.rules)
    require(layout.rule_pack == g.rule_pack, "routing_rule_pack")
    require(
        layout.devices == {k: list(p) for k, p in c.positions.items()}
        and layout.orient == {k: d.orient for k, d in sch.devices.items()}
        and layout.absolute_pins
        == {k: {t: list(b) for t, b in pins.items()} for k, pins in c.pins.items()},
        "routing_placement",
    )
    require(
        len(layout.ports) == len(sch.ports)
        and {p.name: p.direction for p in layout.ports} == sch.ports
        and {p.name: p.box for p in layout.ports} == _port_boxes(sch, c),
        "routing_ports",
    )
    routes: list[_Wire | _Via] = [*layout.wires, *layout.vias]
    ids = [obj.id for obj in routes] + [p.id for p in layout.ports]
    ids.extend("label_" + p.id for p in layout.ports)
    ids.extend(
        f"bulk{i + 1}"
        for i in range(
            sum(int(d.bulk is not None) + int(d.well is not None) for d in sch.devices.values())
        )
    )
    if sch.ground.endswith("!"):
        ids.append("global_return")
        x, y = c.track, c.levels[sch.ground]
        require(
            any(
                w.layer == "Metal2"
                and w.net == sch.ground
                and w.box[0] < x < w.box[2]
                and w.box[1] < y < w.box[3]
                for w in layout.wires
            ),
            "routing_ground_label",
        )
    require(len(set(ids)) == len(ids), "routing_duplicate_id")
    require(
        len({(w.layer, tuple(w.box)) for w in layout.wires}) == len(layout.wires)
        and len({tuple(v.at) for v in layout.vias}) == len(layout.vias),
        "routing_duplicate_shape",
    )
    require(all(obj.net in c.levels for obj in routes), "routing_unknown_net")
    require(
        all(coord % g.rules.grid == 0 for w in layout.wires for coord in w.box)
        and all(coord % g.rules.grid == 0 for v in layout.vias for coord in v.at),
        "routing_off_grid",
    )
    require(all(abs(coord) + c.pad < 2**31 for v in layout.vias for coord in v.at), "routing_range")


def _apart(a: _Rect, b: _Rect, gap: int) -> bool:
    dx = max(0, a[0] - b[2], b[0] - a[2])
    dy = max(0, a[1] - b[3], b[1] - a[3])
    return dx * dx + dy * dy >= gap * gap


def _stroke(start: _XY, stop: _XY, h: int) -> _Rect:
    x, y = start
    u, v = stop
    return min(x, u) - h, min(y, v) - h, max(x, u) + h, max(y, v) + h


@dataclass(frozen=True)
class _Escape:
    net: str
    at: _XY
    pin: _Rect
    boxes: tuple[_Rect, ...]
    distance: int


def _choices(c: _Channel, dev: _Mos, name: str, term: str) -> list[_Escape]:
    # Search only edge events, never an unbounded coordinate raster.
    boxes = c.pins[name]
    w, g, grid = c.half, c.rules.Metal1.gap, c.rules.grid
    net = dev.terminals[term]
    level = c.levels[net]
    left, bottom, right, _ = _shift(dev.bounds, dev.orient, c.positions[name])
    pin = boxes[term]
    x, y = (_ceil(pin[i] + pin[i + 2], 2 * grid) // 2 for i in (0, 1))
    clearance = _ceil(g, grid) + w
    columns = {x}
    turns = {y}
    for box in boxes.values():
        columns.update((box[0] - clearance, box[2] + clearance))
        turns.update((box[1] - clearance, box[3] + clearance))
    for lane in range(1, len(_TERMS) + 1):
        columns.update((left - lane * c.pitch, right + lane * c.pitch))
        turns.add(bottom - lane * c.pitch)
    obstacles = [box for t, box in boxes.items() if dev.terminals[t] != net]
    options = []
    for vx in sorted(columns):
        for turn in sorted(turns):
            if (vx == x and turn != y) or turn >= level:
                continue
            via = (vx, level)
            corners = [(x, y), (x, turn), (vx, turn), via]
            wires = [_stroke(a, b, w) for a, b in zip(corners, corners[1:], strict=False) if a != b]
            if c.pad > w:
                wires.append(_square(*via, c.pad))
            if any(not _apart(b, p, g) for b in wires for p in obstacles):
                continue
            distance = level - turn + abs(y - turn) + abs(x - vx)
            options.append(_Escape(net, via, pin, tuple(wires), distance))
    return sorted(options, key=lambda option: (len(option.boxes), option.distance, option.at))


def _compatible(c: _Channel, a: _Escape, b: _Escape) -> bool:
    if abs(a.at[0] - b.at[0]) < c.pitch:
        return False
    if a.net != b.net:
        return all(_apart(u, v, c.rules.Metal1.gap) for u in a.boxes for v in b.boxes)
    # Equal labels are insufficient. Distinct lower-metal islands can be
    # electrically joined by the upper track and still violate spacing.
    spaced = True
    for u in (a.pin, *a.boxes):
        for v in (b.pin, *b.boxes):
            if not _apart(u, v, c.rules.Metal1.gap):
                dx = min(u[2], v[2]) - max(u[0], v[0])
                dy = min(u[3], v[3]) - max(u[1], v[1])
                if min(dx, dy) >= 0 and max(dx, dy) > 0:
                    return True
                spaced = False
    return spaced


def _fanout(c: _Channel, name: str, dev: _Mos) -> list[_Escape]:
    for a, b in combinations(_TERMS, 2):
        require(
            dev.terminals[a] == dev.terminals[b]
            or _apart(c.pins[name][a], c.pins[name][b], c.rules.Metal1.gap),
            "routing_terminal_conflict",
        )
    choices = {t: _choices(c, dev, name, t) for t in _TERMS}
    selected: dict[str, _Escape] = {}
    budget = 2048

    def solve(available: dict[str, list[_Escape]]) -> bool:
        nonlocal budget
        if not available:
            return True
        term = min(available, key=lambda t: len(available[t]))
        for path in available[term]:
            budget -= 1
            require(budget >= 0, "routing_search_exhausted")
            remaining = {
                t: [p for p in paths if _compatible(c, path, p)]
                for t, paths in available.items()
                if t != term
            }
            if all(remaining.values()) and solve(remaining):
                selected[term] = path
                return True
        return False

    require(solve(choices), "routing_no_escape")
    return [selected[t] for t in _TERMS]


def plan(site: Data) -> Data:
    """Return deterministic integer DBU drawing data from the registered schematic."""
    sch, g = _registration(site)
    c = _place(sch, g.rules)
    wires: list[Data] = []
    vias: list[Data] = []
    seen: set[tuple[str, _Rect]] = set()
    columns: dict[str, list[int]] = {net: [] for net in c.levels}

    def draw(layer: str, net: str, rect: _Rect) -> None:
        if (layer, rect) not in seen:
            wires.append(dict(id=f"wire{len(wires) + 1}", layer=layer, net=net, box=list(rect)))
            seen.add((layer, rect))

    for name, device in sorted(sch.devices.items()):
        for branch in _fanout(c, name, device):
            for rect in branch.boxes:
                draw("Metal1", branch.net, rect)
            vias.append(dict(id=f"via{len(vias) + 1}", net=branch.net, at=list(branch.at)))
            columns[branch.net].append(branch.at[0])
    upper = g.rules.Metal2
    minimum = _ceil(upper.area, 2 * c.track * g.rules.grid) // (2 * c.track)
    for net, y in c.levels.items():
        left = 0 if net in sch.ports or net == sch.ground else min(columns[net]) - c.track
        right = max(max(columns[net]) + c.track, left + minimum)
        draw("Metal2", net, (left, y - c.track, right, y + c.track))
    ports = [
        dict(id=f"port{i}", name=net, direction=sch.ports[net], layer="Metal2", box=box)
        for i, (net, box) in enumerate(_port_boxes(sch, c).items(), 1)
    ]
    result = dict(
        devices={k: list(p) for k, p in c.positions.items()},
        orient={k: d.orient for k, d in sch.devices.items()},
        absolute_pins={k: {t: list(b) for t, b in pins.items()} for k, pins in c.pins.items()},
        wires=wires,
        vias=vias,
        ports=ports,
        rule_pack=g.rule_pack,
        current_capacity="UNVERIFIED",
    )
    validate(site, result)
    return result
