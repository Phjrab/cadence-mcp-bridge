"""Export the drawing coordinates and scale as a host schematic geometry preview."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

from cadence_mcp_bridge.research_circuit import Circuit, Mos
from cadence_mcp_bridge.schematic_readability import (
    ColumnGap,
    Drawing,
    Focus,
    Readability,
    _master,
    display_frame,
    plan_readable,
)
from cadence_mcp_bridge.variable_contracts import VariableModel


class SheetPreview(VariableModel):
    column_spacing: tuple[ColumnGap, ...]
    screen_fit: bool
    overview: Focus
    blocks: tuple[Focus, ...]
    svg: dict[str, str]


def placement_previews(cells: tuple[Circuit, ...]) -> dict[str, SheetPreview]:
    """Keep preview data outside the plan, definition and operation identities."""
    reports = {}
    for cell in cells:
        profile = cell.readability
        if not profile or profile.schema_version < 4:
            continue
        drawing = plan_readable(cell, profile)
        views = (drawing.overview, *drawing.details) if not drawing.screen_fit else ()
        reports[cell.name] = SheetPreview(
            column_spacing=drawing.column_spacing or (),
            screen_fit=drawing.screen_fit,
            overview=drawing.overview,
            blocks=drawing.details,
            svg={view.name: preview_svg(cell, profile, drawing, view) for view in views},
        )
    return reports


def preview_svg(
    cell: Circuit, profile: Readability, drawing: Drawing, view: Focus, *, comparison: bool = False
) -> str:
    from cadence_mcp_bridge.schematic_placement import dimensions
    from cadence_mcp_bridge.schematic_placement import width as advance

    adaptive = profile.schema_version == 4 or comparison
    width, height = profile.style.viewport_px
    scale = view.pixels_per_tick
    w, h = width / scale, height / scale
    a, b, c, d = view.bounds
    svg = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": str(width),
            "height": str(height),
            "viewBox": f"{(a + c - w) / 2:g} {-(b + d + h) / 2:g} {w:g} {h:g}",
        },
    )
    ET.SubElement(svg, "title").text = f"{cell.name} · {view.name} (host drawing preview)"

    def shape(name: str, **attrs: object) -> ET.Element:
        return ET.SubElement(svg, name, {k.replace("_", "-"): str(v) for k, v in attrs.items()})

    def segment(x1: float, y1: float, x2: float, y2: float) -> None:
        shape("line", x1=x1, y1=-y1, x2=x2, y2=-y2, stroke="#125647", stroke_width=0.45)

    if adaptive:
        shape("rect", x=(a + c - w) / 2, y=-(b + d + h) / 2, width=w, height=h, fill="white")

    def text(x: int, y: int, value: str, size: int, color: str) -> None:
        item = shape("text", x=x, y=-y, font_size=size, font_family="sans-serif", fill=color)
        if adaptive:
            item.set("textLength", str(advance(profile, value, size)))
            item.set("lengthAdjust", "spacingAndGlyphs")
        item.text = value

    def passive(ax: int, ay: int, dx: int, dy: int, capacitor: bool) -> None:
        def part(u: float, v: float, rx: float, ry: float) -> None:
            segment(
                ax + u * dx - v * dy,
                ay + u * dy + v * dx,
                ax + rx * dx - ry * dy,
                ay + rx * dy + ry * dx,
            )

        if capacitor:
            part(0, 0, 0.42, 0)
            part(0.58, 0, 1, 0)
            for t in (0.42, 0.58):
                part(t, -0.36, t, 0.36)
        else:
            part(0, 0, 0.15, 0)
            path = [
                (0.15, 0.0),
                *((0.2 + 0.1 * k, 0.19 * (-1) ** k) for k in range(7)),
                (0.85, 0.0),
            ]
            for first, last in zip(path, path[1:], strict=False):
                part(*first, *last)
            part(0.85, 0, 1, 0)

    frames = {f.master: f for f in profile.symbols}
    slots = {s.instance: s for s in profile.slots}
    for i in cell.instances:
        frame = display_frame(frames[_master(i, slots[i.name])], i.name in profile.mirrored_y)
        lft, bot, right, top = frame.bbox
        x, y = drawing.origins[i.name]
        if comparison and i.kind in ("nmos", "pmos", "capacitor", "resistor"):
            shape(
                "rect",
                x=x + lft,
                y=-(y + top),
                width=right - lft,
                height=top - bot,
                fill="#eff6fc",
                stroke="#9ab7cb",
                stroke_width=0.15,
                stroke_dasharray="1 0.75",
            )
        if adaptive and i.kind in ("capacitor", "resistor"):
            # Draw a two-terminal sketch between the measured contacts.
            p, q = frame.pins
            ax, ay = x + p.at[0], y + p.at[1]
            dx, dy = x + q.at[0] - ax, y + q.at[1] - ay

            passive(ax, ay, dx, dy, i.kind == "capacitor")
            continue
        if isinstance(i, Mos) and drawing.annotations:
            # A terminal-anchored symbol sketch; the PDK symbol itself is rendered by Virtuoso.
            pins = {pin.terminal: (x + pin.at[0], y + pin.at[1]) for pin in frame.pins}
            gx, gy = pins["G"]
            dx, dy = pins["D"]
            sx, sy = pins["S"]
            bx, by = pins["B"]
            channel = (gx + dx) / 2
            gate = (gx + channel) / 2
            for px, py in ((dx, dy), (sx, sy), (bx, by)):
                segment(px, py, channel, py)
            segment(channel, dy, channel, sy)
            segment(gate, gy + (dy - gy) * 0.8, gate, gy + (sy - gy) * 0.8)
            segment(gx, gy, gate, gy)
            continue
        shape(
            "rect",
            x=x + lft,
            y=-(y + top),
            width=right - lft,
            height=top - bot,
            stroke="#31577a",
            fill="#edf3fa",
            stroke_width=0.35,
        )
        shape(
            "text",
            x=x + (lft + right) / 2,
            y=-(y + bot + 0.5),
            font_size=profile.style.text_height,
            text_anchor="middle",
            fill="#18334d",
            font_family="sans-serif",
        ).text = i.name
    for s in drawing.segments:
        segment(*s.start, *s.stop)
    for x, y in drawing.crossings:
        # A small bridge identifies the independent vertical trace in the plan.
        shape(
            "path",
            d=f"M{x} {-y - 1:g} Q{x + 1.25:g} {-y:g} {x} {-y + 1:g}",
            stroke="#125647",
            fill="white",
            stroke_width=0.5,
        )
    for x, y in drawing.junctions:
        shape("circle", cx=x, cy=-y, r=0.7, fill="#125647")
    for label in drawing.labels:
        lft, bot, _, _ = label.bounds
        text(lft, bot, label.segment.net, profile.style.text_height, "#273444")
    for name, (x, y) in drawing.ports.items():
        marker = shape(
            "circle", cx=x, cy=-y, r=0.8, fill="white", stroke="#31577a", stroke_width=0.4
        )
        ET.SubElement(marker, "title").text = name
    for note in drawing.annotations:
        if note.role == "dimensions" and not adaptive:
            continue
        value = note.text or note.name
        if note.role == "dimensions" and not note.text:
            value = dimensions(
                next(i for i in cell.instances if isinstance(i, Mos) and i.name == note.name)
            )
        color = "#945023" if adaptive and note.role == "group" else "#18334d"
        text(*note.at, value, note.height, color)
    return ET.tostring(svg, encoding="unicode")


def write_previews(folder: Path, cell: Circuit, profile: Readability, drawing: Drawing) -> None:
    folder.mkdir(exist_ok=False)
    for index, view in enumerate((drawing.overview, *drawing.details)):
        with (folder / f"{index:03d}-{view.name}.svg").open("x", encoding="utf-8") as f:
            f.write(preview_svg(cell, profile, drawing, view))
