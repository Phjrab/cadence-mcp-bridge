"""Prepare native display geometry and the physical viewports for a declarative sheet."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TypedDict

from cadence_mcp_bridge.research_circuit import Circuit, Point
from cadence_mcp_bridge.schematic_readability import (
    Drawing,
    Readability,
    ReadableStyle,
    Side,
    StageSlot,
    SymbolContact,
    SymbolFrame,
    _master,
    display_frame,
    plan_readable,
    prepare_readable_circuit,
    wire_spans,
)
from cadence_mcp_bridge.variable_contracts import canonical_digest


def declared_symbol_frame(cell: Circuit) -> SymbolFrame:
    """Frame of the declared box and 0.125 OA pin figures, checked when reopened."""
    symbol = cell.symbol
    if symbol is None:
        raise ValueError("child circuit lacks its declared symbol")
    grid = Decimal("0.0625")

    def ticks(point: Point) -> tuple[int, int]:
        x, y = Decimal(point.x) / grid, Decimal(point.y) / grid
        if int(x) != x or int(y) != y:
            raise ValueError("declared symbol contact or corner is off the routing grid")
        return int(x), int(y)

    left, bottom = ticks(symbol.lower_left)
    right, top = ticks(symbol.upper_right)
    bounds = [left, bottom, right, top]
    pins = []
    for term in symbol.pins:
        x, y = ticks(term.origin)
        edges: tuple[tuple[bool, Side], ...] = (
            (x == left, "left"),
            (x == right, "right"),
            (y == bottom, "bottom"),
            (y == top, "top"),
        )
        sides = [side for matched, side in edges if matched]
        if len(sides) != 1 or not (left <= x <= right and bottom <= y <= top):
            raise ValueError("declared symbol pin must occupy one side of its rectangle")
        pins.append(SymbolContact(terminal=term.port, at=(x, y), side=sides[0]))
        bounds = [
            min(bounds[0], x - 1),
            min(bounds[1], y - 1),
            max(bounds[2], x + 1),
            max(bounds[3], y + 1),
        ]
    a, b, c, d = bounds
    return SymbolFrame(
        master=f"@owned/{cell.name}/symbol",
        bbox=(a, b, c, d),
        exact_bbox=(str(grid * a), str(grid * b), str(grid * c), str(grid * d)),
        pins=tuple(pins),
        evidence_sha256=canonical_digest(symbol),
    )


def profile_from_slots(
    cell: Circuit,
    frames: Sequence[SymbolFrame],
    *,
    slots: tuple[StageSlot, ...],
    port_sides: dict[str, Side],
    port_frame: SymbolFrame | None,
    label_nets: tuple[str, ...] = (),
    mirrored_y: tuple[str, ...] = (),
    port_anchors: dict[str, str] | None = None,
    canvas_px: tuple[int, int] = (960, 720),
    prefer_direct_wires: bool = True,
) -> Readability:
    """Select only masters used on this sheet from a measured geometry catalog."""
    by_master = {frame.master: frame for frame in frames}
    ordered = {slot.instance: slot for slot in slots}
    names = sorted({_master(i, ordered.get(i.name)) for i in cell.instances})
    if len(by_master) != len(frames) or any(name not in by_master for name in names):
        raise ValueError("duplicate or missing symbol geometry")
    if cell.ports and port_frame is None:
        raise ValueError("declared ports require measured basic iopin bounds")
    return Readability(
        schema_version=5,
        style=ReadableStyle(
            viewport_px=canvas_px, min_text_px=12, max_text_px=20, clearance=2, text_height=2
        ),
        symbols=tuple(by_master[name] for name in names),
        slots=slots,
        port_sides=port_sides,
        port_symbol=port_frame if cell.ports else None,
        port_anchors=port_anchors or {},
        label_nets=label_nets,
        mirrored_y=mirrored_y,
        passive_values=True,
        prefer_direct_wires=prefer_direct_wires,
    )


WorldBox = tuple[float, float, float, float]


@dataclass(frozen=True)
class SheetDisplay:
    cell: Circuit
    drawing: Drawing
    views: dict[str, WorldBox]


def instance_detail(sheet: SheetDisplay, name: str, canvas_px: tuple[int, int]) -> WorldBox:
    """Fit a real instance, its pin figures and its ID and value annotations in one view."""
    profile = sheet.cell.readability
    if not profile or min(canvas_px) <= 0:
        raise ValueError("an instance detail needs an evidenced sheet and a positive canvas")
    instance = next((i for i in sheet.cell.instances if i.name == name), None)
    if instance is None:
        raise ValueError("unknown detail instance")
    slot = next(slot for slot in profile.slots if slot.instance == name)
    frame = next(f for f in profile.symbols if f.master == _master(instance, slot))
    frame = display_frame(frame, instance.placement.orientation == "MY")
    x, y = sheet.drawing.origins[name]
    left, bottom, right, top = frame.bbox
    boxes = [(x + left, y + bottom, x + right, y + top)]
    boxes.extend(
        note.bounds
        for note in sheet.drawing.annotations
        if note.name == name and note.role in ("instance", "dimensions", "value")
    )
    left = min(b[0] for b in boxes) - profile.style.clearance
    bottom = min(b[1] for b in boxes) - profile.style.clearance
    right = max(b[2] for b in boxes) + profile.style.clearance
    top = max(b[3] for b in boxes) + profile.style.clearance
    grid = float(profile.style.grid)
    width, height = canvas_px
    scale = grid * max((right - left) / width, (top - bottom) / height) / 0.9
    cx, cy = grid * (right + left) / 2, grid * (top + bottom) / 2
    return (
        cx - width * scale / 2,
        cy - height * scale / 2,
        cx + width * scale / 2,
        cy + height * scale / 2,
    )


def prepare_sheet(cell: Circuit, profile: Readability | None = None) -> SheetDisplay:
    profile = profile or cell.readability
    if profile is None:
        raise ValueError("a native sheet requires a display profile")
    frames = list(profile.symbols)
    if cell.ports:
        if profile.port_symbol is None:
            raise ValueError("native sheet ports require measured terminal geometry")
        frames.append(profile.port_symbol)
    if any(not f.evidence_sha256 or not f.exact_bbox for f in frames):
        raise ValueError("native placement requires evidenced exact master geometry")
    prepared = prepare_readable_circuit(cell, profile)
    drawing = plan_readable(prepared, profile)
    grid = float(profile.style.grid)
    views = {}
    for view in (drawing.overview, *drawing.details):
        if view.name in views:
            raise ValueError("view names must be distinct")
        x, y, u, v = (coord * grid for coord in view.bounds)
        sx, sy = profile.style.viewport_px
        # Cadence expands a requested bbox to its live aspect ratio. Preserve
        # the limiting dimension and reserve margins on all four screen edges.
        scale = max((u - x) / sx, (v - y) / sy) / 0.85
        cx, cy = (x + u) / 2, (y + v) / 2
        views[view.name] = (
            cx - scale * sx / 2,
            cy - scale * sy / 2,
            cx + scale * sx / 2,
            cy + scale * sy / 2,
        )
    return SheetDisplay(prepared, drawing, views)


class NativeGeometry(TypedDict):
    contacts: dict[str, list[list[object]]]
    edges: list[list[object]]
    spans: list[list[object]]
    dots: list[list[float]]
    notes: list[list[object]]
    ports: list[list[object]]
    symbol_box: list[list[float]] | None


def native_geometry(sheet: SheetDisplay) -> NativeGeometry:
    """Cadence writer rows for whole sheets, including the testbench's own routing."""
    cell, drawing = sheet.cell, sheet.drawing
    profile = cell.readability
    if profile is None:
        raise ValueError("sheet has no display profile")
    grid = Decimal(profile.style.grid)

    def xy(p: tuple[int, int]) -> list[float]:
        return [float(grid * p[0]), float(grid * p[1])]

    def point(p: Point) -> list[float]:
        return [float(p.x), float(p.y)]

    slots = {s.instance: s for s in profile.slots}
    frames = {f.master: f for f in profile.symbols}
    contacts: dict[str, list[list[object]]] = {}
    for i in cell.instances:
        frame = display_frame(frames[_master(i, slots[i.name])], i.placement.orientation == "MY")
        x, y = drawing.origins[i.name]
        links = {link.terminal: link.net for link in i.links}
        if set(links) != {p.terminal for p in frame.pins}:
            raise ValueError("master contact inventory differs from electrical links")
        contacts[i.name] = [
            [p.terminal, links[p.terminal], xy((x + p.at[0], y + p.at[1]))] for p in frame.pins
        ]
    labels = {(a.segment.net, a.segment.start, a.segment.stop): a for a in drawing.labels}
    edges: list[list[object]] = []
    for s in drawing.segments:
        label = labels.get((s.net, s.start, s.stop))
        edges.append(
            [xy(s.start), xy(s.stop), s.net if label else None, label.justify if label else None]
        )
    symbol = cell.symbol
    pin_positions = {p.port: point(p.origin) for p in symbol.pins} if symbol else {}
    if cell.ports and set(pin_positions) != {p.name for p in cell.ports}:
        raise ValueError("a port-bearing native sheet needs an exact symbol pin declaration")
    return {
        "contacts": contacts,
        "edges": edges,
        "spans": [
            [net, axis, float(grid * track), float(grid * low), float(grid * high)]
            for net, axis, track, low, high in wire_spans(drawing.segments)
        ],
        "dots": [xy(v) for v in drawing.junctions],
        "notes": [
            [a.native_role, a.text or a.name, xy(a.at), float(grid * a.height)]
            for a in drawing.annotations
        ],
        "ports": [
            [p.name, p.direction, xy(drawing.ports[p.name]), pin_positions[p.name]]
            for p in cell.ports
        ],
        "symbol_box": [point(symbol.lower_left), point(symbol.upper_right)] if symbol else None,
    }


def native_annotation_regions(
    sheet: SheetDisplay, viewport_oa: WorldBox, canvas_pixels: tuple[int, int, int, int]
) -> dict[tuple[str, str], tuple[int, int, int, int]]:
    """Project complete visible note lanes into a real capture; canvas excludes editor chrome.

    Pixel boxes use half-open bounds and the top-left PNG origin. The caller inspects
    these actual pixels. Projected height alone cannot establish glyph readability.
    """
    left, bottom, right, top = viewport_oa
    x0, y0, x1, y1 = canvas_pixels
    if (
        not all(math.isfinite(v) for v in viewport_oa)
        or left >= right
        or bottom >= top
        or min(x0, y0) < 0
        or x0 >= x1
        or y0 >= y1
    ):
        raise ValueError("invalid native viewport or canvas")
    profile = sheet.cell.readability
    if profile is None:
        raise ValueError("missing display profile")
    unit = float(profile.style.grid)
    scale_x = (x1 - x0) / (right - left)
    scale_y = (y1 - y0) / (top - bottom)
    result: dict[tuple[str, str], tuple[int, int, int, int]] = {}
    for note in sheet.drawing.annotations:
        ax, ay, bx, by = (tick * unit for tick in note.bounds)
        if not (left <= ax < bx <= right and bottom <= ay < by <= top):
            continue
        result[note.role, note.name] = (
            x0 + math.floor((ax - left) * scale_x),
            y0 + math.floor((top - by) * scale_y),
            x0 + math.ceil((bx - left) * scale_x),
            y0 + math.ceil((top - ay) * scale_y),
        )
    return result
