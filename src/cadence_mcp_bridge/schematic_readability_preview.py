"""Export the drawing coordinates and scale as a host schematic geometry preview."""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

from cadence_mcp_bridge.research_circuit import Circuit, Mos
from cadence_mcp_bridge.schematic_readability import (
    Drawing,
    Focus,
    Readability,
    _master,
    display_frame,
)


def preview_svg(cell: Circuit, profile: Readability, drawing: Drawing, view: Focus) -> str:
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

    frames = {f.master: f for f in profile.symbols}
    slots = {s.instance: s for s in profile.slots}
    for i in cell.instances:
        frame = display_frame(frames[_master(i, slots[i.name])], i.name in profile.mirrored_y)
        lft, bot, right, top = frame.bbox
        x, y = drawing.origins[i.name]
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
        shape(
            "text",
            x=lft,
            y=-bot,
            font_family="sans-serif",
            font_size=profile.style.text_height,
            fill="#273444",
        ).text = label.segment.net
    for name, (x, y) in drawing.ports.items():
        marker = shape(
            "circle", cx=x, cy=-y, r=0.8, fill="white", stroke="#31577a", stroke_width=0.4
        )
        ET.SubElement(marker, "title").text = name
    for note in drawing.annotations:
        if note.role != "dimensions":
            shape(
                "text",
                x=note.at[0],
                y=-note.at[1],
                font_size=note.height,
                font_family="sans-serif",
                fill="#18334d",
            ).text = note.text or note.name
    return ET.tostring(svg, encoding="unicode")


def write_previews(folder: Path, cell: Circuit, profile: Readability, drawing: Drawing) -> None:
    folder.mkdir(exist_ok=False)
    for index, view in enumerate((drawing.overview, *drawing.details)):
        with (folder / f"{index:03d}-{view.name}.svg").open("x", encoding="utf-8") as f:
            f.write(preview_svg(cell, profile, drawing, view))
