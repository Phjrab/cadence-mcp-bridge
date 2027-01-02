"""Independent electrical-graph and drawing audit for the compiled wire list."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from cadence_mcp_bridge.schematic_readability import (
    XY,
    Box,
    Drawing,
    Readability,
    _electrical,
    _expanded,
    _inside,
    _master,
    _overlap,
    _segment_box,
    display_frame,
)

if TYPE_CHECKING:
    from cadence_mcp_bridge.research_circuit import Circuit


def check_preview_geometry(drawing: Drawing, clearance: int = 0) -> None:
    """Audit the serialized plan, including both wire labels and reserved note lanes."""
    boxes = [label.bounds for label in drawing.labels] + [
        note.bounds for note in drawing.annotations
    ]
    for index, box in enumerate(boxes):
        if any(_overlap(box, other) for other in boxes[:index]):
            raise ValueError("overlapping label boxes")
    for segment in drawing.segments:
        p, q = segment.start, segment.stop
        if (p[0] == q[0]) == (p[1] == q[1]):
            raise ValueError("zero or diagonal segment")
        wire = _segment_box(p, q)
        if any(_overlap(wire, _expanded(box, max(0, clearance - 1))) for box in boxes):
            raise ValueError("label/wire overlap or insufficient clearance")


def _check_captions(
    cell: Circuit, profile: Readability, drawing: Drawing, bodies: list[Box]
) -> None:
    """Check ownership and row alignment against the emitted coordinates."""
    from cadence_mcp_bridge.schematic_placement import caption_guard
    from cadence_mcp_bridge.schematic_readability import _bounds

    slots = {s.instance: s for s in profile.slots}
    notes = {(n.name, n.role): n for n in drawing.annotations}
    occupied = bodies + [n.bounds for n in drawing.annotations if n.role in ("port", "group")]
    occupied.extend(label.bounds for label in drawing.labels)
    occupied.extend(_segment_box(s.start, s.stop) for s in drawing.segments)
    if profile.port_symbol:
        a, b, c, d = profile.port_symbol.bbox
        occupied.extend((x + a, y + b, x + c, y + d) for x, y in drawing.ports.values())
    alignments: dict[tuple[int, str], set[tuple[str, int, int, int]]] = {}
    for inst, body in zip(cell.instances, bodies, strict=True):
        n = notes[inst.name, "instance"]
        value = notes.get((inst.name, "dimensions")) or notes.get((inst.name, "value"))
        x, y, u, v = n.bounds
        block = n.bounds
        if value:
            lft, _, right, top = value.bounds
            if value.height != profile.style.text_height:
                raise ValueError("device values must share the configured text height")
            if y != top + 1 or min(u, right) <= max(x, lft):
                raise ValueError("device name and value must stay together")
            block = _bounds((n.bounds, value.bounds))
        side, guard = caption_guard(body, block)
        if any(_overlap(guard, box) for box in occupied):
            raise ValueError("obstruction in device caption or between caption and symbol")
        occupied.append(guard)
        # An aligned row may have different name lengths. Compare common
        # left, centre or right anchors relative to the owning symbol.
        a, b, c, d = body
        offsets: tuple[int, ...]
        if side in ("above", "below"):
            anchor = (a + c) // 2
            offsets = (x - anchor, (x + u) // 2 - anchor, u - anchor)
            baseline = y - d if side == "above" else v - b
        else:
            offsets = (x - c if side == "right" else u - a,)
            baseline = y - (b + d) // 2
        options = {(side, baseline, i, pos) for i, pos in enumerate(offsets)}
        key = (slots[inst.name].row, inst.kind)
        alignments.setdefault(key, options.copy()).intersection_update(options)
        if not alignments[key]:
            raise ValueError("inconsistent device name positions within a row")
    if profile.schema_version >= 6:
        for note in drawing.annotations:
            if note.role != "group":
                continue
            for inst, body in zip(cell.instances, bodies, strict=True):
                if slots[inst.name].group != note.name:
                    continue
                try:
                    _, guard = caption_guard(body, note.bounds)
                except ValueError:
                    continue
                if not any(_overlap(guard, b) for b in occupied if b != note.bounds):
                    occupied.append(guard)
                    break
            else:
                raise ValueError("group name must be adjacent to an unobstructed member")


def check_drawing(cell: Circuit, profile: Readability, drawing: Drawing) -> None:
    if drawing.semantic_sha256 != _electrical(cell):
        raise ValueError("drawing electrical identity mismatch")
    frames = {f.master: f for f in profile.symbols}
    slots = {s.instance: s for s in profile.slots}
    contacts: dict[XY, str] = {}
    for i in cell.instances:
        x, y = drawing.origins[i.name]
        frame = display_frame(frames[_master(i, slots[i.name])], i.name in profile.mirrored_y)
        for pin in frame.pins:
            contacts[x + pin.at[0], y + pin.at[1]] = i.connections[pin.terminal]
    contacts.update((drawing.ports[p.name], p.net) for p in cell.ports)
    graphs: dict[str, dict[XY, set[XY]]] = defaultdict(dict)
    segments = drawing.segments
    crossings = set()
    named: dict[str, set[XY]] = defaultdict(set)
    if profile.prefer_direct_wires or profile.schema_version >= 6:
        for port in cell.ports:
            if port.name == port.net and port.net not in profile.label_nets:
                named[port.net].add(drawing.ports[port.name])
    if profile.schema_version >= 2:
        from collections import Counter

        from cadence_mcp_bridge.research_circuit import Mos
        from cadence_mcp_bridge.schematic_readability import passive_text

        required = (
            [("instance", i.name) for i in cell.instances]
            + [("dimensions", i.name) for i in cell.instances if isinstance(i, Mos)]
            + [
                ("value", i.name)
                for i in cell.instances
                if profile.passive_values and passive_text(i)
            ]
            + [
                ("group", g)
                for g in {s.group for s in profile.slots}
                if profile.schema_version < 6
                or any(n.role == "group" and n.name == g for n in drawing.annotations)
            ]
            + [("port", p.name) for p in cell.ports]
        )
        if Counter((n.role, n.name) for n in drawing.annotations) != Counter(required):
            raise ValueError("missing or duplicate display annotation")
        names = {i.name: i for i in cell.instances}
        from cadence_mcp_bridge.schematic_placement import dimensions, width

        for n in drawing.annotations:
            text_expected = passive_text(names[n.name]) if n.role == "value" else None
            if profile.schema_version >= 4 and n.role == "dimensions":
                device = names[n.name]
                if not isinstance(device, Mos):
                    raise ValueError("dimensions require a MOS device")
                text_expected = dimensions(device)
            if n.text != text_expected:
                raise ValueError("display value differs from the electrical declaration")
            if profile.schema_version >= 4:
                x, y = n.at
                if n.bounds != (x, y, x + width(profile, n.text or n.name, n.height), y + n.height):
                    raise ValueError("display text bounds differ from planned width")
        boxes: list[tuple[int, int, int, int]] = []
        for i in cell.instances:
            x, y = drawing.origins[i.name]
            lft, bot, rgt, top = display_frame(
                frames[_master(i, slots[i.name])], i.name in profile.mirrored_y
            ).bbox
            body = lft + x, bot + y, rgt + x, top + y
            if profile.schema_version >= 4 and any(_overlap(body, b) for b in boxes):
                raise ValueError("overlapping measured symbol bodies")
            boxes.append(body)
        if profile.schema_version >= 5:
            _check_captions(cell, profile, drawing, boxes)
        for note in drawing.annotations:
            if any(_overlap(note.bounds, obstacle) for obstacle in boxes) or any(
                _overlap(note.bounds, s.bounds) for s in drawing.labels
            ):
                raise ValueError("display annotation overlaps symbol or label")
            boxes.append(note.bounds)
    for label in drawing.labels:
        seg = label.segment
        if seg not in segments or seg.stop != label.at:
            raise ValueError("label is detached from named conductor")
        named[seg.net].add(label.at)
    for index, seg in enumerate(segments):
        p, q = seg.start, seg.stop
        if (p[0] == q[0]) == (p[1] == q[1]) or seg.net not in cell.nets:
            raise ValueError("zero, diagonal or unexpected wire")
        graph = graphs[seg.net]
        if q in graph.get(p, set()):
            raise ValueError("duplicate wire edge")
        graph.setdefault(p, set()).add(q)
        graph.setdefault(q, set()).add(p)
        box = _segment_box(p, q)
        for other in segments[:index]:
            a, b = other.start, other.stop
            other_box = _segment_box(a, b)
            if not _overlap(box, other_box):
                continue
            shared = {p, q} & {a, b}
            if (p[0] == q[0]) == (a[0] == b[0]) and (
                len(shared) != 1
                or any(_inside(box, v) for v in {a, b} - shared)
                or any(_inside(other_box, v) for v in {p, q} - shared)
            ):
                raise ValueError("overlapping conductor segments")
            if shared:
                if seg.net != other.net:
                    raise ValueError("foreign conductors meet at endpoint")
                continue
            point = (p[0], a[1]) if p[0] == q[0] else (a[0], p[1])
            if point in (p, q, a, b) or seg.net == other.net:
                raise ValueError("unresolved wire junction")
            crossings.add(point)
        if any(_overlap(box, label.bounds) for label in drawing.labels):
            raise ValueError("wire under reserved label text")
        if any(_overlap(box, note.bounds) for note in drawing.annotations):
            raise ValueError("wire under display annotation")
    if crossings != set(drawing.crossings):
        raise ValueError("nonconnecting crossing inventory mismatch")
    junctions = set()
    for net in cell.nets:
        graph = graphs[net]
        expected = {p for p, n in contacts.items() if n == net}
        if not expected.issubset(graph):
            raise ValueError("required wire contact missing")
        unseen = set(graph)
        while unseen:
            component = set()
            stack = [next(iter(unseen))]
            while stack:
                node = stack.pop()
                if node in component:
                    continue
                component.add(node)
                stack.extend(graph[node] - component)
                adjacent = len(graph[node])
                if profile.schema_version >= 2 and adjacent > 3:
                    raise ValueError("four-way solder dot on a crossover")
                if adjacent > 2:
                    junctions.add(node)
                if adjacent == 1 and node not in expected and node not in named[net]:
                    raise ValueError("dangling wire without pin or label")
            if not (component & expected and component & named[net]):
                raise ValueError("unnamed or orphan wire island")
            unseen.difference_update(component)
            if unseen and net not in profile.label_nets:
                raise ValueError("local signal split into disconnected islands")
    if junctions != set(drawing.junctions):
        raise ValueError("junction inventory mismatch")


def verify_native_shape_rows(
    rows: list[str], profile: Readability, drawing: Drawing
) -> dict[str, int]:
    """Check C1's retained READABLE_SHAPE rows. The caller authenticates the complete capture."""
    import json
    import re
    from collections import Counter
    from decimal import Decimal

    from cadence_mcp_bridge.schematic_readability import Segment, wire_spans

    scalar = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
    pair = re.compile(rf"\(({scalar}) ({scalar})\)")
    grid = Decimal(profile.style.grid)

    def pt(x: Decimal, y: Decimal) -> XY:
        if x / grid != int(x / grid) or y / grid != int(y / grid):
            raise ValueError("off-grid native point")
        return int(x / grid), int(y / grid)

    def coords(text: str) -> list[tuple[Decimal, Decimal]]:
        if not text.startswith("(") or not text.endswith(")"):
            raise ValueError("native point array missing")
        inner = text[1:-1]
        matches = list(pair.finditer(inner))
        if not matches or inner != " ".join(m.group() for m in matches):
            raise ValueError("invalid native point array")
        return [(Decimal(m[1]), Decimal(m[2])) for m in matches]

    if len(rows) > 4096 or any(len(row) > 4096 for row in rows):
        raise ValueError("shape frame exceeds bounds")
    lines: list[Segment] = []
    wire_objects = 0
    labels = []
    junctions = []
    for row in rows:
        if not row.startswith("READABLE_SHAPE|"):
            continue
        fields = row.split("|")
        if len(fields) == 8 and fields[1] == "FIGURE":
            _, _, net, kind, layer, purpose, bbox, points = fields
            if layer != '"wire"':
                continue
            if purpose != '"drawing"':
                raise ValueError("unexpected wire figure")
            if kind == '"ellipse"':
                low, high = coords(bbox)
                if low[0] >= high[0] or high[0] - low[0] != high[1] - low[1]:
                    raise ValueError("invalid junction dot")
                junctions.append(pt((low[0] + high[0]) / 2, (low[1] + high[1]) / 2))
            elif kind in ('"line"', '"path"'):
                wire_objects += 1
                vertices = [pt(x, y) for x, y in coords(points)]
                if len(vertices) < 2:
                    raise ValueError("empty native edge")
                lines.extend(
                    Segment(net=json.loads(net), start=a, stop=b)
                    for a, b in zip(vertices, vertices[1:], strict=False)
                )
            else:
                raise ValueError("unrecognized wire figure")
        elif len(fields) == 10 and fields[1] == "LABEL":
            _, _, net, layer, purpose, text, anchor, justify, height, parent = fields
            if layer != '"wire"':
                continue
            netname = json.loads(net)
            xy = pair.fullmatch(anchor)
            if (
                purpose != '"label"'
                or not xy
                or text != net
                or not re.fullmatch(r'\("(line|path)" ' + re.escape(net) + r"\)", parent)
            ):
                raise ValueError("wire label has no matching conductor")
            labels.append(
                (netname, pt(Decimal(xy[1]), Decimal(xy[2])), json.loads(justify), Decimal(height))
            )
        else:
            raise ValueError("malformed native shape")
    actual = wire_spans(lines)
    if actual != wire_spans(drawing.segments):
        raise ValueError("native named wire coverage differs")
    if Counter(junctions) != Counter(drawing.junctions):
        raise ValueError("native junction dots differ")
    if Counter(labels) != Counter(
        (label.segment.net, label.at, label.justify, grid * profile.style.text_height)
        for label in drawing.labels
    ):
        raise ValueError("native wire labels differ")
    return {
        "wire_objects": wire_objects,
        "named_spans": len(actual),
        "junctions": len(junctions),
        "labels": len(labels),
    }
