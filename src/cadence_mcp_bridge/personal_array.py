"""Offline common-centroid layout for a registered two-terminal unit capacitor.

Coordinates use the signed DBU range of layout_models. Effective centers use
twice that range for exact half steps. Positive unit values fit 63 bits.
Centroid weights and intermediate sums retain full integer precision.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations

Point = tuple[int, int]
Nets = tuple[str, str]
MAX_SITES = 256
SIDES = frozenset(("west", "east", "south", "north"))
_MAX_DBU = (1 << 31) - 1
_MAX_VALUE = (1 << 63) - 1


class UnsupportedArray(ValueError):
    """A scheme cannot be represented by this array implementation."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _positive_integer(value: object) -> bool:
    return type(value) is int and 0 < value <= _MAX_DBU


def _nonnegative_integer(value: object) -> bool:
    return type(value) is int and 0 <= value <= _MAX_DBU


def _valid_value(value: object) -> bool:
    return type(value) is int and 0 < value <= _MAX_VALUE


def _point(value: object, *, doubled: bool = False) -> bool:
    limit = 2 * _MAX_DBU if doubled else _MAX_DBU
    return (
        type(value) is tuple
        and len(value) == 2
        and all(type(c) is int and -limit <= c <= limit for c in value)
    )


def _name(value: object) -> bool:
    return type(value) is str and bool(value) and value.isprintable() and value.strip() == value


def _nets(value: object) -> bool:
    return type(value) is tuple and len(value) == 2 and all(map(_name, value))


@dataclass(frozen=True)
class Box:
    left: int
    bottom: int
    right: int
    top: int

    def __post_init__(self) -> None:
        if any(type(coordinate) is not int for coordinate in self.edges):
            raise ValueError("box edges must be integers")
        if any(not -_MAX_DBU <= coordinate <= _MAX_DBU for coordinate in self.edges):
            raise ValueError("box edges must be in the DBU range")
        if self.left >= self.right or self.bottom >= self.top:
            raise ValueError("box must have positive area")

    @property
    def edges(self) -> tuple[int, int, int, int]:
        return self.left, self.bottom, self.right, self.top

    def contains(self, other: Box) -> bool:
        return (
            self.left <= other.left < other.right <= self.right
            and self.bottom <= other.bottom < other.top <= self.top
        )


@dataclass(frozen=True)
class Access:
    name: str
    side: str
    point: Point


@dataclass(frozen=True)
class Registration:
    variant: str
    grid: int
    width: int
    height: int
    gap_x: int
    gap_y: int
    unit_value: int
    value_unit: str
    terminals: tuple[Access, ...]
    orientation: str
    effective_center2: Point
    max_centroid_delta: int


@dataclass(frozen=True)
class Group:
    name: str
    count: int
    nets: Nets


@dataclass(frozen=True)
class ArrayRequest:
    rows: int
    columns: int
    origin: Point
    outline: Box
    groups: tuple[Group, ...]
    dummy_nets: Nets


@dataclass(frozen=True)
class Terminal:
    name: str
    side: str
    point: Point
    net: str


@dataclass(frozen=True)
class Unit:
    """A planned or independently observed unit in array coordinates."""

    name: str
    group: str | None
    variant: str
    box: Box
    orientation: str
    unit_value: int
    value_unit: str
    effective_center2: Point
    terminals: tuple[Terminal, ...]


@dataclass(frozen=True)
class Finding:
    code: str
    subject: str


@dataclass(frozen=True)
class Review:
    """Count observed records. Omit incomplete groups from centroid measurements."""

    findings: tuple[Finding, ...]
    group_counts: tuple[tuple[str, int], ...]
    centroids: tuple[tuple[str, Fraction, Fraction], ...]
    max_centroid_difference: Fraction | None

    @property
    def passed(self) -> bool:
        return not self.findings


def _validate_registration(reg: Registration) -> None:
    if type(reg) is not Registration or type(reg.terminals) is not tuple:
        raise ValueError("invalid registration")
    if reg.orientation != "R0":
        raise UnsupportedArray("orientation_not_supported")
    if len(reg.terminals) != 2:
        raise UnsupportedArray("two_distinct_terminals_required")
    if any(type(t) is not Access or not _name(t.name) for t in reg.terminals):
        raise ValueError("invalid terminal access")
    if reg.terminals[0].name == reg.terminals[1].name:
        raise UnsupportedArray("two_distinct_terminals_required")
    if (
        not all(map(_positive_integer, (reg.grid, reg.width, reg.height)))
        or not _valid_value(reg.unit_value)
        or not all(map(_nonnegative_integer, (reg.gap_x, reg.gap_y, reg.max_centroid_delta)))
        or not _name(reg.variant)
        or not _name(reg.value_unit)
    ):
        raise ValueError("invalid registered geometry, unit value, or tolerance")
    if any(value % reg.grid for value in (reg.width, reg.height, reg.gap_x, reg.gap_y)):
        raise ValueError("registered dimensions and gaps must be grid aligned")
    if not _point(reg.effective_center2, doubled=True):
        raise ValueError("effective_center2 must contain two integers")
    center_x, center_y = reg.effective_center2
    if not (0 <= center_x <= 2 * reg.width and 0 <= center_y <= 2 * reg.height):
        raise ValueError("registered effective center is outside the unit")

    points = set()
    for terminal in reg.terminals:
        if not _name(terminal.side) or not _point(terminal.point):
            raise ValueError("invalid terminal name or point")
        x, y = terminal.point
        on_side = {
            "west": x == 0 and 0 <= y <= reg.height,
            "east": x == reg.width and 0 <= y <= reg.height,
            "south": y == 0 and 0 <= x <= reg.width,
            "north": y == reg.height and 0 <= x <= reg.width,
        }
        if terminal.side not in SIDES or not on_side[terminal.side] or x % reg.grid or y % reg.grid:
            raise ValueError("terminal access must be on the registered grid and side")
        points.add(terminal.point)
    if len(points) != 2:
        raise ValueError("the two terminal access points must be distinct")


def _validate_request(reg: Registration, request: ArrayRequest) -> None:
    if (
        type(request) is not ArrayRequest
        or type(request.outline) is not Box
        or type(request.groups) is not tuple
    ):
        raise ValueError("invalid array request")
    if not all(map(_positive_integer, (request.rows, request.columns))):
        raise ValueError("rows and columns must be positive integers")
    if (request.rows + 2) * (request.columns + 2) > MAX_SITES:
        raise UnsupportedArray("site_limit_exceeded")
    if not _point(request.origin) or any(
        coordinate % reg.grid for coordinate in (*request.origin, *request.outline.edges)
    ):
        raise ValueError("array origin and outline must be grid aligned")
    if not _nets(request.dummy_nets):
        raise ValueError("both dummy terminal nets must be explicit")
    if len(request.groups) < 2:
        raise UnsupportedArray("at_least_two_groups_required")
    if len(request.groups) > request.rows * request.columns:
        raise UnsupportedArray("active_sites_must_be_filled")
    if any(
        type(group) is not Group or not _name(group.name) or not _positive_integer(group.count)
        for group in request.groups
    ):
        raise ValueError("invalid group name or unit count")
    if len({group.name for group in request.groups}) != len(request.groups):
        raise ValueError("duplicate group name")
    if any(not _nets(group.nets) or group.nets[0] == group.nets[1] for group in request.groups):
        raise ValueError("active unit terminal nets must be explicit and distinct")
    if sum(group.count for group in request.groups) != request.rows * request.columns:
        raise UnsupportedArray("active_sites_must_be_filled")
    if sum(group.count % 2 for group in request.groups) > 1:
        raise UnsupportedArray("multiple_odd_groups_need_another_scheme")


def _groups_by_site(request: ArrayRequest) -> dict[Point, Group]:
    rows, cols = request.rows, request.columns
    locations: dict[Point, Group] = {}
    remaining = {group: group.count // 2 for group in request.groups}
    for row in range(1, rows + 1):
        for col in range(1, cols + 1):
            here = row, col
            opposite = rows + 1 - row, cols + 1 - col
            if here == opposite:
                locations[here] = next(group for group in request.groups if group.count % 2)
            elif here < opposite:
                # Prefer whichever group still needs the largest share of its pairs.
                group = max(remaining, key=lambda item: Fraction(remaining[item], item.count))
                remaining[group] -= 1
                locations[here] = locations[opposite] = group
    return locations


def plan_array(reg: Registration, request: ArrayRequest) -> tuple[Unit, ...]:
    """Place a full dummy border and same-group pairs about the array center."""
    _validate_registration(reg)
    _validate_request(reg, request)
    pitch_x, pitch_y = reg.width + reg.gap_x, reg.height + reg.gap_y
    x0, y0 = request.origin
    right = x0 + (request.columns + 1) * pitch_x + reg.width
    top = y0 + (request.rows + 1) * pitch_y + reg.height
    if not (
        request.outline.left <= x0 < right <= request.outline.right
        and request.outline.bottom <= y0 < top <= request.outline.top
    ):
        raise UnsupportedArray("array_does_not_fit_outline")

    groups = _groups_by_site(request)
    units = []
    for row in range(request.rows + 2):
        for col in range(request.columns + 2):
            group = groups.get((row, col))
            nets = request.dummy_nets if group is None else group.nets
            x, y = x0 + col * pitch_x, y0 + row * pitch_y
            center_x, center_y = reg.effective_center2
            terminals = tuple(
                Terminal(pin.name, pin.side, (x + pin.point[0], y + pin.point[1]), net)
                for pin, net in zip(reg.terminals, nets, strict=True)
            )
            units.append(
                Unit(
                    name=f"r{row}c{col}",
                    group=None if group is None else group.name,
                    variant=reg.variant,
                    box=Box(x, y, x + reg.width, y + reg.height),
                    orientation=reg.orientation,
                    unit_value=reg.unit_value,
                    value_unit=reg.value_unit,
                    effective_center2=(2 * x + center_x, 2 * y + center_y),
                    terminals=terminals,
                )
            )
    result = tuple(units)
    if any(_access_conflicts(result)):
        raise UnsupportedArray("conflicting_terminal_access")
    return result


def _access_conflicts(units: tuple[Unit, ...]) -> Iterator[Finding]:
    """Adjacent units may share a boundary point only on the same net."""
    occupied: dict[Point, str] = {}
    for unit in units:
        for pin in unit.terminals:
            if not _point(pin.point) or not _name(pin.net):
                continue
            if occupied.setdefault(pin.point, pin.net) != pin.net:
                yield Finding("terminal_net_conflict", f"{unit.name}/{pin.name}")


def _inside_unit(unit: Unit) -> bool:
    if not _point(unit.effective_center2, doubled=True):
        return False
    x, y = unit.effective_center2
    return (
        2 * unit.box.left <= x <= 2 * unit.box.right
        and 2 * unit.box.bottom <= y <= 2 * unit.box.top
    )


def _terminal_map(unit: Unit) -> dict[str, Terminal]:
    return {terminal.name: terminal for terminal in unit.terminals}


def _unit_findings(target: Unit, actual: Unit) -> Iterator[Finding]:
    if actual.group != target.group:
        code = "dummy_border_mismatch" if None in (actual.group, target.group) else "group_mismatch"
        yield Finding(code, actual.name)
    if actual.variant != target.variant:
        yield Finding("variant_mismatch", actual.name)
    if actual.orientation != target.orientation:
        yield Finding("orientation_mismatch", actual.name)
    if not _valid_value(actual.unit_value) or (
        actual.unit_value,
        actual.value_unit,
    ) != (target.unit_value, target.value_unit):
        yield Finding("unit_value_mismatch", actual.name)
    if actual.box != target.box:
        yield Finding("placement_mismatch", actual.name)
    if not _inside_unit(actual) or actual.effective_center2 != target.effective_center2:
        yield Finding("effective_center_mismatch", actual.name)

    expected, observed = _terminal_map(target), _terminal_map(actual)
    if len(actual.terminals) != 2 or set(observed) != set(expected):
        yield Finding("terminal_set_mismatch", actual.name)
    for name in sorted(expected.keys() & observed.keys()):
        terminal, planned = observed[name], expected[name]
        subject = f"{actual.name}/{name}"
        if terminal.side != planned.side:
            yield Finding("terminal_direction_mismatch", subject)
        if not _point(terminal.point) or terminal.point != planned.point:
            yield Finding("terminal_position_mismatch", subject)
        if terminal.net != planned.net:
            yield Finding("terminal_net_mismatch", subject)


def _centroids(
    reg: Registration, expected: dict[str, Unit], units: tuple[Unit, ...]
) -> dict[str, tuple[Fraction, Fraction]]:
    # A partial sum can hide a missing opposite pair or a corrupt unit value.
    # Preserve valid measured deviations, but never impute a missing observation.
    names = Counter(unit.name for unit in units)
    intended = Counter(unit.group for unit in expected.values())
    groups: dict[str, list[Unit]] = defaultdict(list)
    for unit in units:
        if unit.group is not None:
            groups[unit.group].append(unit)
    centroids = {}
    for name, members in groups.items():
        if len(members) != intended[name] or any(
            names[u.name] != 1
            or u.name not in expected
            or expected[u.name].group != name
            or not _valid_value(u.unit_value)
            or u.value_unit != reg.value_unit
            or not _inside_unit(u)
            for u in members
        ):
            continue
        weight = 2 * sum(unit.unit_value for unit in members)
        centroids[name] = (
            Fraction(
                sum(unit.unit_value * unit.effective_center2[0] for unit in members),
                weight,
            ),
            Fraction(
                sum(unit.unit_value * unit.effective_center2[1] for unit in members),
                weight,
            ),
        )
    return centroids


def check_reopened(
    reg: Registration, request: ArrayRequest, observations: tuple[Unit, ...]
) -> Review:
    """Compare independently acquired units with the declared request."""
    if type(observations) is not tuple:
        raise ValueError("observations must be a tuple of units")
    if len(observations) > MAX_SITES:
        raise UnsupportedArray("observation_limit_exceeded")
    expected = {unit.name: unit for unit in plan_array(reg, request)}
    findings = []
    seen: set[str] = set()
    for unit in observations:
        if (
            type(unit) is not Unit
            or not _name(unit.name)
            or (unit.group is not None and not _name(unit.group))
            or type(unit.box) is not Box
            or type(unit.terminals) is not tuple
            or len(unit.terminals) > MAX_SITES
            or any(type(t) is not Terminal or not _name(t.name) for t in unit.terminals)
        ):
            raise ValueError("invalid observed unit or terminals")
        if unit.name in seen:
            findings.append(Finding("duplicate_unit", unit.name))
        seen.add(unit.name)
    for name in sorted(expected.keys() - seen):
        code = "missing_dummy" if expected[name].group is None else "missing_unit"
        findings.append(Finding(code, name))
    for name in sorted(seen - expected.keys()):
        findings.append(Finding("unexpected_unit", name))

    units = tuple(sorted(observations, key=lambda u: u.name))
    for unit in units:
        if any(edge % reg.grid for edge in unit.box.edges):
            findings.append(Finding("off_grid", unit.name))
        if not request.outline.contains(unit.box):
            findings.append(Finding("outside_outline", unit.name))
        if unit.name in expected:
            findings.extend(_unit_findings(expected[unit.name], unit))
    findings.extend(_access_conflicts(units))
    for first, second in combinations(units, 2):
        a, b = first.box, second.box
        gap_x = max(a.left - b.right, b.left - a.right)
        gap_y = max(a.bottom - b.top, b.bottom - a.top)
        if gap_x < reg.gap_x and gap_y < reg.gap_y:
            code = "overlap" if gap_x < 0 and gap_y < 0 else "spacing"
            findings.append(Finding(code, f"{first.name}/{second.name}"))

    counts = Counter(unit.group for unit in units if unit.group is not None)
    names = tuple(group.name for group in request.groups)
    for group in request.groups:
        if counts[group.name] != group.count:
            findings.append(Finding("group_count_mismatch", group.name))
    for name in sorted(counts.keys() - set(names)):
        findings.append(Finding("unexpected_group", name))
    centers = _centroids(reg, expected, units)
    deltas = []
    for left, right in combinations(names, 2):
        if left not in centers or right not in centers:
            findings.append(Finding("centroid_unavailable", f"{left}/{right}"))
            continue
        delta = max(abs(a - b) for a, b in zip(centers[left], centers[right], strict=True))
        deltas.append(delta)
        if delta > reg.max_centroid_delta:
            findings.append(Finding("centroid_mismatch", f"{left}/{right}"))
    maximum = max(deltas) if len(deltas) == len(names) * (len(names) - 1) // 2 else None
    return Review(
        tuple(findings),
        tuple((name, counts[name]) for name in names),
        tuple((name, *centers[name]) for name in names if name in centers),
        maximum,
    )
