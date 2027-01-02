"""Compare in-memory placements of the public synthetic examples, without any OA access."""

from __future__ import annotations

import json
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from cadence_mcp_bridge.research_circuit import Circuit
from cadence_mcp_bridge.schematic_placement import caption_guard
from cadence_mcp_bridge.schematic_readability import (
    Drawing,
    Readability,
    _bounds,
    _master,
    display_frame,
    plan_readable,
)
from cadence_mcp_bridge.schematic_readability_preview import preview_svg

EXAMPLES = Path(__file__).resolve().parents[1] / "docs/examples"
DESTINATION = EXAMPLES / "placement"
CASES = (
    "common-source",
    "common-source-r2",
    "common-source-r3",
    "current-mirror",
    "track-hold",
    "track-hold-r2",
    "repeated-bridge",
)


def measure(cell: Circuit, profile: Readability, d: Drawing) -> dict[str, float]:
    slots = {s.instance: s for s in profile.slots}
    frames = {f.master: f for f in profile.symbols}
    columns = defaultdict(list)
    scale = d.overview.pixels_per_tick
    area = 0
    sizes = {}
    for inst in cell.instances:
        s = slots[inst.name]
        f = display_frame(frames[_master(inst, s)], inst.name in profile.mirrored_y)
        a, b, c, e = f.bbox
        x, y = d.origins[inst.name]
        columns[s.column].append((a + x, b + y, c + x, e + y))
        if inst.kind not in ("nmos", "pmos", "resistor", "capacitor"):
            continue
        area += (c - a) * (e - b)
        category = {"resistor": "R", "capacitor": "C"}.get(inst.kind, "MOS")
        sizes[category] = (c - a) * scale
        sizes[category + " height"] = (e - b) * scale
        if category == "MOS":
            pins = {p.terminal: p.at for p in f.pins}
            sizes["D-S"] = (
                sum(abs(i - j) for i, j in zip(pins["D"], pins["S"], strict=True)) * scale
            )
    ratios = []
    for i, j in pairwise(sorted(columns)):
        a, _, b, _ = _bounds(columns[i])
        c, _, e, _ = _bounds(columns[j])
        narrow = min(w - x for x, _, w, _ in columns[i] + columns[j])
        ratios.append((c + e - a - b) / (2 * narrow))
    a, b, c, e = d.overview.bounds
    sx, sy = profile.style.viewport_px
    sizes.update(
        pitch=max(ratios, default=0),
        drawing=100 * area / ((c - a) * (e - b)),
        canvas=100 * area * scale**2 / (sx * sy),
    )
    return sizes


def panel(cell: Circuit, profile: Readability, drawing: Drawing, x: int, title: str) -> str:
    stats = measure(cell, profile, drawing)
    svg = preview_svg(cell, profile, drawing, drawing.overview, comparison=True)
    summary = f"Pitch {stats['pitch']:.2f}×   ·   Device area {stats['drawing']:.2f}%"
    return (
        f'<g transform="translate({x},0)">\n'
        '<rect width="758" height="66" fill="#102f47"/>\n'
        f'<text x="24" y="41" font-size="22" font-weight="bold" fill="#ffffff">{title}</text>\n'
        f'<text x="734" y="40" font-size="17" fill="#cee6f2" text-anchor="end">{summary}</text>\n'
        + svg.replace("<svg ", '<svg y="66" overflow="hidden" ', 1).replace("><", ">\n<")
        + "\n</g>"
    )


def compare(previous_version: int, destination: Path) -> None:
    destination.mkdir(exist_ok=True)
    table = [
        "| Public sheet | Max pitch | MOS frame (px) | D–S (px) | R frame (px) | C frame (px) | "
        "Drawing | Canvas |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    gallery = []
    heights = [
        "| Sheet | W/L height (px) | Name and W/L location |",
        "| --- | ---: | --- |",
    ]
    for case in CASES:
        path = EXAMPLES / "generic-schematic" / f"{case}.json"
        for index, raw in enumerate(json.loads(path.read_bytes())["definition"]["circuits"]):
            cell = Circuit.model_validate_json(json.dumps(raw))
            old = cell.readability
            assert old and old.schema_version == 3 and old.style.viewport_px == (758, 740)
            old = old.model_copy(update={"schema_version": previous_version})
            new = old.model_copy(update={"schema_version": 5})
            before, after = (plan_readable(cell, p) for p in (old, new))
            assert before.semantic_sha256 == after.semantic_sha256
            first, second = measure(cell, old, before), measure(cell, new, after)
            assert second["pitch"] <= 2 and second["pitch"] == max(
                g.ratio for g in after.column_spacing or ()
            )
            if not first["drawing"]:
                continue
            heights_px = []
            locations = set()
            for source in (before, after):
                dimensions = [n for n in source.annotations if n.role == "dimensions"]
                if dimensions:
                    heights_px.append(
                        min(n.height for n in dimensions) * source.overview.pixels_per_tick
                    )
            notes = {(n.name, n.role): n for n in after.annotations}
            frames = {f.master: f for f in new.symbols}
            slots = {slot.instance: slot for slot in new.slots}
            for inst in cell.instances:
                note = notes.get((inst.name, "dimensions"))
                if not note:
                    continue
                assert note.height == new.style.text_height
                x, y = after.origins[inst.name]
                frame = frames[_master(inst, slots[inst.name])]
                a, b, c, d = display_frame(frame, inst.name in new.mirrored_y).bbox
                block = _bounds([notes[inst.name, "instance"].bounds, note.bounds])
                side, _ = caption_guard((x + a, y + b, x + c, y + d), block)
                locations.add(side)
            title = case + (" / array" if index else "")
            slug = case + ("-array" if index else "")

            def pair(metric: str, a: dict[str, float] = first, b: dict[str, float] = second) -> str:
                if metric not in a:
                    return "—"

                def fmt(q: dict[str, float]) -> str:
                    if metric + " height" in q:
                        return f"{q[metric]:.1f}×{q[metric + ' height']:.1f}"
                    if metric == "D-S":
                        return f"{q[metric]:.1f}"
                    unit = "×" if metric == "pitch" else "%"
                    return f"{q[metric]:.2f}{unit}"

                return fmt(a) + " → " + fmt(b)

            table.append(
                f"| [{title}]({slug}.svg) | "
                + " | ".join(
                    pair(key) for key in ("pitch", "MOS", "D-S", "R", "C", "drawing", "canvas")
                )
                + " |"
            )
            if heights_px:
                sizes = " → ".join(f"{px:.1f}" for px in heights_px)
                heights.append(
                    f"| [{title}]({slug}.svg) | {sizes} | {', '.join(sorted(locations))} |"
                )
            panels = [
                '<svg xmlns="http://www.w3.org/2000/svg" width="1528" height="806" '
                'viewBox="0 0 1528 806" font-family="Arial, sans-serif">',
                f"<title>{title} · Equal 758 × 740 px viewports</title>",
                '<rect width="1528" height="806" fill="#d9e3ec"/>',
                panel(cell, old, before, 0, f"Before · v{previous_version}"),
                panel(cell, new, after, 770, "After · v5"),
                "</svg>",
            ]
            (destination / f"{slug}.svg").write_text(
                "\n".join(panels) + "\n", encoding="utf8", newline="\n"
            )
            if "-r" not in case and not index:
                gallery.extend(
                    [
                        f"## {title.replace('-', ' ').capitalize()}",
                        "",
                        f"![{title} comparison]({slug}.svg)",
                        "",
                    ]
                )
            if case == "current-mirror":
                for view in after.details:
                    name = f"{case}-{view.name}.svg"
                    detail = preview_svg(cell, new, after, view, comparison=True)
                    (destination / name).write_text(
                        detail.replace("><", ">\n<") + "\n", encoding="utf8", newline="\n"
                    )
                    gallery.extend([f"[Zoom into {view.name.removeprefix('block-')}]({name})", ""])
    heading = (
        "# Device labels before and after\n\n"
        "The left panel uses the previous [review build](https://github.com/Phjrab/"
        "cadence-mcp-bridge/commit/e21a37323eed27fd554dc1dd0346b270f0dd8784) (v4). "
        "The right panel uses the new grouped labels (v5). "
        "See also the [original spacing comparison](../README.md)."
        if previous_version == 4
        else "# Schematic placement comparison\n\n"
        "Compare the original v3 geometry with the current v5 placement. "
        "For the change from v4, see [name and W/L placement](labels/README.md)."
    )
    introduction = (
        heading
        + """

Each panel uses a 758 × 740 pixel canvas. Open a comparison for full size.
The two host sketches use identical outlines, glyphs, note strings and scaling
rules. Only the placement profile changes. Blue shading marks
the measured grid bounds. The headers sit outside the canvas.

Values read **before → after**. Pitch is the largest gap between adjacent
column centers divided by the narrowest symbol width in those columns.
Device area sums MOS, resistor and capacitor frame areas. Drawing uses the
overview bounds including margins. Canvas uses the entire fixed viewport,
including letterboxing. D–S measures the distance between MOS contacts.
Only sheets containing these components appear in the table.

The new W/L text uses the same height as a resistor or capacitor value.
Each device name and its value share one clear rectangle beside, above
or below the symbol. The first table reports the smallest W/L height
in the overview. Smaller text can also be read in the block views.

"""
    )
    (destination / "README.md").write_text(
        introduction
        + "\n".join(heights + ["", *table, "", *gallery])
        + "\nReproduce with `python scripts/compare-schematic-placement.py` from the checkout.\n",
        encoding="utf8",
        newline="\n",
    )


if __name__ == "__main__":
    compare(3, DESTINATION)
    compare(4, DESTINATION / "labels")
