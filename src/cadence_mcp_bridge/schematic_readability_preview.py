"""Export the drawing coordinates and scale as a host schematic geometry preview."""

from __future__ import annotations

import json
import textwrap
from importlib import import_module
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree as ET

from pydantic import Field

from cadence_mcp_bridge._schematic_documentation import (
    GATE,
    HEIGHT,
    MOS,
    PIN,
    DocumentationDrawing,
    Sheet,
    plan_documentation,
    read_sheet,
    value_table,
)
from cadence_mcp_bridge.research_circuit import Circuit, Mos
from cadence_mcp_bridge.schematic_readability import (
    Annotation,
    ColumnGap,
    Drawing,
    Focus,
    Label,
    Readability,
    _master,
    display_frame,
    plan_readable,
)
from cadence_mcp_bridge.schematic_routing import RouteMetrics, route_metrics
from cadence_mcp_bridge.variable_contracts import VariableModel


class SheetPreview(VariableModel):
    column_spacing: tuple[ColumnGap, ...]
    screen_fit: bool
    overview: Focus
    blocks: tuple[Focus, ...]
    svg: dict[str, str]
    routing: RouteMetrics | None = Field(default=None, exclude_if=lambda v: v is None)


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
            routing=route_metrics(drawing) if profile.schema_version >= 6 else None,
            screen_fit=drawing.screen_fit,
            overview=drawing.overview,
            blocks=drawing.details,
            svg={view.name: preview_svg(cell, profile, drawing, view) for view in views},
        )
    return reports


def preview_svg(
    cell: Circuit,
    profile: Readability,
    drawing: Drawing,
    view: Focus,
    *,
    comparison: bool = False,
    style: Literal["geometry", "documentation"] = "geometry",
    reference: Circuit | None = None,
) -> str:
    if style == "documentation":
        raw = cell.model_dump_json().encode()
        sheet = read_sheet(raw, None)
        previous = read_sheet(reference.model_dump_json().encode(), None) if reference else None
        return documentation_svg(sheet, plan_documentation(sheet, profile, previous))
    if style != "geometry" or reference is not None:
        raise ValueError("invalid style or reference for geometry preview")
    from cadence_mcp_bridge.schematic_placement import dimensions
    from cadence_mcp_bridge.schematic_placement import width as advance

    adaptive = profile.schema_version >= 4 or comparison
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
        if adaptive:
            text(lft, bot, label.segment.net, profile.style.text_height, "#273444")
        else:
            # Preserve the serialized attribute order of historical SVGs.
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


def write_previews(
    folder: Path,
    cell: Circuit,
    profile: Readability,
    drawing: Drawing,
    *,
    style: Literal["geometry", "documentation"] = "geometry",
    reference: Circuit | None = None,
) -> None:
    if style == "documentation":
        result = write_documentation(
            folder,
            cell.model_dump_json().encode(),
            profile=profile,
            reference=reference.model_dump_json().encode() if reference else None,
        )
        print(json.dumps(result))
        return
    if style != "geometry" or reference is not None:
        raise ValueError("invalid style or reference for geometry preview")
    folder.mkdir(exist_ok=False)
    for index, view in enumerate((drawing.overview, *drawing.details)):
        with (folder / f"{index:03d}-{view.name}.svg").open("x", encoding="utf-8") as f:
            f.write(preview_svg(cell, profile, drawing, view))


def _glyph(group: ET.Element, kind: str) -> None:
    """Local SVG coordinates. A reflection of the entire glyph makes the gate face right."""
    if kind in MOS:
        p = kind == "pmos"
        sy = -24 if p else 24
        ET.SubElement(
            group,
            "path",
            d=(
                f"M0 -{PIN} V-24 H-24 V24 H0 V{PIN} "
                "M-24 -30 V30 M-34 -21 V21 "
                f"M-{GATE} 0 H{-46 if p else -34}"
            ),
        )
        if p:
            ET.SubElement(group, "circle", cx="-40", cy="0", r="6")
        ET.SubElement(
            group,
            "line",
            {
                "x1": "-2" if p else "-22",
                "x2": "-20" if p else "-4",
                "y1": str(sy),
                "y2": str(sy),
                "marker-end": "url(#arrow)",
            },
        )
    elif kind == "resistor":
        ET.SubElement(group, "path", d="M0 -44 V-30 L-12 -24 12 -12 -12 0 12 12 -12 24 0 30 V44")
    elif kind == "capacitor":
        ET.SubElement(group, "path", d="M0 -44 V-6 M-18 -6 H18 M-18 6 H18 M0 6 V44")
    elif kind == "current":
        ET.SubElement(group, "circle", cx="0", cy="0", r="18")
        ET.SubElement(group, "path", d="M0 -44 V-18 M0 18 V44")
        ET.SubElement(group, "path", {"d": "M0 -10 V10", "marker-end": "url(#arrow)"})


def documentation_svg(sheet: Sheet, drawing: DocumentationDrawing) -> str:
    left, bottom, right, top = drawing.overview.bounds
    caption = textwrap.wrap(drawing.caption, width=88)
    if drawing.unverified:
        caption += textwrap.wrap("Unverified connections · " + ", ".join(drawing.unverified), 88)
    width = max(920, right - left + 48)
    height = top - bottom + 138 + 24 * len(caption)
    svg = ET.Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": str(width),
            "height": str(height),
            "viewBox": f"0 0 {width} {height}",
            "font-family": "system-ui, sans-serif",
            "color": "#102f47",
            "fill": "currentColor",
        },
    )
    ET.SubElement(svg, "title").text = f"{sheet.name} · documentation preview"
    ET.SubElement(svg, "rect", width=str(width), height=str(height), fill="white")
    marker = ET.SubElement(
        ET.SubElement(svg, "defs"),
        "marker",
        {
            "id": "arrow",
            "orient": "auto",
            "markerWidth": "5",
            "markerHeight": "5",
            "refX": "5",
            "refY": "2.5",
            "viewBox": "0 0 5 5",
        },
    )
    ET.SubElement(marker, "path", d="M0 0 L5 2.5 0 5 Z", fill="currentColor")
    ET.SubElement(svg, "text", {"x": "28", "y": "30", "font-size": "13"}).text = (
        "Documentation redraw from definition · SHA-256 " + drawing.definition_sha256
    )
    ET.SubElement(
        svg, "text", {"x": "28", "y": "68", "font-weight": "700", "font-size": "24"}
    ).text = sheet.name
    panel = ET.SubElement(
        svg, "g", transform=f"translate({(width - left - right) // 2} {top + 86})"
    )
    ink = ET.SubElement(
        panel,
        "g",
        {
            "stroke": "currentColor",
            "stroke-width": "2.5",
            "fill": "none",
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
        },
    )
    for s in drawing.segments:
        rail = drawing.rails.get(s.net) == s.start[1] == s.stop[1]
        ET.SubElement(
            ink,
            "line",
            {
                "x1": str(s.start[0]),
                "y1": str(-s.start[1]),
                "x2": str(s.stop[0]),
                "y2": str(-s.stop[1]),
                "stroke-width": "5" if rail else "2.5",
            },
        )
    for x, y in drawing.junctions:
        ET.SubElement(panel, "circle", cx=str(x), cy=str(-y), r="4.5")
    accent = "#008ba8"
    highlighted = set(drawing.compensation) | set(drawing.changed)
    for part in sheet.instances:
        if part.name not in drawing.origins:
            continue
        x, y = drawing.origins[part.name]
        transform = f"translate({x} {-y})"
        if drawing.orientations[part.name] == "MY":
            transform += " scale(-1 1)"
        group = ET.SubElement(ink, "g", transform=transform, id=f"device-{part.name}")
        if part.name in highlighted:
            group.set("stroke", accent)
        _glyph(group, part.kind)
    labels: tuple[Label | Annotation, ...] = (*drawing.labels, *drawing.annotations)
    for label in labels:
        a, b, c, d = label.bounds
        if isinstance(label, Label):
            text = label.segment.net
            emphasis = text in drawing.input_nets
            bold = True
            align_right = label.justify == "lowerRight"
        else:
            text = label.text or label.name
            emphasis = (
                label.name in drawing.input_nets
                if label.role == "port"
                else label.name in highlighted
            )
            bold = label.role in {"port", "instance"}
            align_right = (label.role == "port" and c < 0) or (
                label.role != "port" and drawing.orientations[label.name] == "MY"
            )
        ET.SubElement(
            panel,
            "text",
            {
                "x": str(c if align_right else a),
                "y": str(-(b + d) // 2 + 6),
                "font-size": str(HEIGHT),
                "textLength": str(c - a),
                "lengthAdjust": "spacingAndGlyphs",
                "font-weight": "600" if bold else "400",
                "text-anchor": "end" if align_right else "start",
                "fill": accent if emphasis else "currentColor",
            },
        ).text = text
    for index, line in enumerate(caption):
        ET.SubElement(
            svg,
            "text",
            {
                "x": "28",
                "y": str(height - 24 * (len(caption) - index)),
                "font-size": "15",
            },
        ).text = line
    return ET.tostring(svg, encoding="unicode")


def render_check(svg: str, path: Path) -> str:
    """Check locally generated SVG only. A broken conversion is a failed check."""
    try:
        svg2png = import_module("cairosvg").svg2png
    except (ImportError, OSError):
        return "skipped (CairoSVG or Cairo unavailable)"
    png = svg2png(bytestring=svg.encode(), background_color="white", output_width=1280)
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG render")
    with path.open("xb") as out:
        out.write(png)
    return "passed"


def write_documentation(
    folder: Path,
    raw: bytes,
    cell: str | None = None,
    profile: Readability | None = None,
    reference: bytes | None = None,
) -> dict[str, object]:
    sheet = read_sheet(raw, cell)
    selected = profile or sheet.readability
    if not selected:
        raise ValueError("documentation requires slots from a readability profile")
    previous = read_sheet(reference, cell) if reference else None
    plan = plan_documentation(sheet, selected, previous)
    svg = documentation_svg(sheet, plan)
    folder.mkdir(exist_ok=False)
    for name, data in (
        ("000-overview.svg", svg),
        ("documentation.drawing.json", plan.model_dump_json(indent=2)),
        ("values.json", json.dumps(value_table(sheet), indent=2)),
    ):
        with (folder / name).open("x", encoding="utf-8") as f:
            f.write(data)
    return {
        "definition_sha256": plan.definition_sha256,
        "unverified": plan.unverified,
        "render_check": render_check(svg, folder / "000-overview.png"),
    }
