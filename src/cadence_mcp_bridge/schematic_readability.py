"""Grid-based presentation for generated schematics. Distances are symbolic drawing units."""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import BeforeValidator, Field, model_validator

from cadence_mcp_bridge.variable_contracts import (
    Digest,
    VariableModel,
    canonical_digest,
    number_text,
)

if TYPE_CHECKING:
    from cadence_mcp_bridge.research_circuit import Circuit, Instance

Tick = Annotated[int, Field(ge=-100000, le=100000)]
XY = tuple[int, int]
Box = tuple[int, int, int, int]
BoundBox = tuple[Tick, Tick, Tick, Tick]
Side = Literal["left", "right", "top", "bottom"]
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_#!-]{0,63}$")]
Numeric = Annotated[str, BeforeValidator(number_text)]


class SymbolContact(VariableModel):
    terminal: Identifier
    at: tuple[Tick, Tick]
    side: Side


class SymbolFrame(VariableModel):
    """Local R0 symbol geometry in ticks of the profile grid."""

    master: Annotated[str, Field(pattern=r"^(?:[A-Za-z][\w#-]*|@owned)/[A-Za-z_][\w#-]*/symbol$")]
    bbox: BoundBox
    # Symbol text and shape bounds can fall between the pin/wiring grid points.
    exact_bbox: tuple[Numeric, Numeric, Numeric, Numeric] | None = None
    pins: Annotated[tuple[SymbolContact, ...], Field(min_length=1, max_length=64)]
    # Read-only measurement or retained declared child symbol referenced by the caller.
    evidence_sha256: Digest | None = None

    @model_validator(mode="after")
    def geometry(self) -> Self:
        x, y, u, v = self.bbox
        if (
            x >= u
            or y >= v
            or any(not (x <= a <= u and y <= b <= v) for a, b in (p.at for p in self.pins))
        ):
            raise ValueError("pin outside measured symbol bounds or empty bounds")
        if len({p.terminal for p in self.pins}) != len(self.pins) or len(
            {p.at for p in self.pins}
        ) != len(self.pins):
            raise ValueError("coincident or duplicate terminal")
        return self


class StageSlot(VariableModel):
    instance: Identifier
    group: Identifier
    column: Annotated[int, Field(ge=0, le=127)]
    row: Annotated[int, Field(ge=0, le=127)]
    source_symbol: Literal["vdc", "vsin"] | None = None


class ReadableStyle(VariableModel):
    grid: Numeric = "0.0625"
    clearance: Annotated[int, Field(ge=1, le=2048)] = 3
    text_height: Annotated[int, Field(ge=1, le=2048)] = 2
    viewport_px: tuple[
        Annotated[int, Field(ge=160, le=16384)], Annotated[int, Field(ge=160, le=16384)]
    ] = (1280, 800)
    min_text_px: Annotated[int, Field(ge=6, le=40)] = 10
    max_text_px: Annotated[int, Field(ge=8, le=64)] = 18

    @model_validator(mode="after")
    def bounded_view(self) -> Self:
        if Decimal(self.grid) <= 0 or self.max_text_px < self.min_text_px:
            raise ValueError("invalid drawing scale")
        return self


class Readability(VariableModel):
    schema_version: Literal[1] = 1
    style: ReadableStyle = ReadableStyle()
    symbols: Annotated[tuple[SymbolFrame, ...], Field(min_length=1, max_length=128)]
    slots: Annotated[tuple[StageSlot, ...], Field(min_length=1, max_length=128)]
    port_sides: dict[Identifier, Side] = Field(default_factory=dict)
    label_nets: tuple[Identifier, ...] = ()
    port_symbol: SymbolFrame | None = None

    @model_validator(mode="after")
    def measured_bounds(self) -> Self:
        from math import ceil, floor

        for frame in (*self.symbols, *((self.port_symbol,) if self.port_symbol else ())):
            if frame.exact_bbox:
                a, b, c, d = (Decimal(v) / Decimal(self.style.grid) for v in frame.exact_bbox)
                if (floor(a), floor(b), ceil(c), ceil(d)) != frame.bbox:
                    raise ValueError("bounds must round outward on the routing grid")
        if self.port_symbol and (
            self.port_symbol.master != "basic/iopin/symbol"
            or len(self.port_symbol.pins) != 1
            or self.port_symbol.pins[0].at != (0, 0)
        ):
            raise ValueError("port origin requires the measured centered basic iopin")
        return self


class Segment(VariableModel):
    net: Identifier
    start: XY
    stop: XY


class Label(VariableModel):
    segment: Segment
    at: XY
    bounds: Box
    justify: Literal["lowerLeft", "lowerRight", "upperLeft", "upperRight"]


class Focus(VariableModel):
    name: str
    bounds: Box
    pixels_per_tick: float


class Drawing(VariableModel):
    semantic_sha256: Digest
    origins: dict[str, XY]
    ports: dict[str, XY]
    segments: tuple[Segment, ...]
    labels: tuple[Label, ...]
    # Interior crosses never join. Degree-three/four junctions join one electrical net.
    crossings: tuple[XY, ...]
    junctions: tuple[XY, ...]
    overview: Focus
    details: tuple[Focus, ...]
    screen_fit: bool


def _master(inst: Instance, slot: StageSlot | None = None) -> str:
    from cadence_mcp_bridge.research_circuit import Capacitor, Child, Mos, VoltageSource

    if slot and slot.source_symbol:
        if not isinstance(inst, VoltageSource) or inst.pulse:
            raise ValueError("source symbol hint requires a fixed voltage primitive")
        return f"analogLib/{slot.source_symbol}/symbol"

    if isinstance(inst, Mos):
        return f"{inst.master.library}/{inst.master.cell}/{inst.master.view}"
    if isinstance(inst, Child):
        return f"@owned/{inst.circuit}/symbol"
    if isinstance(inst, Capacitor):
        return "analogLib/cap/symbol"
    primitive = "vpulse" if inst.pulse else "vsin" if Decimal(inst.ac_magnitude_v) != 0 else "vdc"
    return f"analogLib/{primitive}/symbol"


def _bounds(boxes: Iterable[Box], margin: int = 0) -> Box:
    rows = list(boxes)
    return (
        min(b[0] for b in rows) - margin,
        min(b[1] for b in rows) - margin,
        max(b[2] for b in rows) + margin,
        max(b[3] for b in rows) + margin,
    )


def _expanded(b: Box, n: int) -> Box:
    return b[0] - n, b[1] - n, b[2] + n, b[3] + n


def _inside(b: Box, p: XY) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def _overlap(a: Box, b: Box) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _segment_box(p: XY, q: XY) -> Box:
    return min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])


def _length(p: XY, q: XY) -> int:
    return abs(p[0] - q[0]) + abs(p[1] - q[1])


def _focus(name: str, box: Box, style: ReadableStyle) -> tuple[Focus, bool]:
    scale = min(
        style.viewport_px[0] / max(1, box[2] - box[0]),
        style.viewport_px[1] / max(1, box[3] - box[1]),
    )
    readable = scale * style.text_height >= style.min_text_px
    return Focus(
        name=name, bounds=box, pixels_per_tick=min(scale, style.max_text_px / style.text_height)
    ), readable


def _detail_views(name: str, box: Box, st: ReadableStyle) -> list[Focus]:
    from math import ceil

    view, fits = _focus(name, box, st)
    if fits:
        return [view]
    # Tile very large symbols at the minimum legible text scale.
    w, h = (max(1, pixels * st.text_height // st.min_text_px) for pixels in st.viewport_px)
    nx = max(1, ceil((box[2] - box[0]) / w))
    ny = max(1, ceil((box[3] - box[1]) / h))
    if nx * ny > 4096:
        raise ValueError("detail viewport exceeds the bounded tile count")
    return [
        _focus(
            f"{name}-{col + 1}-{row + 1}",
            (
                box[0] + col * w,
                box[1] + row * h,
                min(box[0] + (col + 1) * w, box[2]),
                min(box[1] + (row + 1) * h, box[3]),
            ),
            st,
        )[0]
        for row in range(ny)
        for col in range(nx)
    ]


def _electrical(cell: Circuit) -> str:

    # Include interface order, master, sizing, stimulus and every link; omit presentation.
    data = cell.model_dump(
        mode="json", exclude={"readability", "symbol", "wires", "instances", "ports"}
    )
    data["ports"] = [p.model_dump(mode="json", exclude={"origin"}) for p in cell.ports]
    data["instances"] = [i.model_dump(mode="json", exclude={"placement"}) for i in cell.instances]
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _route(
    start: XY,
    targets: set[XY],
    xs: Sequence[int],
    ys: Sequence[int],
    blocked: set[XY],
    used: dict[XY, dict[str, set[XY]]],
    net: str,
) -> list[XY]:
    """Search compressed rectilinear tracks. A foreign wire can only be crossed straight through."""
    start_state = (start, 0)
    queue = [(0, 0, start_state)]
    previous: dict[tuple[XY, int], tuple[XY, int]] = {}
    costs = {start_state: 0}
    while queue:
        _, cost, state = heapq.heappop(queue)
        p, incoming = state
        if cost != costs[state]:
            continue
        if p in targets:
            path = [p]
            while state in previous:
                state = previous[state]
                path.append(state[0])
            return list(reversed(path))
        foreign = used.get(p, {})
        for dx, dy, axis in ((-1, 0, 1), (1, 0, 1), (0, -1, 2), (0, 1, 2)):
            q = p[0] + dx, p[1] + dy
            if not (0 <= q[0] < len(xs) and 0 <= q[1] < len(ys)) or q in blocked:
                continue
            if any(n != net for n in foreign) and incoming != axis:
                continue
            others = [ends for n, ends in used.get(q, {}).items() if n != net]
            if others and (
                len(others) != 1
                or len(others[0]) != 2
                or not all((end[0] == q[0] if axis == 1 else end[1] == q[1]) for end in others[0])
            ):
                continue
            next_cost = (
                cost
                + abs(xs[p[0]] - xs[q[0]])
                + abs(ys[p[1]] - ys[q[1]])
                + (8 if incoming not in (0, axis) else 0)
                + (48 if others else 0)
            )
            next_state = (q, axis)
            if next_cost >= costs.get(next_state, 2**62):
                continue
            costs[next_state] = next_cost
            previous[next_state] = state
            heapq.heappush(queue, (next_cost, next_cost, next_state))
    raise ValueError(f"no isolated Manhattan path for {net}")


def _text_width(text: str, height: int) -> int:
    # A full em per ASCII glyph including the stroke margin is conservative for stick text.
    return (len(text) + 1) * height


def plan_readable(cell: Circuit, profile: Readability) -> Drawing:
    # Cache geometry only. An electrical result still needs saved/netlisted native evidence.
    return _cached_plan(
        cell.model_dump_json(exclude={"readability"}), profile.model_dump_json()
    ).model_copy(deep=True)


@lru_cache(maxsize=16)
def _cached_plan(cell_json: str, profile_json: str) -> Drawing:
    from cadence_mcp_bridge.research_circuit import Circuit

    cell = Circuit.model_validate_json(cell_json)
    profile = Readability.model_validate_json(profile_json)
    if cell.wires or any(i.placement.orientation != "R0" for i in cell.instances):
        raise ValueError("readable planner expects R0 and owns all wire geometry")
    frames = {f.master: f for f in profile.symbols}
    slots = {s.instance: s for s in profile.slots}
    if (
        len(frames) != len(profile.symbols)
        or set(frames) != {_master(i, slots.get(i.name)) for i in cell.instances}
        or set(slots) != {i.name for i in cell.instances}
        or len(slots) != len(profile.slots)
        or len({(s.column, s.row) for s in slots.values()}) != len(slots)
    ):
        raise ValueError("display slots or measured master set do not match circuit")
    if set(profile.port_sides) != {p.name for p in cell.ports} or not set(
        profile.label_nets
    ) <= set(cell.nets):
        raise ValueError("port edge or label net does not match circuit")
    st = profile.style
    pad = st.clearance
    h = st.text_height
    longest = max(_text_width(n, h) for n in tuple(cell.nets) + tuple(slots))
    side_extent = max(abs(v) for f in frames.values() for v in f.bbox)
    pitch = 2 * (side_extent + longest + 3 * pad + h)
    origins = {
        s.instance: (s.column * pitch, -s.row * (2 * side_extent + 8 * pad + 5 * h))
        for s in slots.values()
    }
    obstacles = []
    instance_boxes: dict[str, Box] = {}
    group_boxes: dict[str, list[Box]] = defaultdict(list)
    leads: dict[str, list[tuple[XY, XY]]] = defaultdict(list)
    for inst in cell.instances:
        frame = frames[_master(inst, slots[inst.name])]
        x, y = origins[inst.name]
        a, b, c, d = frame.bbox
        box = x + a, y + b, x + c, y + d
        instance_boxes[inst.name] = box
        obstacles.append(box)
        group_boxes[slots[inst.name].group].append(box)
        if set(inst.connections) != {pin.terminal for pin in frame.pins}:
            raise ValueError("terminal names differ from measured symbol")
        for pin in frame.pins:
            at = x + pin.at[0], y + pin.at[1]
            end = {
                "left": (box[0] - pad, at[1]),
                "right": (box[2] + pad, at[1]),
                "bottom": (at[0], box[1] - pad),
                "top": (at[0], box[3] + pad),
            }[pin.side]
            leads[inst.connections[pin.terminal]].append((at, end))
    extent = _bounds(obstacles, longest + 4 * pad)
    ports: dict[str, XY] = {}
    for side in ("top", "left", "right", "bottom"):
        side_ports = [p for p in cell.ports if profile.port_sides[p.name] == side]
        for k, port in enumerate(side_ports, 1):
            a, b, c, d = extent
            # Allocate enough independent ports even for high fan-out.
            if side in ("top", "bottom"):
                at = (
                    a + (c - a) * k // (1 + len(side_ports)),
                    d + pad if side == "top" else b - pad,
                )
                end = at[0], d if side == "top" else b
            else:
                at = (
                    c + pad if side == "right" else a - pad,
                    b + (d - b) * k // (1 + len(side_ports)),
                )
                end = c if side == "right" else a, at[1]
            if profile.port_symbol:
                left, bottom, right, top = profile.port_symbol.bbox
                direction = {"top": (0, -1), "bottom": (0, 1), "right": (-1, 0), "left": (1, 0)}
                dx, dy = direction[side]
                reach = max(abs(v) for v in profile.port_symbol.bbox) + pad
                end = at[0] + dx * reach, at[1] + dy * reach
                obstacles.append((at[0] + left, at[1] + bottom, at[0] + right, at[1] + top))
            ports[port.name] = at
            leads[port.net].append((at, end))
    ends = [(n, p, q) for n, rows in leads.items() for p, q in rows]
    for i, (n, p, q) in enumerate(ends):
        if any(_overlap(_segment_box(p, q), _segment_box(r, s)) for _, r, s in ends[i + 1 :]):
            raise ValueError(f"overlapping pin escape for {n}")
    labels = []
    segments = [Segment(net=n, start=p, stop=q) for n, p, q in ends]
    occupied_text: list[Box] = []
    for net in sorted(leads):
        # Each connected tree needs a name, including internal nets without schematic ports.
        islands = leads[net] if net in profile.label_nets else leads[net][:1]
        for start, end in islands:
            ex, ey = end
            width = _text_width(net, h)
            options = (
                ("lowerLeft", (ex, ey + 1, ex + width, ey + h + 1)),
                ("upperLeft", (ex, ey - h - 1, ex + width, ey - 1)),
                ("lowerRight", (ex - width, ey + 1, ex, ey + h + 1)),
                ("upperRight", (ex - width, ey - h - 1, ex, ey - 1)),
            )
            for just, box in options:
                if not any(_overlap(box, b) for b in obstacles + occupied_text) and not any(
                    _overlap(box, _segment_box(p, q)) for _, p, q in ends
                ):
                    occupied_text.append(box)
                    labels.append(
                        Label.model_validate(
                            {
                                "segment": Segment(net=net, start=start, stop=end),
                                "at": end,
                                "bounds": box,
                                "justify": just,
                            }
                        )
                    )
                    break
            else:
                raise ValueError(f"no clear text anchor for {net}")
    tracks_x: set[int] = set()
    tracks_y: set[int] = set()
    # Compress all geometry and neighboring clearance tracks; no iteration per physical tick.
    for box in obstacles + occupied_text + [_segment_box(p, q) for _, p, q in ends]:
        for v in (box[0], box[2]):
            tracks_x.update((v - pad, v - 1, v, v + 1, v + pad))
        for v in (box[1], box[3]):
            tracks_y.update((v - pad, v - 1, v, v + 1, v + pad))
    xs = sorted(tracks_x)
    ys = sorted(tracks_y)
    if len(xs) * len(ys) > 500_000:
        raise ValueError("schematic routing grid exceeds bounded search")
    ix = {v: i for i, v in enumerate(xs)}
    iy = {v: i for i, v in enumerate(ys)}

    def idx(p: XY) -> XY:
        return ix[p[0]], iy[p[1]]

    def point(p: XY) -> XY:
        return xs[p[0]], ys[p[1]]

    blocked: set[XY] = set()
    for a, b, c, d in obstacles + occupied_text + [_segment_box(p, q) for _, p, q in ends]:
        for i in range(ix[a], ix[c] + 1):
            for j in range(iy[b], iy[d] + 1):
                blocked.add((i, j))
    used: dict[XY, dict[str, set[XY]]] = {}

    def add(net: str, p: XY, q: XY) -> None:
        used.setdefault(p, {}).setdefault(net, set()).add(q)
        used.setdefault(q, {}).setdefault(net, set()).add(p)

    for net, rows in sorted(leads.items(), key=lambda kv: (len(kv[1]), kv[0])):
        if net in profile.label_nets or len(rows) < 2:
            continue
        tips = [idx(q) for _, q in rows]
        tree = {tips.pop(0)}
        while tips:
            start = min(tips, key=lambda tip: min(_length(point(tip), point(p)) for p in tree))
            tips.remove(start)
            path = _route(start, tree, xs, ys, blocked - tree, used, net)
            for first, second in zip(path, path[1:], strict=False):
                add(net, first, second)
            # Crossing interiors may not become a shared junction.
            tree.update(p for p in path if len(used.get(p, {})) <= 1)
    crossings = []
    for p, nets in used.items():
        if len(nets) > 1:
            crossings.append(point(p))
    # Merge straight tracks, splitting only at an actual same-net branch or terminal.
    for net, rows in leads.items():
        net_tips = {idx(q) for _, q in rows}

        def stop_vertex(p: XY, net: str = net, terminals: set[XY] = net_tips) -> bool:
            adj = used[p][net]
            return (
                p in terminals
                or len(adj) != 2
                or len({v[0] for v in adj}) == 2
                and len({v[1] for v in adj}) == 2
            )

        for p in sorted(used):
            if net not in used[p] or not stop_vertex(p):
                continue
            for q in sorted(used[p][net]):
                prev = p
                while not stop_vertex(q):
                    (nxt,) = used[q][net] - {prev}
                    prev, q = q, nxt
                if p < q:
                    segments.append(Segment(net=net, start=point(p), stop=point(q)))
    whole = _bounds(
        obstacles + occupied_text + [_segment_box(s.start, s.stop) for s in segments], pad * 2
    )
    overview, fit = _focus("overview", whole, st)
    details = []
    if not fit:
        for name, boxes in sorted(group_boxes.items()):
            view, fits = _focus(name, _bounds(boxes, pad * 3), st)
            if fits:
                details.append(view)
            else:
                for item_name, slot in slots.items():
                    if slot.group == name:
                        details.extend(
                            _detail_views(
                                item_name, _expanded(instance_boxes[item_name], 3 * pad), st
                            )
                        )
    # Include pin leads in junction degree, even when a tree branches at a lead end.
    incidence: dict[tuple[str, XY], int] = defaultdict(int)
    for seg in segments:
        for at in (seg.start, seg.stop):
            incidence[seg.net, at] += 1
    junctions = sorted({at for (_, at), degree in incidence.items() if degree > 2})
    result = Drawing(
        semantic_sha256=_electrical(cell),
        origins=origins,
        ports=ports,
        segments=tuple(segments),
        labels=tuple(labels),
        crossings=tuple(sorted(crossings)),
        junctions=tuple(sorted(junctions)),
        overview=overview,
        details=tuple(details),
        screen_fit=fit,
    )
    from cadence_mcp_bridge.schematic_readability_checks import check_drawing

    check_drawing(cell, profile, result)
    return result


def _num(value: int, grid: str) -> str:
    return number_text(format(Decimal(value) * Decimal(grid), "f"))


def wire_spans(edges: Iterable[Segment]) -> list[tuple[str, int, int, int, int]]:
    """Coordinates of all conductors per electrical net, independent of OA line splitting."""
    spans = []
    for edge in edges:
        x, y = edge.start
        u, v = edge.stop
        if (x == u) == (y == v):
            raise ValueError("unexpected wire geometry")
        spans.append(
            (edge.net, 1, x, min(y, v), max(y, v))
            if x == u
            else (edge.net, 0, y, min(x, u), max(x, u))
        )
    merged: list[tuple[str, int, int, int, int]] = []
    for row in sorted(spans):
        if merged and row[:3] == merged[-1][:3] and row[3] <= merged[-1][4]:
            if row[3] != merged[-1][4]:
                raise ValueError("duplicate or overlapping wire coverage")
            merged[-1] = (*merged[-1][:4], row[4])
        else:
            merged.append(row)
    return merged


def prepare_readable_circuit(cell: Circuit, profile: Readability) -> Circuit:
    """Apply drawing coordinates once. The renderer re-derives and validates all positions."""
    from cadence_mcp_bridge.research_circuit import Circuit, Placement, Point

    drawing = plan_readable(cell, profile)

    def origin(xy: XY) -> Point:
        return Point(x=_num(xy[0], profile.style.grid), y=_num(xy[1], profile.style.grid))

    instances = [
        i.model_copy(update={"placement": Placement(origin=origin(drawing.origins[i.name]))})
        for i in cell.instances
    ]
    ports = [p.model_copy(update={"origin": origin(drawing.ports[p.name])}) for p in cell.ports]
    data = cell.model_dump(mode="json")
    data.update(
        instances=[i.model_dump(mode="json") for i in instances],
        ports=[p.model_dump(mode="json") for p in ports],
        readability=profile.model_dump(mode="json"),
    )
    updated = Circuit.model_validate_json(json.dumps(data))
    if _electrical(updated) != drawing.semantic_sha256:
        raise ValueError("electrical change during presentation planning")
    return updated


def render_routes(cell: Circuit) -> tuple[list[str], list[str]]:
    """Fixed native wire drawing and observations used by both the DUT and bench."""
    from cadence_mcp_bridge.m2_inverter import _quote

    profile = cell.readability
    if profile is None:
        return [], []
    if any(frame.evidence_sha256 is None for frame in profile.symbols):
        raise ValueError("native routes require the retained symbol geometry digest")
    drawing = plan_readable(cell, profile)
    if len(drawing.segments) > 512:
        raise ValueError("routed schematic exceeds the registered reopen wire inventory")
    grid = profile.style.grid

    def pt(p: XY) -> str:
        return f"list({_num(p[0], grid)} {_num(p[1], grid)})"

    def check_coords(p: XY, x: str, y: str) -> None:
        if (_num(p[0], grid), _num(p[1], grid)) != (x, y):
            raise ValueError("stale schematic presentation coordinates")

    for port in cell.ports:
        check_coords(drawing.ports[port.name], port.origin.x, port.origin.y)
    # Native checks are generated from separately validated, bounded literal geometry.
    checks = []
    slots = {s.instance: s for s in profile.slots}
    for inst in cell.instances:
        check_coords(drawing.origins[inst.name], inst.placement.origin.x, inst.placement.origin.y)
        frame = next(f for f in profile.symbols if f.master == _master(inst, slots[inst.name]))
        a, b, c, d = frame.bbox
        checks.append(f"inst=m2Require(car(setof(e cv~>instances e~>name=={_quote(inst.name)})))")
        coords = frame.exact_bbox or tuple(_num(v, grid) for v in (a, b, c, d))
        lo, hi = f"list({coords[0]} {coords[1]})", f"list({coords[2]} {coords[3]})"
        checks.append(f"m2Require(equal(inst~>master~>bBox list({lo} {hi})))")
        for pin in frame.pins:
            checks.append(f"rdContact(inst {_quote(pin.terminal)} {pt(pin.at)})")
    create = checks.copy()
    labels = {(v.segment.net, v.segment.start, v.segment.stop): v for v in drawing.labels}
    height = _num(profile.style.text_height, grid)
    for seg in drawing.segments:
        ends = f"{pt(seg.start)} {pt(seg.stop)}"
        label = labels.get((seg.net, seg.start, seg.stop))
        text = f"{_quote(seg.net)} {_quote(label.justify)}" if label else "nil nil"
        create.append(f"rdWire(cv {ends} {grid} {text} {height})")
    spans = [
        f"list({_quote(net)} {axis} {_num(track, grid)} {_num(lo, grid)} {_num(hi, grid)})"
        for net, axis, track, lo, hi in wire_spans(drawing.segments)
    ]
    points = " ".join(pt(p) for p in drawing.junctions)
    checks.append(f"rdCheckGeometry(cv list({' '.join(spans)}) list({points}))")
    checks.append(
        'm2Require(length(setof(e cv~>shapes e~>layerName=="wire" && e~>purpose=="label"))'
        f"=={len(drawing.labels)})"
    )
    for label in drawing.labels:
        checks.append(
            f"rdCheckText(cv {_quote(label.segment.net)} {pt(label.at)} "
            f"{_quote(label.justify)} {height})"
        )
    return create, checks


def main() -> None:
    """Compile a circuit JSON and reusable style profile into a display plan and circuit."""
    from cadence_mcp_bridge.research_circuit import Circuit, ResearchCircuit

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("circuit", type=Path)
    parser.add_argument("profile", type=Path)
    parser.add_argument("--cell", help="cell name within a complete research definition")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--drawing", required=True, type=Path)
    parser.add_argument(
        "--preview-dir",
        type=Path,
        help="new directory for the scaled host overview and detail SVGs",
    )
    args = parser.parse_args()
    raw = args.circuit.read_bytes()
    definition = ResearchCircuit.model_validate_json(raw) if args.cell else None
    if definition:
        by_name = {c.name: c for c in definition.circuits}
        if args.cell not in by_name:
            parser.error("cell is absent from the definition")
        circuit = by_name[args.cell]
    else:
        circuit = Circuit.model_validate_json(raw)
    profile = Readability.model_validate_json(args.profile.read_bytes())
    styled = prepare_readable_circuit(circuit, profile)
    drawing = plan_readable(styled, profile)
    outputs = (args.output, args.drawing)
    if len({path.resolve() for path in (args.circuit, args.profile, *outputs)}) != 4 or any(
        path.exists() for path in outputs
    ):
        parser.error("output files must be distinct and fresh")
    result = (
        definition.model_copy(
            update={
                "circuits": tuple(styled if c.name == args.cell else c for c in definition.circuits)
            }
        )
        if definition
        else styled
    )
    for path, data in zip(outputs, (result, drawing), strict=True):
        with path.open("x", encoding="utf-8") as out:
            out.write(data.model_dump_json(indent=2) + "\n")
    if args.preview_dir:
        from cadence_mcp_bridge.schematic_readability_preview import write_previews

        write_previews(args.preview_dir, styled, profile, drawing)
    print(
        json.dumps(
            {
                "semantic_sha256": drawing.semantic_sha256,
                "display_sha256": canonical_digest(drawing),
                "segments": len(drawing.segments),
                "crossings": len(drawing.crossings),
                "details": len(drawing.details),
            }
        )
    )


if __name__ == "__main__":
    main()
