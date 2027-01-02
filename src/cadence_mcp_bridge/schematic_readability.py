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
    from cadence_mcp_bridge.schematic_placement import Packing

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


class OverviewLabels(VariableModel):
    """Reserve larger physical text lanes for the named landmarks on a sheet."""

    height: Annotated[int, Field(ge=3, le=24)]
    instances: tuple[Identifier, ...] = ()
    groups: tuple[Identifier, ...] = ()
    ports: tuple[Identifier, ...] = ()


TextWidths = Annotated[
    dict[
        Annotated[str, Field(max_length=256, pattern=r"^[1-9][0-9]*:[ -~]+$")],
        Annotated[int, Field(ge=1, le=4096)],
    ],
    Field(max_length=1024),
]


class Readability(VariableModel):
    schema_version: Literal[1, 2, 3, 4, 5, 6] = 1
    text_widths: TextWidths = Field(default_factory=dict, exclude_if=lambda v: not v)
    style: ReadableStyle = ReadableStyle()
    symbols: Annotated[tuple[SymbolFrame, ...], Field(min_length=1, max_length=128)]
    slots: Annotated[tuple[StageSlot, ...], Field(min_length=1, max_length=128)]
    port_sides: dict[Identifier, Side] = Field(default_factory=dict)
    label_nets: tuple[Identifier, ...] = ()
    passive_values: bool = Field(default=False, exclude_if=lambda value: not value)
    prefer_direct_wires: bool = Field(default=False, exclude_if=lambda value: not value)
    overview_labels: OverviewLabels | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    port_symbol: SymbolFrame | None = None
    mirrored_y: tuple[Identifier, ...] = Field(default=(), exclude_if=lambda v: not v)
    port_anchors: dict[Identifier, Identifier] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )

    @model_validator(mode="after")
    def measured_bounds(self) -> Self:
        from math import ceil, floor

        if self.text_widths and self.schema_version < 4:
            raise ValueError("measured text widths require adaptive placement")
        if self.passive_values and self.schema_version < 3:
            raise ValueError("passive value lanes require the compact typed display")
        if self.prefer_direct_wires and self.schema_version < 3:
            raise ValueError("pin-aligned routing requires the compact typed display")
        if spec := self.overview_labels:
            lists = (
                (spec.instances, {slot.instance for slot in self.slots}),
                (spec.groups, {slot.group for slot in self.slots}),
                (spec.ports, set(self.port_sides)),
            )
            if (
                self.schema_version < 3
                or not any(names for names, _ in lists)
                or any(
                    len(set(names)) != len(names) or not set(names) <= allowed
                    for names, allowed in lists
                )
            ):
                raise ValueError(
                    "overview labels must name distinct existing compact-sheet landmarks"
                )
        if self.mirrored_y and (
            self.schema_version < 3
            or len(self.mirrored_y) != len(set(self.mirrored_y))
            or not set(self.mirrored_y) <= {s.instance for s in self.slots}
        ):
            raise ValueError("MY orientation requires named compact profile slots")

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


class Annotation(VariableModel):
    role: Literal["instance", "dimensions", "value", "group", "port"]
    name: Identifier
    text: str | None = Field(default=None, exclude_if=lambda value: value is None)
    at: XY
    bounds: Box
    height: int

    @property
    def native_role(self) -> str:
        # Only legacy dimensions are dynamically formatted by the CDF helper.
        return "mosSize" if self.role == "dimensions" and self.text else self.role


class OverviewEstimate(VariableModel):
    canvas_px: tuple[int, int]
    instance_label_height_px: float
    shortest_mos_drain_source_span_px: float | None


class ColumnGap(VariableModel):
    left: int
    right: int
    pitch_ticks: float
    width_ticks: int
    ratio: float
    tracks: int
    extra_ticks: int
    reason: str | None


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
    annotations: tuple[Annotation, ...] = Field(default=(), exclude_if=lambda v: not v)
    orientations: dict[str, Literal["R0", "MY"]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    column_spacing: tuple[ColumnGap, ...] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    overview_estimate: OverviewEstimate | None = Field(default=None, exclude_if=lambda v: v is None)


def _master(inst: Instance, slot: StageSlot | None = None) -> str:
    from cadence_mcp_bridge.research_circuit import (
        Capacitor,
        Child,
        CurrentSource,
        Mos,
        Resistor,
        VoltageSource,
        passive_mapping,
    )

    if slot and slot.source_symbol:
        if not isinstance(inst, VoltageSource) or inst.pulse:
            raise ValueError("source symbol hint requires a fixed voltage primitive")
        return f"analogLib/{slot.source_symbol}/symbol"

    if isinstance(inst, Mos):
        return f"{inst.master.library}/{inst.master.cell}/{inst.master.view}"
    if isinstance(inst, Child):
        return f"@owned/{inst.circuit}/symbol"
    if isinstance(inst, (Capacitor, Resistor, CurrentSource)):
        return f"analogLib/{passive_mapping(inst)[0]}/symbol"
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
    incoming_axis: int = 0,
    finish_axis: int = 0,
) -> list[XY]:
    """Search compressed rectilinear tracks. A foreign wire can only be crossed straight through."""
    start_state = (start, incoming_axis)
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
                + ((16 if incoming_axis else 8) if incoming not in (0, axis) else 0)
                + (16 if q in targets and finish_axis not in (0, axis) else 0)
                + ((72 if incoming_axis else 48) if others else 0)
            )
            next_state = (q, axis)
            if next_cost >= costs.get(next_state, 2**62):
                continue
            costs[next_state] = next_cost
            previous[next_state] = state
            heapq.heappush(queue, (next_cost, next_cost, next_state))
    from cadence_mcp_bridge.schematic_placement import Congestion

    raise Congestion(f"no isolated Manhattan path for {net}", (xs[start[0]], ys[start[1]]))


def _text_width(text: str, height: int) -> int:
    # A full em per ASCII glyph including the stroke margin is conservative for stick text.
    return (len(text) + 1) * height


def display_frame(frame: SymbolFrame, mirrored: bool) -> SymbolFrame:
    """Transform the captured R0 master locally. Instantiation supplies translation."""
    if not mirrored:
        return frame
    terminals = {p.terminal for p in frame.pins}
    if terminals != {"D", "G", "S", "B"}:
        raise ValueError("only measured four-terminal MOS masters support MY")
    a, b, c, d = frame.bbox
    exact = frame.exact_bbox
    swap: dict[Side, Side] = {"left": "right", "right": "left", "top": "top", "bottom": "bottom"}
    return frame.model_copy(
        update={
            "bbox": (-c, b, -a, d),
            "exact_bbox": (
                number_text(str(-Decimal(exact[2]))),
                exact[1],
                number_text(str(-Decimal(exact[0]))),
                exact[3],
            )
            if exact
            else None,
            "pins": tuple(
                p.model_copy(update={"at": (-p.at[0], p.at[1]), "side": swap[p.side]})
                for p in frame.pins
            ),
        }
    )


def passive_text(inst: Instance) -> str | None:
    """Use electrical SI values for visible notes, with no loss of precision."""
    from cadence_mcp_bridge.research_circuit import Capacitor, Resistor

    if isinstance(inst, Capacitor):
        value, prefix, unit = Decimal(inst.capacitance_f), "C", "F"
    elif isinstance(inst, Resistor):
        value, prefix, unit = Decimal(inst.resistance_ohm), "R", "ohm"
    else:
        return None
    scales = {
        -18: "a",
        -15: "f",
        -12: "p",
        -9: "n",
        -6: "u",
        -3: "m",
        0: "",
        3: "k",
        6: "M",
        9: "G",
        12: "T",
    }
    exponent = (value.adjusted() // 3) * 3
    sign, digits, raw_exponent = value.as_tuple()
    if exponent in scales and isinstance(raw_exponent, int):
        mantissa = Decimal((sign, digits, raw_exponent - exponent))
        return f"{prefix}={number_text(format(mantissa, 'f'))} {scales[exponent]}{unit}"
    return f"{prefix}={value} {unit}"


def _compact_origins(
    cell: Circuit,
    profile: Readability,
    frames: dict[str, SymbolFrame],
    slots: dict[str, StageSlot],
    packing: Packing | None = None,
) -> dict[str, XY]:
    """Size each column and row using only its occupants and their visible annotation lane."""
    from cadence_mcp_bridge.research_circuit import Mos

    columns: dict[int, list[Box]] = defaultdict(list)
    rows: dict[int, list[Box]] = defaultdict(list)
    families: dict[int, set[str]] = defaultdict(set)
    shifts = {}
    prior_in_column: dict[int, tuple[int, dict[str, set[int]]]] = {}
    for inst in sorted(cell.instances, key=lambda i: (slots[i.name].column, slots[i.name].row)):
        slot = slots[inst.name]
        frame = frames[_master(inst, slot)]
        mirrored = inst.name in profile.mirrored_y
        displayed = display_frame(frame, mirrored)
        a, b, c, d = displayed.bbox
        shift = 0
        if mirrored:
            pins = {p.terminal: p.at for p in frame.pins}
            if pins["D"][0] != pins["S"][0]:
                raise ValueError("cannot align a mirrored stack with offset drain and source")
            shift = 2 * pins["D"][0]
        if profile.prefer_direct_wires:
            above = prior_in_column.get(slot.column)
            if above and above[0] + 1 == slot.row:
                deltas = {
                    x - pin.at[0]
                    for pin in displayed.pins
                    if pin.side == "top"
                    for x in above[1].get(inst.connections[pin.terminal], set())
                }
                if len(deltas) == 1:
                    shift = next(iter(deltas))
            bottom_contacts: dict[str, set[int]] = defaultdict(set)
            for pin in displayed.pins:
                if pin.side == "bottom":
                    bottom_contacts[inst.connections[pin.terminal]].add(pin.at[0] + shift)
            prior_in_column[slot.column] = slot.row, bottom_contacts
        shifts[inst.name] = shift
        if packing is not None:
            continue
        # Frozen v2/v3 layout. Its CDF-generated dimensions have a fixed upper bound.
        spec = profile.overview_labels
        id_height = spec.height if spec and inst.name in spec.instances else 3
        text_top = max(d, id_height + 3)
        lane = max(24 if isinstance(inst, Mos) else 0, _text_width(inst.name, id_height))
        if spec and slot.group in spec.groups:
            lane = max(lane, _text_width(slot.group, spec.height))
            text_top += 2 + spec.height
        value = passive_text(inst) if profile.passive_values else None
        if value:
            lane = max(lane, _text_width(value, profile.style.text_height))
        box = (
            a + shift,
            min(b, -4 - (profile.style.text_height if value else 0)),
            c + shift + 2 + lane,
            text_top,
        )
        columns[slot.column].append(box)
        rows[slot.row].append(box)
        families[slot.row].add(slot.group)

    if packing is not None:
        return packing.origins(cell, profile, frames, slots, shifts)
    xs, ys = {}, {}
    right = None
    for column, boxes in sorted(columns.items()):
        lft, _, rgt, _ = _bounds(boxes)
        xs[column] = 0 if right is None else right - lft + 6 * profile.style.clearance + 2
        right = xs[column] + rgt
    bottom = None
    previous: set[str] = set()
    for row, boxes in sorted(rows.items()):
        _, bot, _, top = _bounds(boxes)
        clearance = (5 if previous & families[row] else 8) * profile.style.clearance
        ys[row] = 0 if bottom is None else bottom - top - clearance
        bottom = ys[row] + bot
        previous = families[row]
    return {name: (xs[s.column] + shifts[name], ys[s.row]) for name, s in slots.items()}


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
    if profile.schema_version >= 6:
        from cadence_mcp_bridge.schematic_routing import best_drawing

        return best_drawing(cell, profile)
    if profile.schema_version < 4:
        return _draw(cell, profile, None)
    from cadence_mcp_bridge.schematic_placement import Congestion, Packing

    packing = Packing()
    for attempt in range(33):
        try:
            result = _draw(cell, profile, packing)
            break
        except Congestion as exc:
            if attempt == 32 or not packing.relax(exc):
                raise ValueError(
                    f"cannot compact {cell.name} after {attempt} local expansions: {exc}"
                ) from exc
    # A later reroute can release tracks at an earlier cut. Take back any
    # spare ticks, keeping both sides of a symmetric bank locked together.
    for key in sorted(packing.extra):
        if key > packing.partner.get(key, key):
            continue
        while packing.extra[key] and packing.spare(key, result.segments):
            saved_spans = packing.spans.copy()
            packing.adjust(key, -1)
            try:
                candidate = _draw(cell, profile, packing)
            except ValueError:
                packing.adjust(key, 1)
                packing.spans = saved_spans
                break
            result = candidate
    return result


def _route_leads(
    leads: dict[str, list[tuple[XY, XY]]],
    obstacles: list[Box],
    pad: int,
    label_nets: tuple[str, ...],
    compact: bool,
    rail_ports: dict[str, tuple[str, XY]],
    rail_sources: dict[tuple[str, str], list[XY]],
    local_ties: dict[str, list[tuple[XY, XY]]],
    buses: dict[str, tuple[XY, XY]] | None = None,
    *,
    packing: Packing | None = None,
) -> tuple[list[Segment], list[XY], list[XY]]:
    """Route terminal escapes around symbol and text bounds on either host plan."""
    ends = [(n, p, q) for n, rows in leads.items() for p, q in rows]
    segments = [Segment(net=n, start=p, stop=q) for n, p, q in ends]
    buses = buses or {}
    boxes = obstacles + [_segment_box(p, q) for _, p, q in ends]
    tracks_x: set[int] = set()
    tracks_y: set[int] = set()
    # Compress all geometry and neighboring clearance tracks; no iteration per physical tick.
    for box in boxes + [_segment_box(p, q) for p, q in buses.values()]:
        for v in (box[0], box[2]):
            tracks_x.update((v - pad, v - 1, v, v + 1, v + pad))
        for v in (box[1], box[3]):
            tracks_y.update((v - pad, v - 1, v, v + 1, v + pad))
    if packing is not None:
        # Each one-tick expansion must add usable routing capacity, including
        # inside a gap whose edge coordinates have already been compressed.
        for key, count in packing.extra.items():
            center = packing.cuts[key]
            tracks = tracks_x if key[0] == 0 else tracks_y
            tracks.update(range(center - count // 2, center + (count + 1) // 2))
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
    for a, b, c, d in boxes:
        for i in range(ix[a], ix[c] + 1):
            for j in range(iy[b], iy[d] + 1):
                blocked.add((i, j))
    used: dict[XY, dict[str, set[XY]]] = {}

    def add(net: str, p: XY, q: XY) -> None:
        used.setdefault(p, {}).setdefault(net, set()).add(q)
        used.setdefault(q, {}).setdefault(net, set()).add(p)

    for net, rows in sorted(
        leads.items(),
        key=lambda kv: (kv[0] not in buses, kv[0] not in rail_ports, len(kv[1]), kv[0]),
    ):
        if net in label_nets or (len(rows) < 2 and net not in buses):
            continue
        directions = (
            {idx(q): 1 if p[1] == q[1] else 2 for p, q in rows}
            if packing and packing.optimize
            else {}
        )
        tips = [idx(q) for _, q in rows]
        rail = rail_ports.get(net)
        source_tips = sorted(rail_sources[net, rail[0]]) if rail else []
        if net in buses:
            left, right = (idx(p) for p in buses[net])
            chain = [(col, left[1]) for col in range(left[0], right[0] + 1)]
            tree = set(chain)
            if tree & blocked:
                raise ValueError("documentation rail intersects reserved geometry")
            for first, second in zip(chain, chain[1:], strict=False):
                add(net, first, second)
        elif rail and len(source_tips) > 1 and source_tips[0][0] != source_tips[-1][0]:
            # Connect both ends of a continuous power rail to real device terminals.
            # The centered port may form a true junction in the middle of the rail.
            mid = idx(rail[1])
            left_tip, right_tip = idx(source_tips[0]), idx(source_tips[-1])
            chain = [(col, mid[1]) for col in range(left_tip[0], right_tip[0] + 1)]
            tree = set(chain)
            if (tree - {mid}) & blocked:
                raise ValueError("power rail intersects reserved geometry")
            for first, second in zip(chain, chain[1:], strict=False):
                add(net, first, second)
            for tip, endpoint in ((left_tip, chain[0]), (right_tip, chain[-1])):
                path = _route(tip, {endpoint}, xs, ys, (blocked | tree) - {endpoint}, used, net)
                for first, second in zip(path, path[1:], strict=False):
                    add(net, first, second)
                tree.update(path)
            tips = [tip for tip in tips if tip not in tree]
        else:
            tree = {tips.pop(0)}
        lead_ends = {idx(q) for _, q in rows}
        while tips:
            # An existing pin lead contributes one incident edge even before schCreateWire.
            # Attach new branches at available T vertices. Cadence flags a four-arm solder dot.
            targets = (
                {p for p in tree if len(used.get(p, {}).get(net, set())) + int(p in lead_ends) < 3}
                if compact
                else tree
            )
            if not targets:
                raise ValueError(f"no free branch vertex on {net}")
            start = min(tips, key=lambda tip: min(_length(point(tip), point(p)) for p in targets))
            pairs = [
                (idx(body), idx(source))
                for body, source in local_ties[net]
                if idx(body) in tips and idx(source) in targets
            ]
            path = []
            for body, source in pairs:
                # A local body tie shares its own source contact. Keep it local only if an
                # obstacle-safe shortest path exists; otherwise use the normal rail router.
                try:
                    direct = _route(body, {source}, xs, ys, (blocked | tree) - {source}, used, net)
                except ValueError:
                    continue
                if sum(
                    _length(point(a), point(b)) for a, b in zip(direct, direct[1:], strict=False)
                ) == _length(point(body), point(source)):
                    start, path = body, direct
                    break
            if not path:
                path = _route(
                    start,
                    targets,
                    xs,
                    ys,
                    (blocked | (tree - targets)) - targets,
                    used,
                    net,
                    directions.get(start, 0),
                    directions.get(next(iter(targets)), 0) if len(tree) == 1 else 0,
                )
            tips.remove(start)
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
    # Include pin leads in junction degree, even when a tree branches at a lead end.
    incidence: dict[tuple[str, XY], int] = defaultdict(int)
    for seg in segments:
        for at in (seg.start, seg.stop):
            incidence[seg.net, at] += 1
    junctions = sorted({at for (_, at), degree in incidence.items() if degree > 2})
    return segments, crossings, junctions


def _draw(cell: Circuit, profile: Readability, packing: Packing | None) -> Drawing:
    from cadence_mcp_bridge.schematic_placement import Congestion, block_views, place_notes, width

    if cell.wires or any(
        i.placement.orientation != "R0"
        and not (i.placement.orientation == "MY" and i.name in profile.mirrored_y)
        for i in cell.instances
    ):
        raise ValueError("unregistered schematic orientation or explicit wire geometry")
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
    compact = profile.schema_version >= 2
    if compact:
        origins = _compact_origins(cell, profile, frames, slots, packing)
    if not set(profile.port_anchors) <= set(profile.port_sides) or not set(
        profile.port_anchors.values()
    ) <= set(slots):
        raise ValueError("unregistered port placement anchor")
    obstacles = []
    annotations: list[Annotation] = []

    def annotate(
        role: Literal["instance", "dimensions", "value", "group", "port"],
        name: str,
        x: int,
        y: int,
        width: int,
        height: int,
        text: str | None = None,
    ) -> None:
        bounds = x, y, x + width, y + height
        obstacles.append(bounds)
        annotations.append(
            Annotation(role=role, name=name, at=(x, y), bounds=bounds, height=height, text=text)
        )

    instance_boxes: dict[str, Box] = {}
    group_boxes: dict[str, list[Box]] = defaultdict(list)
    leads: dict[str, list[tuple[XY, XY]]] = defaultdict(list)
    rail_sources: dict[tuple[str, str], list[XY]] = defaultdict(list)
    rail_ports: dict[str, tuple[str, XY]] = {}
    local_ties: dict[str, list[tuple[XY, XY]]] = defaultdict(list)
    bulk: list[tuple[str, XY]] = []
    for inst in cell.instances:
        frame = display_frame(
            frames[_master(inst, slots[inst.name])], inst.name in profile.mirrored_y
        )
        x, y = origins[inst.name]
        a, b, c, d = frame.bbox
        box = x + a, y + b, x + c, y + d
        instance_boxes[inst.name] = box
        obstacles.append(box)
        group_boxes[slots[inst.name].group].append(box)
        if compact and packing is None:
            from cadence_mcp_bridge.research_circuit import Mos

            spec = profile.overview_labels
            size = spec.height if spec and inst.name in spec.instances else 3
            annotate("instance", inst.name, box[2] + 2, y + 2, _text_width(inst.name, size), size)
            if isinstance(inst, Mos):
                annotate("dimensions", inst.name, box[2] + 2, y - 4, 24, 1)
            elif profile.passive_values and (value := passive_text(inst)):
                annotate("value", inst.name, box[2] + 2, y - 4 - h, _text_width(value, h), h, value)
        if set(inst.connections) != {pin.terminal for pin in frame.pins}:
            raise ValueError("terminal names differ from measured symbol")
        mos = inst.kind in ("nmos", "pmos")
        tips_by_pin = {}
        for pin in frame.pins:
            at = x + pin.at[0], y + pin.at[1]
            # The first clear track outside a same-net body pin can connect to its own
            # source below the glyph before reaching the adjacent name/dimension lane.
            side_pad = (
                1
                if profile.prefer_direct_wires
                and pin.terminal == "B"
                and inst.connections.get("S") == inst.connections["B"]
                else pad
            )
            # A diode-connected gate bus needs a clear track beyond the
            # parallel drain tips. Avoid a one-tick dogleg around each tip.
            if (
                profile.schema_version >= 6
                and mos
                and pin.terminal == "D"
                and inst.connections.get("G") == inst.connections["D"]
            ):
                side_pad += 1
            vertical_pad = side_pad if profile.schema_version >= 6 else pad
            end = {
                "left": (box[0] - side_pad, at[1]),
                "right": (box[2] + side_pad, at[1]),
                "bottom": (at[0], box[1] - vertical_pad),
                "top": (at[0], box[3] + vertical_pad),
            }[pin.side]
            leads[inst.connections[pin.terminal]].append((at, end))
            tips_by_pin[pin.terminal] = end
            if pin.side in ("top", "bottom"):
                rail_sources[inst.connections[pin.terminal], pin.side].append(end)
        if (
            profile.prefer_direct_wires
            and (profile.schema_version < 6 or mos)
            and "B" in tips_by_pin
            and inst.connections["B"] == inst.connections.get("S")
        ):
            local_ties[inst.connections["B"]].append((tips_by_pin["B"], tips_by_pin["S"]))
        elif mos and "B" in tips_by_pin:
            bulk.append((inst.connections["B"], tips_by_pin["B"]))
    if compact and packing is None:
        for group, boxes in sorted(group_boxes.items()):
            # Use the leftmost member on the group's top row. Keep its annotation in the
            # right-hand lane and clear of the vertical source/drain terminal.
            a, b, c, d = min(boxes, key=lambda box: (-box[3], box[0]))
            right_lane = [
                n.bounds[3]
                for n in annotations
                if n.role == "instance" and n.at[0] == c + 2 and slots[n.name].group == group
            ]
            spec = profile.overview_labels
            size = spec.height if spec and group in spec.groups else 2
            annotate("group", group, c + 2, max(d, *right_lane) + 2, _text_width(group, size), size)
    margin = (5 * pad + 3) if compact else longest + 4 * pad
    if packing is not None:
        margin = (
            2 * pad
            + 3
            + (max(abs(v) for v in profile.port_symbol.bbox) if profile.port_symbol else 0)
        )
    extent = _bounds(obstacles, margin)
    ports: dict[str, XY] = {}
    aligned: dict[str, int] = {}
    if profile.schema_version >= 6:
        from cadence_mcp_bridge.schematic_routing import port_tracks

        aligned = port_tracks(cell, profile, leads, rail_sources, bulk, pad)
    for side in ("top", "left", "right", "bottom"):
        side_ports = [p for p in cell.ports if profile.port_sides[p.name] == side]
        for k, port in enumerate(side_ports, 1):
            a, b, c, d = extent
            if profile.schema_version >= 5 and side in ("top", "bottom"):
                # Keep the continuous supply track clear of the two-line caption.
                tips = rail_sources[port.net, side]
                if len({x for x, _ in tips}) > 1:
                    spec = profile.overview_labels
                    height = spec.height if spec and spec.instances else 3
                    # The margin already provides two clearances plus the
                    # line gap and attachment. Preserve one clearance at the rail.
                    room = max(0, height + h - pad)
                    b -= room
                    d += room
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
            if compact and port.name in profile.port_anchors:
                px, py = origins[profile.port_anchors[port.name]]
                if side in ("left", "right"):
                    at, end = (at[0], py), (end[0], py)
                else:
                    at, end = (px, at[1]), (px, end[1])
            elif port.name in aligned:
                track = aligned[port.name]
                if side in ("left", "right"):
                    at, end = (at[0], track), (end[0], track)
                else:
                    at, end = (track, at[1]), (track, end[1])
            elif profile.prefer_direct_wires and len(side_ports) == 1 and side in ("left", "right"):
                # Launch the port onto the clear gap between two vertically facing contacts.
                above = rail_sources[port.net, "bottom"]
                below = rail_sources[port.net, "top"]
                gaps = sorted(
                    (y - v, (y + v) // 2) for x, y in above for u, v in below if x == u and y > v
                )
                if gaps:
                    at = (at[0], gaps[0][1])
                    end = (end[0], at[1])
            if profile.port_symbol:
                left, bottom, right, top = profile.port_symbol.bbox
                direction = {"top": (0, -1), "bottom": (0, 1), "right": (-1, 0), "left": (1, 0)}
                dx, dy = direction[side]
                reach = max(abs(v) for v in profile.port_symbol.bbox) + pad
                end = at[0] + dx * reach, at[1] + dy * reach
                obstacles.append((at[0] + left, at[1] + bottom, at[0] + right, at[1] + top))
            ports[port.name] = at
            leads[port.net].append((at, end))
            if compact and side in ("top", "bottom"):
                rail_ports[port.net] = side, end
            if compact:
                spec = profile.overview_labels
                port_h = spec.height if spec and port.name in spec.ports else 3
                size = (
                    width(profile, port.name, port_h) if packing else _text_width(port.name, port_h)
                )
                nx = at[0] + 3 if side != "left" else at[0] - size - 3
                annotate(
                    "port",
                    port.name,
                    nx,
                    at[1] + (-3 - port_h if side == "bottom" else 3),
                    size,
                    port_h,
                )
    ends = [(n, p, q) for n, rows in leads.items() for p, q in rows]
    for i, (n, p, q) in enumerate(ends):
        if any(_overlap(_segment_box(p, q), _segment_box(r, s)) for _, r, s in ends[i + 1 :]):
            raise Congestion(f"overlapping pin escape for {n}", q)
    labels = []
    occupied_text: list[Box] = []
    for net in sorted(leads):
        # Each connected tree needs a name, including internal nets without schematic ports.
        if (
            profile.prefer_direct_wires
            and net not in profile.label_nets
            and any(p.name == p.net == net for p in cell.ports)
        ):
            continue
        alternate_anchors = profile.schema_version >= 3 and net not in profile.label_nets
        islands = leads[net] if net in profile.label_nets or alternate_anchors else leads[net][:1]
        for start, end in islands:
            ex, ey = end
            label_width = width(profile, net, h) if packing else _text_width(net, h)
            options = (
                ("lowerLeft", (ex, ey + 1, ex + label_width, ey + h + 1)),
                ("upperLeft", (ex, ey - h - 1, ex + label_width, ey - 1)),
                ("lowerRight", (ex - label_width, ey + 1, ex, ey + h + 1)),
                ("upperRight", (ex - label_width, ey - h - 1, ex, ey - 1)),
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
                if alternate_anchors and end != islands[-1][1]:
                    continue
                raise Congestion(f"no clear text anchor for {net}", end)
            if alternate_anchors:
                break
    wires_first = packing is not None and packing.wires_first
    corridors: list[Box] = []
    if profile.schema_version >= 6:
        from cadence_mcp_bridge.schematic_routing import bulk_corridors, check_bulk

        drops = [
            pair
            for net, pairs in local_ties.items()
            if net not in profile.label_nets
            for pair in pairs
        ]
        bulk = [(n, p) for n, p in bulk if n not in profile.label_nets]
        corridors = bulk_corridors(drops, rail_ports, bulk)
    if profile.schema_version >= 5 and not wires_first:
        from cadence_mcp_bridge.schematic_placement import place_captions

        reserves, captions = place_captions(
            cell,
            profile,
            instance_boxes,
            slots,
            obstacles + occupied_text + corridors + [_segment_box(p, q) for _, p, q in ends],
        )
        annotations.extend(captions)
        obstacles.extend(reserves)
    segments, crossings, junctions = _route_leads(
        leads,
        obstacles + occupied_text,
        pad,
        profile.label_nets,
        compact,
        rail_ports,
        rail_sources,
        local_ties,
        packing=packing,
    )
    if profile.schema_version >= 6:
        check_bulk(segments, drops, rail_ports, bulk)
        if wires_first:
            from cadence_mcp_bridge.schematic_placement import place_captions

            reserves, captions = place_captions(
                cell,
                profile,
                instance_boxes,
                slots,
                obstacles + occupied_text + [_segment_box(s.start, s.stop) for s in segments],
            )
            annotations.extend(captions)
            obstacles.extend(reserves)
    if packing is not None:
        placed_notes = place_notes(
            cell,
            profile,
            instance_boxes,
            slots,
            obstacles + occupied_text + [_segment_box(s.start, s.stop) for s in segments],
        )
        annotations.extend(placed_notes)
        obstacles.extend(n.bounds for n in placed_notes)
    whole = _bounds(
        obstacles + occupied_text + [_segment_box(s.start, s.stop) for s in segments], pad * 2
    )
    overview, fit = _focus("overview", whole, st)
    estimate = None
    if compact:
        measured_mos_spans = []
        for frame in frames.values():
            pins = {pin.terminal: pin.at for pin in frame.pins}
            if {"D", "G", "S", "B"} == set(pins):
                measured_mos_spans.append(_length(pins["D"], pins["S"]) * overview.pixels_per_tick)
        id_height = (
            min(n.height for n in annotations if n.role == "instance") * overview.pixels_per_tick
        )
        shortest = min(measured_mos_spans) if measured_mos_spans else None
        estimate = OverviewEstimate(
            canvas_px=st.viewport_px,
            instance_label_height_px=id_height,
            shortest_mos_drain_source_span_px=shortest,
        )
        fit = id_height >= st.min_text_px and (shortest is None or shortest >= 24)
    details = []
    if packing is not None:
        fit = (
            fit
            and all(
                min(b[2] - b[0], b[3] - b[1]) * overview.pixels_per_tick >= 24
                for b in instance_boxes.values()
            )
            and all(
                n.height * overview.pixels_per_tick >= st.min_text_px
                for n in annotations
                if profile.schema_version >= 5 or n.role != "dimensions"
            )
        )
        details = block_views(profile, instance_boxes, annotations, fit)
    elif compact:
        for name, boxes in sorted(group_boxes.items()):
            related = [
                note.bounds
                for note in annotations
                if note.name == name or (note.name in slots and slots[note.name].group == name)
            ]
            details.append(_focus(name, _bounds(boxes + related, pad * 3), st)[0])
    elif not fit:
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
        annotations=tuple(annotations),
        orientations={s: ("MY" if s in profile.mirrored_y else "R0") for s in slots}
        if profile.schema_version >= 3
        else {},
        overview_estimate=estimate,
        column_spacing=packing.report(tuple(segments)) if packing else None,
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
        i.model_copy(
            update={
                "placement": Placement(
                    origin=origin(drawing.origins[i.name]),
                    orientation=drawing.orientations.get(i.name, "R0"),
                )
            }
        )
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
        if profile.schema_version >= 3:
            orientation = drawing.orientations[inst.name]
            if inst.placement.orientation != orientation:
                raise ValueError("stale schematic presentation orientation")
            physical = display_frame(frame, orientation == "MY")
            x, y = drawing.origins[inst.name]
            checks.append(f"m2Require(inst~>orient=={_quote(orientation)})")
            lo_x, lo_y, hi_x, hi_y = physical.exact_bbox or tuple(
                _num(v, grid) for v in physical.bbox
            )
            ax, ay = Decimal(_num(x, grid)), Decimal(_num(y, grid))
            box = (
                f"list(list({ax + Decimal(lo_x):f} {ay + Decimal(lo_y):f}) "
                f"list({ax + Decimal(hi_x):f} {ay + Decimal(hi_y):f}))"
            )
            checks.append(f"rdWorldBounds(inst {box})")
            for pin in physical.pins:
                at = pt((x + pin.at[0], y + pin.at[1]))
                checks.append(f"rdWorldContact(inst {_quote(pin.terminal)} {at})")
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
    for note in drawing.annotations:
        label_text = _quote(note.text or note.name)
        args = f"cv {_quote(note.native_role)} {label_text} {pt(note.at)} {_num(note.height, grid)}"
        create.append(f"rdNote({args})")
        checks.append(f"rdCheckNote({args})")
    if drawing.annotations:
        checks.append(
            "m2Require(length(setof(e cv~>shapes e~>readableNoteRole))"
            f"=={len(drawing.annotations)})"
        )
    return create, checks


def main() -> None:
    """Compile a circuit JSON and reusable style profile into a display plan and circuit."""
    from cadence_mcp_bridge.research_circuit import Circuit, ResearchCircuit

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("circuit", type=Path)
    parser.add_argument("profile", type=Path, nargs="?")
    parser.add_argument("--cell", help="cell name within a complete research definition")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--drawing", type=Path)
    parser.add_argument(
        "--preview-style", "--style", choices=("geometry", "documentation"), default="geometry"
    )
    parser.add_argument("--reference", type=Path, help="reference definition for a redraw")
    parser.add_argument(
        "--preview-dir",
        type=Path,
        help="new directory for the scaled host overview and detail SVGs",
    )
    args = parser.parse_args()
    raw = args.circuit.read_bytes()
    documentation = args.preview_style == "documentation"
    if args.reference and not documentation:
        parser.error("--reference requires --preview-style documentation")

    def redraw() -> dict[str, object]:
        from cadence_mcp_bridge.schematic_readability_preview import write_documentation

        return write_documentation(
            args.preview_dir,
            raw,
            args.cell,
            Readability.model_validate_json(args.profile.read_bytes()) if args.profile else None,
            args.reference.read_bytes() if args.reference else None,
        )

    if documentation:
        if not args.preview_dir:
            parser.error("documentation requires --preview-dir")
        if not args.output and not args.drawing:
            print(json.dumps(redraw()))
            return
    if not (args.profile and args.output and args.drawing):
        parser.error("native plans require a profile, --output and --drawing")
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
    summary: dict[str, object] = {
        "semantic_sha256": drawing.semantic_sha256,
        "display_sha256": canonical_digest(drawing),
        "segments": len(drawing.segments),
        "crossings": len(drawing.crossings),
        "details": len(drawing.details),
    }
    if documentation:
        summary["documentation"] = redraw()
    elif args.preview_dir:
        from cadence_mcp_bridge.schematic_readability_preview import write_previews

        write_previews(args.preview_dir, styled, profile, drawing)
    print(json.dumps(summary))


if __name__ == "__main__":
    # Use a single set of model classes for imported planners and the module CLI.
    from cadence_mcp_bridge.schematic_readability import main as run

    run()
