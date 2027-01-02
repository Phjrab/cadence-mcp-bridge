"""Measure and compare conductor trees for new v6 schematic plans."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from cadence_mcp_bridge.schematic_placement import Congestion, Packing
from cadence_mcp_bridge.schematic_readability import (
    XY,
    Box,
    Drawing,
    Readability,
    Segment,
    _draw,
    _length,
    _segment_box,
)
from cadence_mcp_bridge.variable_contracts import VariableModel

if TYPE_CHECKING:
    from cadence_mcp_bridge.research_circuit import Circuit


class RouteMetrics(VariableModel):
    crossings: int
    bends: int
    length_ticks: int

    def rank(self) -> tuple[int, int, int, int]:
        # A small improvement must not pay for a trip around the entire sheet.
        cost = self.length_ticks + 16 * self.bends + 72 * self.crossings
        return cost, self.crossings, self.bends, self.length_ticks


def route_metrics(drawing: Drawing) -> RouteMetrics:
    """Ignore straight splits and branches. Count each physical edge once."""
    neighbors: dict[tuple[str, XY], set[XY]] = defaultdict(set)
    length = 0
    for s in drawing.segments:
        neighbors[s.net, s.start].add(s.stop)
        neighbors[s.net, s.stop].add(s.start)
        length += _length(s.start, s.stop)
    bends = 0
    for peers in neighbors.values():
        if len(peers) == 2:
            a, b = peers
            bends += int(a[0] != b[0] and a[1] != b[1])
    return RouteMetrics(crossings=len(drawing.crossings), bends=bends, length_ticks=length)


def port_tracks(
    cell: Circuit,
    profile: Readability,
    leads: dict[str, list[tuple[XY, XY]]],
    rail_sources: dict[tuple[str, str], list[XY]],
    bulk: list[tuple[str, XY]],
    pad: int,
) -> dict[str, int]:
    """Align ports with existing leads. Fan multiple outputs away from the nearest tap."""
    result = {}
    reach = max(map(abs, profile.port_symbol.bbox)) if profile.port_symbol else 0
    step = max(2 * reach + pad, 2 * profile.style.text_height + 5)
    for side in ("left", "right", "top", "bottom"):
        candidates = []
        horizontal = side in ("left", "right")
        for port in cell.ports:
            if profile.port_sides[port.name] != side or port.name in profile.port_anchors:
                continue
            rows = leads.get(port.net, [])
            if not rows:
                continue
            if not horizontal:
                bodies = [p for n, p in bulk if n == port.net]
                if len(bodies) == 1 and len(rail_sources.get((port.net, side), ())) < 2:
                    result[port.name] = bodies[0][0]
                elif len(rows) == 1:
                    result[port.name] = rows[0][1][0]
                continue
            matching = [
                end for p, end in rows if p[1] == end[1] and (end[0] < p[0]) == (side == "left")
            ]
            sign = 1 if side == "left" else -1
            if matching:
                tip = min(matching, key=lambda q: sign * q[0])
                candidates.append((0, sign * tip[0], port.name, tip[1], -1))
                continue
            # A port joining a series stack can meet the straight run at a T.
            series = [
                (a[1] - b[1], b)
                for a in rail_sources.get((port.net, "bottom"), ())
                for b in rail_sources.get((port.net, "top"), ())
                if a[0] == b[0] and a[1] > b[1]
            ]
            if series:
                _, tip = min(series)
                candidates.append((1, sign * tip[0], port.name, tip[1], -1))
            else:
                start, tip = min(rows, key=lambda pair: sign * pair[1][0])
                candidates.append(
                    (2, sign * tip[0], port.name, tip[1], 1 if tip[1] > start[1] else -1)
                )
        occupied: list[int] = []
        for _, _, name, track, direction in sorted(candidates):
            while any(abs(track - y) < step for y in occupied):
                track += direction * step
            occupied.append(track)
            result[name] = track
    return result


def bulk_corridors(
    drops: list[tuple[XY, XY]],
    rails: dict[str, tuple[str, XY]],
    bulk: list[tuple[str, XY]],
) -> list[Box]:
    """Protect the vertical escape before fitting labels, including body-only rails."""
    keep: list[Box] = []
    for start, end in drops:
        corner = (start[0], end[1])
        keep.extend((_segment_box(start, corner), _segment_box(corner, end)))
    for net, start in bulk:
        if net in rails:
            keep.append(_segment_box(start, (start[0], rails[net][1][1])))
    return keep


def check_bulk(
    segments: list[Segment],
    drops: list[tuple[XY, XY]],
    rails: dict[str, tuple[str, XY]],
    bulk: list[tuple[str, XY]],
) -> None:
    # Stop at the first rail tap. A lone elbow must keep approaching its
    # destination, even when an obstacle would make a U-turn cheaper.
    graph: dict[XY, set[XY]] = defaultdict(set)
    for s in segments:
        graph[s.start].add(s.stop)
        graph[s.stop].add(s.start)
    for start, dest in [*drops, *((p, rails[n][1]) for n, p in bulk if n in rails)]:
        if start[1] == dest[1]:
            continue
        steps = [
            q
            for q in graph[start]
            if q[0] == start[0] and (q[1] - start[1]) * (dest[1] - start[1]) > 0
        ]
        if not steps:
            raise Congestion("body tie needs a direct supply escape", start, 0)
        prev, point = start, steps[0]
        while point != dest and len(graph[point]) == 2:
            (q,) = graph[point] - {prev}
            if _length(point, q) + _length(q, dest) != _length(point, dest):
                raise Congestion("body tie detours away from its supply", start, 0)
            prev, point = point, q


def best_drawing(cell: Circuit, profile: Readability) -> Drawing:
    """Compare verified plans. Try space for straight runs before detouring around text."""
    best: Drawing | None = None
    chosen = Packing()
    rank: tuple[int, int, int, int] | None = None
    reason = "no legal placement"
    # First place captions against finished wires, then try reserving captions
    # up front. Spacing changes are bounded independently at each column.
    if cell.ports or any(i.kind in ("nmos", "pmos") for i in cell.instances):
        profile = profile.model_copy(update={"prefer_direct_wires": True})
    seed = Packing(wires_first=True, optimize=True)
    seen: set[tuple[bool, tuple[tuple[tuple[int, int], int], ...]]] = set()

    def trial(state: Packing, *, retries: int = 0) -> None:
        nonlocal best, rank, reason, chosen
        for attempt in range(retries + 1):
            key = state.wires_first, tuple(sorted(state.extra.items()))
            if key in seen:
                return
            seen.add(key)
            try:
                drawing = _draw(cell, profile, state)
            except Congestion as exc:
                reason = str(exc)
                if attempt == retries or not state.relax(exc):
                    return
                continue
            except ValueError as exc:
                reason = str(exc)
                return
            quality = route_metrics(drawing).rank()
            if rank is None or quality < rank:
                best, rank, chosen = drawing, quality, state
            return

    trial(seed)
    limits = {g.right: max(0, int(2 * g.width_ticks - g.pitch_ticks)) for g in seed.report(())}
    for i, limit in list(limits.items()):
        peer = seed.partner.get((0, i))
        if peer:
            limits[i] = min(limit, limits[peer[1]])
    row_cuts = [k for k in seed.cuts if k[0] == 1]
    for wires_first in (True, False):
        if not wires_first:
            trial(Packing(optimize=True), retries=8 if not cell.ports else 0)
        for half in (True, False):
            extra = {
                (0, i): (min(limit, (limit + 1) // 2 + 1) if half else limit)
                for i, limit in limits.items()
                if limit
            }
            if extra:
                trial(Packing(wires_first=wires_first, optimize=True, extra=extra))
        if row_cuts and (best is None or not cell.ports):
            for height in (3, 5):
                trial(
                    Packing(
                        wires_first=wires_first,
                        optimize=True,
                        extra={k: profile.style.text_height + height for k in row_cuts},
                    )
                )
    if best is None:
        # Irregular banks can require both row and column room. Open just
        # the congested cut and its mirror partner, one tick at a time.
        seen.clear()
        trial(Packing(optimize=True), retries=32)
    if best is None:
        raise ValueError(f"cannot route {cell.name} within two symbol widths: {reason}")
    # Try removing spare expansion at the winning cuts without accepting
    # extra detours. Limit probes even for large repeated banks.
    for key in sorted(chosen.extra)[:6]:
        if key > chosen.partner.get(key, key):
            continue
        count = chosen.extra.get(key, 0)
        for drop in dict.fromkeys((count, (count + 1) // 2, 1)):
            if not drop:
                continue
            smaller = Packing(
                wires_first=chosen.wires_first,
                optimize=True,
                extra=chosen.extra.copy(),
                partner=chosen.partner.copy(),
            )
            smaller.adjust(key, -drop)
            smaller.extra = {k: v for k, v in smaller.extra.items() if v}
            trial(smaller)
            if chosen is smaller:
                break
    return best
