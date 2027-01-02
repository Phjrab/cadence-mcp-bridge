"""Geometry estimates for registered supply/return nets on a validated drawing."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from decimal import Decimal
from itertools import pairwise
from typing import NamedTuple

from cadence_mcp_bridge.personal_draw_data import transform
from cadence_mcp_bridge.personal_registration import Data


class Point(NamedTuple):
    layer: str
    x: int
    y: int


class Segment(NamedTuple):
    a: Point
    b: Point
    width: int

    def contains(self, p: Point) -> bool:
        return (
            self.a.layer == p.layer and self.a.x <= p.x <= self.b.x and self.a.y <= p.y <= self.b.y
        )


def _sharing(
    lines: list[Segment],
    vias: list[tuple[Point, Point]],
    taps: list[tuple[str, Point]],
    incomplete: bool,
) -> Data:
    """Trace a radial network from its feed, splitting wires at actual junctions."""
    unknown = dict(status="not_evaluated", shared_segments=None, shared_length_dbu=None)
    if incomplete or not taps or not any(d == "feed" for d, _ in taps):
        return unknown
    points = {p for _, p in taps} | {p for pair in vias for p in pair}
    points.update(p for line in lines for p in (line.a, line.b))
    # Bound work for large meshes. Never invent a path through an ambiguous mesh.
    if len(points) * len(lines) > 1_000_000:
        return unknown
    # A same-layer crossing joins the conductors even when neither route
    # lists a vertex there. Include it before deciding whether this is a tree.
    horizontal = [line for line in lines if line.a.y == line.b.y]
    vertical = [line for line in lines if line.a.x == line.b.x]
    if len(horizontal) * len(vertical) > 1_000_000:
        return unknown
    for h in horizontal:
        for v in vertical:
            crossing = Point(h.a.layer, v.a.x, h.a.y)
            if h.contains(crossing) and v.contains(crossing):
                points.add(crossing)
                if len(points) * len(lines) > 1_000_000:
                    return unknown
    graph: dict[Point, set[Point]] = defaultdict(set)
    for a, b in vias:
        graph[a].add(b)
        graph[b].add(a)
    for line in lines:
        stops = sorted(p for p in points if line.contains(p))
        for a, b in pairwise(stops):
            graph[a].add(b)
            graph[b].add(a)
    feeds = {p for d, p in taps if d == "feed"}
    if (
        len(feeds) != 1
        or set(graph) != points
        or sum(map(len, graph.values())) != 2 * (len(points) - 1)
    ):
        return unknown
    root = feeds.pop()
    order = [root]
    parent: dict[Point, Point] = {}
    for node in order:
        for other in sorted(graph[node]):
            if other != root and other not in parent:
                order.append(other)
                parent[other] = node
    if len(order) != len(points):
        return unknown
    loads: dict[Point, set[str]] = defaultdict(set)
    for domain, p in taps:
        if domain != "feed":
            loads[p].add(domain)
    shared = []
    length = 0
    for node in reversed(order[1:]):
        up = parent[node]
        loads[up].update(loads[node])
        if len(loads[node]) == 2 and up.layer == node.layer:
            shared.append(dict(layer=node.layer, start=list(up[1:]), end=list(node[1:])))
            length += abs(up.x - node.x) + abs(up.y - node.y)
    if not loads[root]:
        return unknown
    return dict(status="traced", shared_segments=shared, shared_length_dbu=length)


def rail_metrics(
    spec: Data, plan: Data, domains: Mapping[str, str], sheets: dict[str, str]
) -> Data:
    rails = {n: k for n, k in spec["nets"].items() if k in ("supply", "ground")}
    lines: dict[str, list[Segment]] = defaultdict(list)
    vias: dict[str, list[tuple[Point, Point]]] = defaultdict(list)
    taps: dict[str, list[tuple[str, Point]]] = defaultdict(list)
    incomplete: set[str] = set()
    for route in plan["routes"]:
        net = route["net"]
        if net in rails:
            for a, b in pairwise(route["points"]):
                lo, hi = sorted((a, b))
                layer = route["layer"]
                lines[net].append(Segment(Point(layer, *lo), Point(layer, *hi), route["width"]))
    for via in plan["vias"]:
        template = spec["vias"][via["via"]]
        vias[via["net"]].append(
            (Point(template["lower"], *via["at"]), Point(template["upper"], *via["at"]))
        )

    def tap(net: str, layer: str, box: list[int], domain: str | None) -> None:
        if net not in rails:
            return
        x, y, u, v = box
        if domain is None or (x + u) % 2 or (y + v) % 2:
            incomplete.add(net)
        else:
            taps[net].append((domain, Point(layer, (x + u) // 2, (y + v) // 2)))

    for pin in plan["pins"]:
        tap(pin["net"], pin["layer"], pin["box"], "feed")
    for role in ("devices", "guards", "dummies"):
        for pose in plan[role]:
            for contact in spec["instances"][pose["id"]]["access"]:
                box = transform(contact["box"], pose["at"], pose["orientation"])
                tap(contact["net"], contact["layer"], box, domains.get(pose["id"]))
    results: Data = {}
    for net, role_name in sorted(rails.items()):
        lengths: Counter[str] = Counter()
        minimum: dict[str, int] = {}
        resistance: dict[str, Decimal] = defaultdict(Decimal)
        for a, b, width in lines[net]:
            distance = b.x - a.x + b.y - a.y
            lengths[a.layer] += distance
            minimum[a.layer] = min(width, minimum.get(a.layer, width))
            if a.layer in sheets:
                resistance[a.layer] += Decimal(sheets[a.layer]) * distance / width
        results[net] = dict(
            role=role_name,
            length_dbu=sum(lengths.values()),
            min_width_dbu=min(minimum.values(), default=None),
            via_count=len(vias[net]),
            layers={
                k: dict(
                    length_dbu=v,
                    min_width_dbu=minimum[k],
                    segment_sum_ohm=str(resistance[k]) if k in resistance else None,
                )
                for k, v in sorted(lengths.items())
            },
            segment_sum_ohm=(
                str(sum(resistance.values()))
                if lengths and lengths.keys() <= resistance.keys()
                else None
            ),
            domains=sorted({d for d, _ in taps[net] if d != "feed"}),
            sharing=_sharing(lines[net], vias[net], taps[net], net in incomplete),
        )
    return results
