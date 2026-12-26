"""Bounded two-layer channel planning and independent observed-geometry checks."""

from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import combinations, count, pairwise
from math import isqrt

Point = tuple[int, int]
Site = tuple[str, Point]
_MAX_DBU = (1 << 31) - 1


@dataclass(frozen=True)
class Box:
    x0: int
    y0: int
    x1: int
    y1: int

    def valid(self) -> bool:
        return (
            all(_whole(value, -_MAX_DBU) for value in (self.x0, self.y0, self.x1, self.y1))
            and self.x0 < self.x1
            and self.y0 < self.y1
        )

    def contains(self, other: "Box") -> bool:
        return (
            self.x0 <= other.x0 <= other.x1 <= self.x1
            and self.y0 <= other.y0 <= other.y1 <= self.y1
        )

    def gaps(self, other: "Box") -> Point:
        return (
            max(self.x0, other.x0) - min(self.x1, other.x1),
            max(self.y0, other.y0) - min(self.y1, other.y1),
        )

    def expand(self, amount: int) -> "Box":
        return Box(self.x0 - amount, self.y0 - amount, self.x1 + amount, self.y1 + amount)


@dataclass(frozen=True)
class Metal:
    name: str
    direction: str
    width: int
    spacing: int
    min_area: int
    obstacle_spacing: int


@dataclass(frozen=True)
class ViaRule:
    cut_size: int
    lower_enclosure: int
    upper_enclosure: int
    spacing: int


@dataclass(frozen=True)
class Registration:
    grid: int
    layers: tuple[Metal, Metal]
    via: ViaRule
    sensitive_clock_spacing: int


@dataclass(frozen=True)
class Net:
    name: str
    kind: str = "signal"


@dataclass(frozen=True)
class Port:
    name: str
    net: str
    layer: str
    box: Box
    access: Point


@dataclass(frozen=True)
class Obstacle:
    name: str
    layer: str
    box: Box


@dataclass(frozen=True)
class Problem:
    outline: Box
    nets: tuple[Net, ...]
    ports: tuple[Port, ...]
    obstacles: tuple[Obstacle, ...] = ()
    max_states: int = 5_000


@dataclass(frozen=True)
class Wire:
    net: str
    layer: str
    start: Point
    end: Point
    width: int


@dataclass(frozen=True)
class Landing:
    net: str
    box: Box


@dataclass(frozen=True)
class Via:
    net: str
    at: Point
    cut: Box
    lower: Landing | None
    upper: Landing | None


@dataclass(frozen=True)
class Route:
    wires: tuple[Wire, ...] = ()
    vias: tuple[Via, ...] = ()


@dataclass(frozen=True)
class Finding:
    code: str
    objects: tuple[str, ...]


@dataclass(frozen=True)
class NetLength:
    net: str
    centerline_by_layer: tuple[tuple[str, int], ...]
    vias: int


@dataclass(frozen=True)
class Review:
    findings: tuple[Finding, ...]
    lengths: tuple[NetLength, ...]

    @property
    def ok(self) -> bool:
        return not self.findings


@dataclass(frozen=True)
class Plan:
    route: Route | None
    reason: str
    states: int
    net: str | None = None
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class _Shape:
    label: str
    net: str
    layer: str
    box: Box
    port: bool = False


def _whole(value: int, minimum: int, maximum: int = _MAX_DBU) -> bool:
    return type(value) is int and minimum <= value <= maximum


def _point(point: Point, grid: int) -> bool:
    return (
        type(point) is tuple
        and len(point) == 2
        and all(_whole(value, -_MAX_DBU) and value % grid == 0 for value in point)
    )


def _name(name: str) -> bool:
    return type(name) is str and bool(name) and name.isprintable() and name.strip() == name


def _names(names: list[str]) -> bool:
    return all(map(_name, names)) and len(set(names)) == len(names)


def _port_geometry(port: Port, grid: int) -> bool:
    return (
        _name(port.layer)
        and _name(port.net)
        and type(port.box) is Box
        and port.box.valid()
        and _point(port.access, grid)
        and port.box.contains(Box(*port.access, *port.access))
    )


def _validate(reg: Registration, problem: Problem) -> None:
    if type(reg) is not Registration or type(problem) is not Problem:
        raise ValueError("Invalid channel registration or problem")
    if not _whole(reg.grid, 1) or not _whole(reg.sensitive_clock_spacing, 0):
        raise ValueError("Invalid grid or sensitive-to-clock spacing")
    if (
        type(reg.layers) is not tuple
        or len(reg.layers) != 2
        or any(type(layer) is not Metal or not _name(layer.direction) for layer in reg.layers)
        or not _names([layer.name for layer in reg.layers])
        or {layer.direction for layer in reg.layers} != {"H", "V"}
    ):
        raise ValueError("Expected distinct horizontal and vertical metal registrations")
    for layer in reg.layers:
        if (
            not _whole(layer.width, 2)
            or layer.width % 2
            or not _whole(layer.min_area, 1, _MAX_DBU**2)
            or not _whole(layer.spacing, 0)
            or not _whole(layer.obstacle_spacing, 0)
        ):
            raise ValueError("Invalid metal rule or unsupported odd registered width")
    via = reg.via
    if (
        type(via) is not ViaRule
        or not _whole(via.cut_size, 2)
        or via.cut_size % 2
        or not all(
            _whole(value, 0) for value in (via.lower_enclosure, via.upper_enclosure, via.spacing)
        )
    ):
        raise ValueError("Invalid via rule or unsupported odd registered cut")
    if (
        type(problem.outline) is not Box
        or not problem.outline.valid()
        or not _whole(problem.max_states, 1, 50_000)
    ):
        raise ValueError("Invalid outline or state limit outside 1..50000")
    box = problem.outline
    nx = box.x1 // reg.grid - (-(-box.x0 // reg.grid)) + 1
    ny = box.y1 // reg.grid - (-(-box.y0 // reg.grid)) + 1
    if (
        nx * ny > 4_096
        or type(problem.nets) is not tuple
        or type(problem.ports) is not tuple
        or type(problem.obstacles) is not tuple
        or len(problem.nets) > 32
        or len(problem.ports) > 64
        or len(problem.obstacles) > 128
    ):
        raise ValueError("Channel exceeds supported grid, port, or obstacle limit")
    if (
        any(type(net) is not Net or not _name(net.kind) for net in problem.nets)
        or any(type(port) is not Port for port in problem.ports)
        or any(type(obstacle) is not Obstacle for obstacle in problem.obstacles)
    ):
        raise ValueError("Invalid net, port, or obstacle record")
    nets = [net.name for net in problem.nets]
    layers = {layer.name for layer in reg.layers}
    if (
        not nets
        or not _names(nets)
        or any(net.kind not in {"signal", "sensitive", "clock"} for net in problem.nets)
        or not _names([port.name for port in problem.ports])
        or not _names([obstacle.name for obstacle in problem.obstacles])
    ):
        raise ValueError("Invalid or duplicate net, port, or obstacle identity")
    for port in problem.ports:
        if (
            not _port_geometry(port, reg.grid)
            or port.net not in nets
            or port.layer not in layers
            or not box.contains(port.box)
        ):
            raise ValueError(f"Invalid port registration: {port.name}")
    for net in nets:
        if sum(port.net == net for port in problem.ports) < 2:
            raise ValueError(f"Net requires at least two ports: {net}")
    for obstacle in problem.obstacles:
        if (
            not _name(obstacle.layer)
            or obstacle.layer not in layers
            or type(obstacle.box) is not Box
            or not obstacle.box.valid()
            or not box.contains(obstacle.box)
        ):
            raise ValueError(f"Invalid obstacle registration: {obstacle.name}")


def _ports(problem: Problem) -> list[_Shape]:
    return [
        _Shape(f"port:{port.name}", port.net, port.layer, port.box, True) for port in problem.ports
    ]


def _square(point: Point, half: int) -> Box:
    x, y = point
    return Box(x - half, y - half, x + half, y + half)


def _wire_box(wire: Wire) -> Box:
    x0, y0 = wire.start
    x1, y1 = wire.end
    return Box(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)).expand(wire.width // 2)


def _contacts(gaps: Point) -> bool:
    return max(gaps) <= 0 and min(gaps) < 0


def _too_close(gaps: Point, spacing: int) -> bool:
    return max(gaps) < spacing


def _shape_pair(
    first: _Shape,
    second: _Shape,
    rules: dict[str, Metal],
    kinds: dict[str, str],
    isolation: int,
) -> list[Finding]:
    if first.net == second.net:
        return []
    gaps = first.box.gaps(second.box)
    labels = (first.label, second.label)
    findings = []
    if first.layer == second.layer:
        if max(gaps) <= 0:
            findings.append(Finding("short", labels))
        elif _too_close(gaps, rules[first.layer].spacing):
            findings.append(Finding("metal_spacing", labels))
    if (
        isolation > 0
        and {kinds[first.net], kinds[second.net]} == {"sensitive", "clock"}
        and _too_close(gaps, isolation)
    ):
        findings.append(Finding("sensitive_clock_spacing", labels))
    return findings


def _location(shape: _Shape, problem: Problem, rule: Metal) -> list[Finding]:
    findings = []
    if not problem.outline.contains(shape.box):
        findings.append(Finding("outside_outline", (shape.label,)))
    for obstacle in problem.obstacles:
        if obstacle.layer == shape.layer and _touch_or_too_close(
            shape.box, obstacle.box, rule.obstacle_spacing
        ):
            findings.append(Finding("obstacle_clearance", (shape.label, obstacle.name)))
    return findings


def _interval_length(intervals: list[tuple[int, int]]) -> int:
    end = None
    total = 0
    for low, high in sorted(intervals):
        if end is None or low > end:
            total += high - low
            end = high
        elif high > end:
            total += high - end
            end = high
    return total


def _area(boxes: list[Box]) -> int:
    cuts = sorted({x for box in boxes for x in (box.x0, box.x1)})
    return sum(
        (right - left)
        * _interval_length(
            [(box.y0, box.y1) for box in boxes if box.x0 <= left and right <= box.x1]
        )
        for left, right in pairwise(cuts)
    )


def _reachable(graph: list[set[int]], root: int) -> set[int]:
    reached = {root}
    todo = deque([root])
    while todo:
        for neighbor in graph[todo.popleft()] - reached:
            reached.add(neighbor)
            todo.append(neighbor)
    return reached


def check_reopened(
    reg: Registration,
    problem: Problem,
    observed: Route,
    *,
    observed_ports: tuple[Port, ...],
) -> Review:
    """Check independently supplied square-ended wires, cuts, and actual landings."""
    _validate(reg, problem)
    if (
        type(observed_ports) is not tuple
        or len(observed_ports) > 64
        or any(type(port) is not Port for port in observed_ports)
        or not _names([port.name for port in observed_ports])
    ):
        return Review((Finding("invalid_observed_port_inventory", ()),), ())
    expected = {port.name: port for port in problem.ports}
    actual = {port.name: port for port in observed_ports}
    differences = [
        Finding("missing_observed_port", (name,)) for name in expected.keys() - actual.keys()
    ]
    differences.extend(
        Finding("unexpected_observed_port", (name,)) for name in actual.keys() - expected.keys()
    )
    differences.extend(
        Finding("observed_port_mismatch", (name,))
        for name in expected.keys() & actual.keys()
        if not _port_geometry(actual[name], reg.grid) or expected[name] != actual[name]
    )
    if differences:
        return Review(
            tuple(sorted(differences, key=lambda finding: (finding.code, finding.objects))),
            (),
        )
    return _review(reg, problem, observed, {net.name for net in problem.nets})


def _review(reg: Registration, problem: Problem, observed: Route, complete: set[str]) -> Review:
    if (
        type(observed) is not Route
        or type(observed.wires) is not tuple
        or type(observed.vias) is not tuple
    ):
        return Review((Finding("invalid_observed_route_inventory", ()),), ())
    if len(observed.wires) + len(observed.vias) > 1_024:
        return Review((Finding("observation_limit", ()),), ())
    if any(type(wire) is not Wire for wire in observed.wires) or any(
        type(via) is not Via for via in observed.vias
    ):
        return Review((Finding("invalid_observed_route_inventory", ()),), ())
    rules = {layer.name: layer for layer in reg.layers}
    kinds = {net.name: net.kind for net in problem.nets}
    shapes = _ports(problem)
    findings: list[Finding] = []
    intervals: dict[tuple[str, str, str, int], list[tuple[int, int]]] = defaultdict(list)
    for index, wire in enumerate(observed.wires):
        label = (f"wire:{index}",)
        if (
            not _name(wire.layer)
            or not _name(wire.net)
            or wire.layer not in rules
            or wire.net not in kinds
        ):
            findings.append(Finding("unknown_wire_binding", label))
            continue
        if not _whole(wire.width, 2) or wire.width % 2:
            findings.append(Finding("metal_width", label))
            continue
        rule = rules[wire.layer]
        if wire.width != rule.width:
            findings.append(Finding("metal_width", label))
        if not _point(wire.start, 1) or not _point(wire.end, 1):
            findings.append(Finding("wire_coordinates", label))
            continue
        if not _point(wire.start, reg.grid) or not _point(wire.end, reg.grid):
            findings.append(Finding("wire_grid", label))
        x0, y0 = wire.start
        x1, y1 = wire.end
        if (x0 != x1) == (y0 != y1):
            findings.append(Finding("unsupported_wire_geometry", label))
            continue
        direction = "H" if y0 == y1 else "V"
        if direction != rule.direction:
            findings.append(Finding("metal_direction", label))
        interval = (min(x0, x1), max(x0, x1)) if direction == "H" else (min(y0, y1), max(y0, y1))
        intervals[wire.net, wire.layer, direction, y0 if direction == "H" else x0].append(interval)
        shapes.append(_Shape(label[0], wire.net, wire.layer, _wire_box(wire)))

    links: list[tuple[int, int]] = []
    cuts: list[tuple[str, Box]] = []
    incomplete_cuts: list[Box] = []
    via_counts: dict[str, int] = defaultdict(int)
    for index, via in enumerate(observed.vias):
        via_label = f"via:{index}"
        if not _name(via.net) or via.net not in kinds:
            findings.append(Finding("unknown_via_binding", (via_label,)))
        else:
            via_counts[via.net] += 1
        cut_present = type(via.cut) is Box and via.cut.valid()
        cut_valid = (
            cut_present
            and _point(via.at, reg.grid)
            and via.cut == _square(via.at, reg.via.cut_size // 2)
            and problem.outline.contains(via.cut)
        )
        if not cut_valid:
            findings.append(Finding("via_cut", (via_label,)))
        if cut_present:
            cuts.append((via_label, via.cut))
        landing_ids = []
        for layer, landing, enclosure in zip(
            reg.layers,
            (via.lower, via.upper),
            (reg.via.lower_enclosure, reg.via.upper_enclosure),
            strict=True,
        ):
            if (
                type(landing) is not Landing
                or type(landing.box) is not Box
                or not landing.box.valid()
                or not _name(landing.net)
                or landing.net not in kinds
            ):
                findings.append(Finding("via_landing", (via_label, layer.name)))
                continue
            landing_label = f"{via_label}:{layer.name}"
            landing_id = len(shapes)
            shapes.append(_Shape(landing_label, landing.net, layer.name, landing.box))
            if min(landing.box.x1 - landing.box.x0, landing.box.y1 - landing.box.y0) < layer.width:
                findings.append(Finding("metal_width", (landing_label,)))
            if landing.net != via.net:
                findings.append(Finding("via_landing_net", (via_label, layer.name)))
            if not cut_present or not landing.box.contains(via.cut.expand(enclosure)):
                findings.append(Finding("via_enclosure", (via_label, layer.name)))
            else:
                landing_ids.append(landing_id)
        if cut_valid and len(landing_ids) == 2:
            first, second = landing_ids
            if shapes[first].net != shapes[second].net:
                findings.append(Finding("short", (shapes[first].label, shapes[second].label)))
            elif shapes[first].net == via.net:
                links.append((first, second))
        elif cut_present:
            incomplete_cuts.append(via.cut)
    for (cut_label, cut), (other_label, other) in combinations(cuts, 2):
        if _touch_or_too_close(cut, other, reg.via.spacing):
            findings.append(Finding("via_spacing", (cut_label, other_label)))

    # An incomplete via cannot establish a verified path. Its observed cut can
    # still physically bridge different nets even if a landing was missing.
    for cut in incomplete_cuts:
        contacts: dict[tuple[str, str], _Shape] = {}
        for shape in shapes:
            if max(cut.gaps(shape.box)) >= 0:
                continue
            opposite = next(
                (s for s in contacts.values() if s.layer != shape.layer and s.net != shape.net),
                None,
            )
            if opposite is not None:
                findings.append(Finding("short", (opposite.label, shape.label)))
                break
            contacts[shape.layer, shape.net] = shape

    graph: list[set[int]] = [set() for shape in shapes]
    metal_graph: list[set[int]] = [set() for shape in shapes]
    for shape in shapes:
        findings.extend(_location(shape, problem, rules[shape.layer]))
    for first, second in combinations(range(len(shapes)), 2):
        a, b = shapes[first], shapes[second]
        findings.extend(_shape_pair(a, b, rules, kinds, reg.sensitive_clock_spacing))
        if a.net == b.net and a.layer == b.layer and _contacts(a.box.gaps(b.box)):
            graph[first].add(second)
            graph[second].add(first)
            if not a.port and not b.port:
                metal_graph[first].add(second)
                metal_graph[second].add(first)
    for lower, upper in links:
        for pad in (lower, upper):
            if shapes[pad].net in complete and not graph[pad]:
                findings.append(Finding("unconnected_via_landing", (shapes[pad].label,)))
        graph[lower].add(upper)
        graph[upper].add(lower)

    visited: set[int] = set()
    for index, shape in enumerate(shapes):
        if shape.port or shape.net not in complete or index in visited:
            continue
        island = _reachable(metal_graph, index)
        visited.update(island)
        if _area([shapes[member].box for member in island]) < rules[shape.layer].min_area:
            findings.append(Finding("metal_min_area", (shape.label,)))
    for net in problem.nets:
        if net.name not in complete:
            continue
        pins = [index for index, shape in enumerate(shapes) if shape.port and shape.net == net.name]
        reached = _reachable(graph, pins[0])
        missing = tuple(shapes[index].label for index in pins if index not in reached)
        if missing:
            findings.append(Finding("open_net", (net.name, *missing)))
        for index, shape in enumerate(shapes):
            if shape.net != net.name:
                continue
            if shape.port and not any(not shapes[neighbor].port for neighbor in graph[index]):
                if not all(pin in _reachable(graph, index) for pin in pins):
                    findings.append(Finding("pin_unreached", (shape.label,)))
            elif not shape.port and index not in reached:
                findings.append(Finding("disconnected_metal", (shape.label,)))

    totals: dict[tuple[str, str], int] = defaultdict(int)
    for (net_name, layer_name, _direction, _line), pieces in intervals.items():
        totals[net_name, layer_name] += _interval_length(pieces)
    lengths = tuple(
        NetLength(
            net.name,
            tuple((layer.name, totals[net.name, layer.name]) for layer in reg.layers),
            via_counts[net.name],
        )
        for net in problem.nets
    )
    return Review(tuple(findings), lengths)


@dataclass(frozen=True)
class _Step:
    target: Site
    shapes: tuple[_Shape, ...]
    wire: Wire | None = None
    via: Via | None = None


_Entry = tuple[int, int, Site, tuple[_Step, ...], frozenset[Site]]


def _steps(reg: Registration, net: str, site: Site) -> Iterator[_Step]:
    name, at = site
    lower, upper = reg.layers
    current = lower if name == lower.name else upper
    other = upper if current == lower else lower
    for delta in (-reg.grid, reg.grid):
        next_at = (at[0] + delta, at[1]) if current.direction == "H" else (at[0], at[1] + delta)
        wire = Wire(net, name, at, next_at, current.width)
        yield _Step(
            (name, next_at),
            (_Shape("new_wire", net, name, _wire_box(wire)),),
            wire=wire,
        )
    cut = _square(at, reg.via.cut_size // 2)
    pads = []
    for layer, enclosure in zip(
        reg.layers, (reg.via.lower_enclosure, reg.via.upper_enclosure), strict=True
    ):
        area_half = (isqrt(layer.min_area - 1) + 2) // 2
        half = max(layer.width // 2, reg.via.cut_size // 2 + enclosure, area_half)
        pads.append(_square(at, half))
    via = Via(net, at, cut, Landing(net, pads[0]), Landing(net, pads[1]))
    shapes = tuple(
        _Shape("new_landing", net, layer.name, box)
        for layer, box in zip(reg.layers, pads, strict=True)
    )
    yield _Step((other.name, at), shapes, via=via)


def _append(route: Route, steps: tuple[_Step, ...]) -> Route:
    return Route(
        route.wires + tuple(step.wire for step in steps if step.wire is not None),
        route.vias + tuple(step.via for step in steps if step.via is not None),
    )


def _distance(site: Site, goal: Site, grid: int) -> int:
    return sum(abs(left - right) for left, right in zip(site[1], goal[1], strict=True)) // grid + (
        site[0] != goal[0]
    )


def _allowed(
    step: _Step,
    reg: Registration,
    problem: Problem,
    rules: dict[str, Metal],
    kinds: dict[str, str],
    fixed: list[_Shape],
    cuts: tuple[Box, ...],
) -> bool:
    for shape in step.shapes:
        if _location(shape, problem, rules[shape.layer]):
            return False
        if any(
            _shape_pair(shape, other, rules, kinds, reg.sensitive_clock_spacing) for other in fixed
        ):
            return False
    if step.via is None:
        return True
    return not any(_touch_or_too_close(step.via.cut, cut, reg.via.spacing) for cut in cuts)


def _touch_or_too_close(first: Box, second: Box, spacing: int) -> bool:
    clearance = max(first.gaps(second))
    return clearance <= 0 or clearance < spacing


def plan_channels(reg: Registration, problem: Problem) -> Plan:
    """Route in stated net/port order; return no partial geometry on failure."""
    _validate(reg, problem)
    initial = _review(reg, problem, Route(), set())
    if initial.findings:
        return Plan(None, "invalid_fixed_geometry", 0, findings=initial.findings)
    fixed = _ports(problem)
    rules = {layer.name: layer for layer in reg.layers}
    kinds = {net.name: net.kind for net in problem.nets}
    route = Route()
    states = 0
    complete: set[str] = set()
    tie = count()
    for net in problem.nets:
        pins = [port for port in problem.ports if port.net == net.name]
        tree: set[Site] = {(pins[0].layer, pins[0].access)}
        branch_shapes: list[_Shape] = []
        for branch, port in enumerate(pins[1:], start=1):
            goal = (port.layer, port.access)
            check_nets = complete | {net.name} if branch == len(pins) - 1 else complete
            heap: list[_Entry] = []
            if states == problem.max_states:
                return Plan(None, "search_limit", states, net.name)
            exhausted = False
            # A new branch can leave any connected site. In particular, it
            # must not place a second cut to cross a via already in the tree.
            sources = sorted((_distance(site, goal, reg.grid), site) for site in tree)
            for distance, source in sources:
                if states == problem.max_states:
                    exhausted = True
                    break
                heappush(heap, (distance, next(tie), source, (), frozenset()))
                states += 1
                if source == goal:
                    break
            rejected: tuple[Finding, ...] = ()
            fixed_cuts = tuple(via.cut for via in route.vias)
            foreign = [shape for shape in fixed if shape.net != net.name]
            while heap:
                _, _, site, steps, visited = heappop(heap)
                if site == goal:
                    candidate = _append(route, steps)
                    report = _review(reg, problem, candidate, check_nets)
                    if report.ok:
                        route = candidate
                        branch_shapes.extend(shape for step in steps for shape in step.shapes)
                        tree.update(step.target for step in steps)
                        break
                    rejected = report.findings
                    continue
                cuts = fixed_cuts + tuple(step.via.cut for step in steps if step.via is not None)
                for step in _steps(reg, net.name, site):
                    if (
                        step.target in tree
                        or step.target in visited
                        or not _allowed(step, reg, problem, rules, kinds, foreign, cuts)
                    ):
                        continue
                    if states == problem.max_states:
                        exhausted = True
                        continue
                    next_steps = (*steps, step)
                    cost = len(next_steps) + _distance(step.target, goal, reg.grid)
                    heappush(
                        heap,
                        (
                            cost,
                            next(tie),
                            step.target,
                            next_steps,
                            visited | {step.target},
                        ),
                    )
                    states += 1
            else:
                reason = "search_limit" if exhausted else "no_accepted_path_in_fixed_order"
                return Plan(None, reason, states, net.name, rejected)
        complete.add(net.name)
        fixed.extend(branch_shapes)
    return Plan(route, "routed", states)
