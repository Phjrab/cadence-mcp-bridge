"""Local grid packing for newly planned (v4+) schematic sheets."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import localcontext
from typing import TYPE_CHECKING

from cadence_mcp_bridge.schematic_readability import (
    XY,
    Annotation,
    Box,
    ColumnGap,
    Focus,
    Readability,
    Segment,
    StageSlot,
    SymbolFrame,
    _bounds,
    _expanded,
    _focus,
    _master,
    _overlap,
    display_frame,
    passive_text,
)

if TYPE_CHECKING:
    from cadence_mcp_bridge.research_circuit import Circuit, Mos


def dimensions(inst: Mos) -> str:
    # Use the same literal on the drawing, in the native note and on reopen.
    from cadence_mcp_bridge.generic_schematic_native import eng

    g = inst.geometry
    with localcontext() as ctx:
        ctx.prec = 128
        return f"W/L {eng(g.w.metres())}/{eng(g.length.metres())} m{g.multiplier} f{g.fingers}"


def width(profile: Readability, text: str, height: int) -> int:
    """Return the displayed advance in grid ticks, including the last glyph."""
    measured = profile.text_widths.get(f"{height}:{text}")
    if measured is not None:
        return measured
    # The host preview uses these proportional advances and SVG textLength.
    # Sites with different stick fonts can supply their observed widths.
    units = sum(
        35 if c in " ilI1.:!/" else 95 if c in "mwMW@" else 72 if c.isupper() else 62 for c in text
    )
    return max(1, (units * height + 99) // 100)


class Congestion(ValueError):
    """The obstacle or blocked pin that needs room on the next attempt."""

    def __init__(self, reason: str, at: XY, axis: int | None = None) -> None:
        self.at = at
        self.axis = axis
        super().__init__(reason)


@dataclass
class Packing:
    # Each entry belongs to one inter-column or inter-row gap. Keep aligned
    # stacks and MY offsets together when moving the far side of a cut.
    extra: dict[tuple[int, int], int] = field(default_factory=dict)
    reasons: dict[tuple[int, int], str] = field(default_factory=dict)
    cuts: dict[tuple[int, int], int] = field(default_factory=dict)
    columns: dict[int, tuple[int, int]] = field(default_factory=dict)
    spans: dict[tuple[int, int], tuple[int, int]] = field(default_factory=dict)
    partner: dict[tuple[int, int], tuple[int, int]] = field(default_factory=dict)
    widths: dict[int, int] = field(default_factory=dict)
    capped: set[tuple[int, int]] = field(default_factory=set)
    wires_first: bool = False
    optimize: bool = False

    def adjust(self, key: tuple[int, int], delta: int) -> None:
        for cut in {key, self.partner.get(key, key)}:
            self.extra[cut] = self.extra.get(cut, 0) + delta

    def relax(self, problem: Congestion) -> bool:
        options = [
            (abs(problem.at[axis] - pos) + 2 * self.extra.get((axis, i), 0), axis, i)
            for (axis, i), pos in self.cuts.items()
            if (problem.axis is None or axis == problem.axis) and (axis, i) not in self.capped
        ]
        if not options:
            return False
        _, axis, i = min(options)
        key = (axis, i)
        self.adjust(key, 1)
        self.reasons[key] = str(problem)
        if key in self.partner:
            self.reasons[self.partner[key]] = "mirror symmetry across the congested channel"
        return True

    def origins(
        self,
        cell: Circuit,
        profile: Readability,
        frames: dict[str, SymbolFrame],
        slots: dict[str, StageSlot],
        shifts: dict[str, int],
    ) -> dict[str, XY]:
        pad = profile.style.clearance
        # Reserve only the real projections of pins facing the gap. Parallel
        # routing tracks consume the remaining free ticks, on demand.
        cols: dict[int, list[Box]] = defaultdict(list)
        rows: dict[int, list[Box]] = defaultdict(list)
        signatures: dict[int, list[tuple[int, str, Box]]] = defaultdict(list)
        for inst in cell.instances:
            s = slots[inst.name]
            f = display_frame(frames[_master(inst, s)], inst.name in profile.mirrored_y)
            a, b, c, d = f.bbox
            sides: dict[str, int] = {}
            for pin in f.pins:
                reach = (
                    1
                    if (
                        profile.prefer_direct_wires
                        and pin.terminal == "B"
                        and inst.connections.get("B") == inst.connections.get("S")
                    )
                    else pad
                )
                sides[pin.side] = max(sides.get(pin.side, 0), reach)
            dx = shifts[inst.name]
            self.widths[s.column] = min(self.widths.get(s.column, c - a), c - a)
            signatures[s.column].append((s.row, inst.kind, f.bbox))
            cols[s.column].append((a + dx, sides.get("left", 0), c + dx, sides.get("right", 0)))
            rows[s.row].append((-d, sides.get("top", 0), -b, sides.get("bottom", 0)))

        # Reflection-symmetric device banks retain a common axis when a
        # local routing failure affects only one side.
        pattern = [sorted(signatures[i]) for i in sorted(cols)]
        if pattern == pattern[::-1]:
            boundaries = sorted(cols)[1:]
            for first, second in zip(boundaries, reversed(boundaries), strict=True):
                if first != second:
                    self.partner[0, first] = (0, second)

        def positions(axis: int, groups: dict[int, list[Box]]) -> dict[int, int]:
            points: dict[int, int] = {}
            last = edge = 0
            for i, items in sorted(groups.items()):
                lo = min(a for a, _, _, _ in items)
                hi = max(c for _, _, c, _ in items)
                start = min(a - p for a, p, _, _ in items)
                if points:
                    x = max(last + pad - lo, edge + 1 - start) + self.extra.get((axis, i), 0)
                    self.cuts[axis, i] = (1 if axis == 0 else -1) * ((last + lo + x) // 2)
                    self.spans[axis, i] = (last, lo + x) if axis == 0 else (-lo - x, -last)
                else:
                    x = 0
                points[i] = x
                last = x + hi
                edge = x + max(c + q for _, _, c, q in items)
                if axis == 0:
                    self.columns[i] = (x + lo, last)
            return points

        xs, ys = positions(0, cols), positions(1, rows)
        if profile.schema_version >= 5:
            # A label can never buy horizontal space beyond the two-width
            # target. A coupled pair must have room on both sides.
            self.capped.clear()
            for gap in self.report(()):
                if gap.pitch_ticks + 1 > 2 * gap.width_ticks:
                    key = (0, gap.right)
                    self.capped.update((key, self.partner.get(key, key)))
        return {n: (xs[s.column] + shifts[n], -ys[s.row]) for n, s in slots.items()}

    def tracks(self, key: tuple[int, int], segments: tuple[Segment, ...]) -> int:
        """Collinear branches can share a track. Perpendicular crossings need none."""
        axis, _ = key
        lo, hi = self.spans[key]
        return len({s.start[axis] for s in segments if lo < s.start[axis] == s.stop[axis] < hi})

    def spare(self, key: tuple[int, int], segments: tuple[Segment, ...]) -> bool:
        # A channel of N distinct routed tracks needs N interior coordinates.
        # Never trim the last occupied tick, even if a detour could be found.
        for cut in {key, self.partner.get(key, key)}:
            lo, hi = self.spans[cut]
            if hi - lo - 1 <= self.tracks(cut, segments):
                return False
        return True

    def report(self, segments: tuple[Segment, ...]) -> tuple[ColumnGap, ...]:
        from itertools import pairwise

        gaps = []
        for (left, (a, b)), (right, (c, d)) in pairwise(self.columns.items()):
            pitch = (c + d - a - b) / 2
            narrow = min(self.widths[left], self.widths[right])
            tracks = self.tracks((0, right), segments)
            reason = None
            if pitch > 2 * narrow:
                reason = self.reasons.get((0, right), "measured symbol widths and pin clearance")
                if tracks:
                    reason += f" ({tracks} routed tracks)"
            gaps.append(
                ColumnGap(
                    left=left,
                    right=right,
                    pitch_ticks=pitch,
                    width_ticks=narrow,
                    ratio=pitch / narrow,
                    tracks=tracks,
                    extra_ticks=self.extra.get((0, right), 0),
                    reason=reason,
                )
            )
        return tuple(gaps)


def caption_guard(body: Box, block: Box) -> tuple[str, Box]:
    """Reserve both lines, the space between them and the strip to their owner."""
    a, b, c, d = body
    x, y, u, v = block
    if min(c, u) > max(a, x):
        if y == d + 2:
            return "above", (x, d + 1, u, v)
        if v == b - 2:
            return "below", (x, y, u, b - 1)
    if min(d, v) > max(b, y):
        if x == c + 2:
            return "right", (c + 1, y, u, v)
        if u == a - 2:
            return "left", (x, y, a - 1, v)
    raise ValueError("display caption is detached from its symbol")


@dataclass(frozen=True)
class _Caption:
    body: Box
    name: str
    height: int
    name_width: int
    value: str | None
    value_width: int
    value_height: int
    mos: bool

    def layout(self, side: str, offset: int, align: int) -> tuple[Box, list[Annotation]] | None:
        a, b, c, d = self.body
        w = max(self.name_width, self.value_width)
        h = self.height + (self.value_height + 1 if self.value else 0)
        if side in ("above", "below"):
            anchor = (a + c) // 2 + offset
            x = anchor - (w if align < 0 else w // 2 if not align else 0)
            y = d + 2 if side == "above" else b - 2 - h
            if min(c, x + w) <= max(a, x):
                return None
        else:
            x = c + 2 if side == "right" else a - 2 - w
            y = (b + d - h) // 2 + offset
            if min(d, y + h) <= max(b, y):
                return None

        def line_x(length: int) -> int:
            return x + (w - length if align < 0 else w // 2 - length // 2 if not align else 0)

        nx, ny = line_x(self.name_width), y + h - self.height
        if side in ("above", "below") and min(c, nx + self.name_width) <= max(a, nx):
            return None
        _, guard = caption_guard(self.body, (x, y, x + w, y + h))
        name = Annotation(
            role="instance",
            name=self.name,
            height=self.height,
            at=(nx, ny),
            bounds=(nx, ny, nx + self.name_width, ny + self.height),
        )
        lines = [name]
        if self.value:
            vx = line_x(self.value_width)
            lines.append(
                Annotation(
                    role="dimensions" if self.mos else "value",
                    name=self.name,
                    text=self.value,
                    height=self.value_height,
                    at=(vx, y),
                    bounds=(vx, y, vx + self.value_width, y + self.value_height),
                )
            )
        return guard, lines


def place_captions(
    cell: Circuit,
    profile: Readability,
    boxes: dict[str, Box],
    slots: dict[str, StageSlot],
    obstacles: Iterable[Box],
) -> tuple[list[Box], list[Annotation]]:
    """Pick one attachment and alignment per row and device kind before routing."""
    from cadence_mcp_bridge.research_circuit import Mos

    rows: dict[tuple[int, str], list[_Caption]] = defaultdict(list)
    spec = profile.overview_labels
    h = profile.style.text_height
    for inst in cell.instances:
        name = inst.name
        height = spec.height if spec and name in spec.instances else 3
        value = (
            dimensions(inst)
            if isinstance(inst, Mos)
            else (passive_text(inst) if profile.passive_values else None)
        )
        rows[slots[name].row, inst.kind].append(
            _Caption(
                boxes[name],
                name,
                height,
                width(profile, name, height),
                value,
                width(profile, value, h) if value else 0,
                h,
                isinstance(inst, Mos),
            )
        )
    occupied = list(obstacles)
    guards: list[Box] = []
    notes: list[Annotation] = []
    # Every trial has the same two-tick attachment distance. Offset slides the
    # stack along the symbol edge, keeping pin escape paths free.
    options = [(side, 0, 0) for side in ("above", "below")]
    for i in range(0, 33):
        for side in ("above", "below"):
            options.extend(((side, i, 1), (side, -i, -1)))
        for side, sign in (("right", 1), ("left", -1)):
            options.extend(((side, i, sign), (side, -i, sign)))
    # Constrain banks before isolated labels, longest text first.
    for bank in sorted(
        rows.values(),
        key=lambda row: (
            -len(row),
            -max(max(n.name_width, n.value_width) for n in row),
            row[0].name,
        ),
    ):
        bank.sort(key=lambda n: n.body)
        for side, offset, align in options:
            trial: list[Box] = []
            lines: list[Annotation] = []
            for caption in bank:
                placement = caption.layout(side, offset, align)
                if not placement:
                    break
                guard, content = placement
                if any(_overlap(guard, other) for other in occupied + trial):
                    break
                trial.append(guard)
                lines.extend(content)
            else:
                occupied.extend(trial)
                guards.extend(trial)
                notes.extend(lines)
                break
        else:
            a, b, c, d = _bounds(n.body for n in bank)
            raise Congestion(
                f"no aligned caption space for {bank[0].name} within two symbol widths",
                ((a + c) // 2, (b + d) // 2),
            )
    return guards, notes


def place_notes(
    cell: Circuit,
    profile: Readability,
    boxes: dict[str, Box],
    slots: dict[str, StageSlot],
    obstacles: Iterable[Box],
) -> list[Annotation]:
    """Try the side first if it fits. Otherwise tuck text above or below the body."""
    from cadence_mcp_bridge.research_circuit import Mos

    occupied = list(obstacles)
    notes: list[Annotation] = []
    spec = profile.overview_labels
    h = profile.style.text_height
    pad = profile.style.clearance

    def add(note: Annotation, body: Box) -> None:
        a, b, c, d = body
        size = note.height
        w = width(profile, note.text or note.name, size)
        lines = note.role in ("dimensions", "value")
        y = (b + d) // 2 + (-size - 1 if lines else 1)
        # Keep the in-row label inside the existing device bank. Long text
        # can span unused space across rows without inflating a column.
        choices: list[XY] = []
        if note.role != "group" and c + 2 + w <= right:
            choices.append((c + 2, y))
        middle = (a + c - w) // 2
        # Off-centre alternatives keep the top and bottom escape tracks free.
        anchors = (middle, a, c - w, (a + c) // 2 + 2, (a + c) // 2 - 2 - w)
        for step in range(0, min(64, 2 * pad + 2 * size + 5)):
            above = d + 1 + step
            below = b - 1 - size - step
            for level in (below, above) if lines else (above, below):
                choices.extend((x, level) for x in anchors)
        choices.extend(((c + 2, y), (a - 2 - w, y)))
        for x, y in choices:
            rect = x, y, x + w, y + size
            if not any(_overlap(rect, other) for other in occupied):
                occupied.append(rect)
                notes.append(note.model_copy(update={"at": (x, y), "bounds": rect}))
                return
        raise Congestion(f"no clear {note.role} text for {note.name}", ((a + c) // 2, (b + d) // 2))

    right = max(box[2] for box in boxes.values())
    groups: dict[str, list[Box]] = defaultdict(list)
    for inst in sorted(cell.instances, key=lambda i: (slots[i.name].row, slots[i.name].column)):
        name = inst.name
        body = boxes[name]
        groups[slots[name].group].append(body)
        if profile.schema_version >= 5:
            continue
        size = spec.height if spec and name in spec.instances else 3
        note = Annotation(role="instance", name=name, height=size, at=(0, 0), bounds=body)
        add(note, body)
        if isinstance(inst, Mos):
            add(
                note.model_copy(update=dict(role="dimensions", height=1, text=dimensions(inst))),
                body,
            )
        elif profile.passive_values and (value := passive_text(inst)):
            add(note.model_copy(update=dict(role="value", height=h, text=value)), body)
    for group, members in sorted(groups.items()):
        body = _bounds(members)
        size = spec.height if spec and group in spec.groups else h
        if profile.schema_version >= 6:
            # Group headings never move a conductor. A heading must fit
            # immediately against the edge of one of its own members.
            w = width(profile, group, size)
            for a, b, c, d in members:
                if w > c - a:
                    continue
                for x, y in (
                    (a, d + 2),
                    (c - w, d + 2),
                    (a, b - size - 2),
                    (c - w, b - size - 2),
                    (c + 2, d - size),
                    (a - w - 2, d - size),
                    (c + 2, b),
                    (a - w - 2, b),
                ):
                    rect = x, y, x + w, y + size
                    _, guard = caption_guard((a, b, c, d), rect)
                    if not any(_overlap(guard, o) for o in occupied):
                        notes.append(
                            Annotation(
                                role="group", name=group, height=size, at=(x, y), bounds=rect
                            )
                        )
                        occupied.append(guard)
                        break
                else:
                    continue
                break
            continue
        add(Annotation(role="group", name=group, height=size, at=(0, 0), bounds=body), body)
    return notes


def block_views(
    profile: Readability, boxes: dict[str, Box], notes: list[Annotation], fit: bool
) -> list[Focus]:
    groups: dict[str, list[str]] = defaultdict(list)
    for s in profile.slots:
        groups[s.group].append(s.instance)
    views: list[Focus] = []

    def split(group: str, members: list[str], suffix: str) -> None:
        parts = [boxes[m] for m in members]
        parts.extend(
            n.bounds
            for n in notes
            if (n.role in ("instance", "dimensions", "value") and n.name in members)
            or (not suffix and n.role == "group" and n.name == group)
        )
        box = _expanded(_bounds(parts), 2 * profile.style.clearance)
        view, readable = _focus(f"block-{group}{suffix}", box, profile.style)
        small = any(
            min(b[2] - b[0], b[3] - b[1]) * view.pixels_per_tick < 24 for b in parts[: len(members)]
        )
        if (
            not fit
            and len(members) > 1
            and (not readable or small or (not suffix and len(groups) == 1))
        ):
            axis = 0 if box[2] - box[0] >= box[3] - box[1] else 1
            members = sorted(members, key=lambda m: boxes[m][axis])
            half = len(members) // 2
            split(group, members[:half], suffix + ".1")
            split(group, members[half:], suffix + ".2")
        else:
            views.append(view)

    for group, members in sorted(groups.items()):
        split(group, members, "")
    return views
