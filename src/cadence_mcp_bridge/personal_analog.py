"""Local placement and verification against an explicit synthetic geometry registry."""

from __future__ import annotations

from itertools import combinations
from typing import Annotated, Literal, Self

from pydantic import Field, ValidationError, field_validator, model_validator

from cadence_mcp_bridge.layout_models import DBU, LayoutBBox, LayoutPoint, Orientation, PositiveDBU
from cadence_mcp_bridge.layout_transforms import (
    compose_orientation,
    transform_bbox,
    transform_point,
)
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    LogicalId,
    NumberText,
    VariableModel,
    number_text,
)

Kind = Literal["resistor", "capacitor", "mos", "guard_ring"]
Direction = Literal["east", "north", "west", "south"]
Axis = Literal["x", "y"]
UnsupportedReason = Literal[
    "unregistered_variant",
    "parameters_not_registered",
    "terminal_set_mismatch",
    "unsupported_group",
    "orientation_not_registered",
    "coordinate_out_of_range",
]

_DIRECTIONS: dict[Direction, tuple[int, int]] = {
    "east": (1, 0),
    "north": (0, 1),
    "west": (-1, 0),
    "south": (0, -1),
}
_DIRECTION_BY_VECTOR = {vector: direction for direction, vector in _DIRECTIONS.items()}
_MIRRORS: dict[Axis, Orientation] = {"x": "MY", "y": "MX"}
_TERMINAL_COUNTS: dict[Kind, int] = {"resistor": 2, "capacitor": 2, "mos": 4, "guard_ring": 1}


class UnsupportedLayout(ValueError):
    """A well-formed request exceeds the registered placement support."""

    def __init__(self, reason: UnsupportedReason, subject: str):
        self.reason = reason
        self.subject = subject
        super().__init__(f"{reason} ({subject})")


def _unique(names: list[str], field: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"duplicate {field}")


def _edges(box: LayoutBBox) -> tuple[int, int, int, int]:
    return box.lower_left.x, box.lower_left.y, box.upper_right.x, box.upper_right.y


def _box(left: int, bottom: int, right: int, top: int) -> LayoutBBox:
    return LayoutBBox(
        lower_left=LayoutPoint(x=left, y=bottom), upper_right=LayoutPoint(x=right, y=top)
    )


def _contains(outer: LayoutBBox, inner: LayoutBBox, *, strict: bool = False) -> bool:
    x0, y0, x1, y1 = _edges(outer)
    a0, b0, a1, b1 = _edges(inner)
    if strict:
        return x0 < a0 < a1 < x1 and y0 < b0 < b1 < y1
    return x0 <= a0 <= a1 <= x1 and y0 <= b0 <= b1 <= y1


def _intersection_area(first: LayoutBBox, second: LayoutBBox) -> int:
    x0, y0, x1, y1 = _edges(first)
    a0, b0, a1, b1 = _edges(second)
    return max(0, min(x1, a1) - max(x0, a0)) * max(0, min(y1, b1) - max(y0, b0))


class Parameter(VariableModel):
    name: BindingName
    value: NumberText
    unit: Annotated[str, Field(pattern=r"^(1|[A-Za-z][A-Za-z0-9]{0,15})$", max_length=16)]

    @field_validator("value")
    @classmethod
    def finite_decimal(cls, value: str) -> str:
        number_text(value)
        return value  # Preserve the source spelling, including trailing zeros.


Parameters = Annotated[tuple[Parameter, ...], Field(max_length=16)]


class Terminal(VariableModel):
    name: BindingName
    boundary: LayoutBBox
    pin: LayoutBBox
    direction: Direction

    @model_validator(mode="after")
    def contains_pin(self) -> Self:
        if not _contains(self.boundary, self.pin):
            raise ValueError("terminal pin outside its access boundary")
        return self


class Variant(VariableModel):
    key: LogicalId
    kind: Kind
    parameters: Parameters
    boundary: LayoutBBox
    terminals: Annotated[tuple[Terminal, ...], Field(min_length=1, max_length=4)]
    orientations: Annotated[tuple[Orientation, ...], Field(min_length=1, max_length=8)]
    opening: LayoutBBox | None = None

    @model_validator(mode="after")
    def footprint(self) -> Self:
        _unique([item.name for item in self.parameters], "parameter")
        _unique([item.name for item in self.terminals], "terminal")
        _unique(list(self.orientations), "orientation")
        if len(self.terminals) != _TERMINAL_COUNTS[self.kind]:
            raise ValueError("incorrect registered terminal count")
        if (self.kind == "guard_ring") != (self.opening is not None):
            raise ValueError("opening required only for a guard ring")
        if self.opening is not None and not _contains(self.boundary, self.opening, strict=True):
            raise ValueError("guard opening must be strictly enclosed")
        for terminal in self.terminals:
            if not _contains(self.boundary, terminal.boundary):
                raise ValueError("terminal outside registered boundary")
            if self.opening is not None and _intersection_area(self.opening, terminal.boundary):
                raise ValueError("guard terminal intersects opening")
        for first, second in combinations(self.terminals, 2):
            if _intersection_area(first.pin, second.pin):
                raise ValueError("registered terminal pins overlap")
        return self


def _variant_boxes(variant: Variant) -> tuple[LayoutBBox, ...]:
    body = (variant.boundary,) if variant.opening is None else (variant.boundary, variant.opening)
    return body + tuple(box for pin in variant.terminals for box in (pin.boundary, pin.pin))


class Registry(VariableModel):
    grid_dbu: PositiveDBU
    variants: Annotated[tuple[Variant, ...], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def geometry_on_grid(self) -> Self:
        _unique([variant.key for variant in self.variants], "variant")
        for variant in self.variants:
            for box in _variant_boxes(variant):
                if any(edge % self.grid_dbu for edge in _edges(box)):
                    raise ValueError(f"registered geometry off grid ({variant.key})")
        return self


class Connection(VariableModel):
    terminal: BindingName
    net: BindingName


class Instance(VariableModel):
    name: BindingName
    variant: LogicalId
    parameters: Parameters
    connections: Annotated[tuple[Connection, ...], Field(min_length=1, max_length=4)]

    @model_validator(mode="after")
    def unique_bindings(self) -> Self:
        _unique([item.name for item in self.parameters], "parameter")
        _unique([item.terminal for item in self.connections], "connection terminal")
        return self


class Pose(VariableModel):
    origin: LayoutPoint
    orientation: Orientation


class Anchor(VariableModel):
    instance: BindingName
    pose: Pose


class PairMembers(VariableModel):
    first: BindingName
    second: BindingName


class MirrorPair(VariableModel):
    members: PairMembers
    axis: Axis
    coordinate_dbu: DBU
    dummies: PairMembers | None = None

    def pairs(self) -> tuple[PairMembers, ...]:
        return (self.members,) if self.dummies is None else (self.members, self.dummies)


class PlacementRequest(VariableModel):
    source_revision: LogicalId
    outline: LayoutBBox
    instances: Annotated[tuple[Instance, ...], Field(min_length=1, max_length=128)]
    anchors: Annotated[tuple[Anchor, ...], Field(min_length=1, max_length=128)]
    pairs: Annotated[tuple[MirrorPair, ...], Field(max_length=64)] = ()

    @model_validator(mode="after")
    def exact_membership(self) -> Self:
        names = [item.name for item in self.instances]
        anchors = [item.instance for item in self.anchors]
        pairs = [pair for group in self.pairs for pair in group.pairs()]
        members = [name for pair in pairs for name in (pair.first, pair.second)]
        generated = [pair.second for pair in pairs]
        _unique(names, "source instance")
        _unique(anchors, "anchor")
        _unique(members, "pair member")
        if not set(members) <= set(names) or set(anchors) != set(names) - set(generated):
            raise ValueError("anchors must name exactly the instances without reflected poses")
        return self


class PlacedPin(VariableModel):
    geometry: Terminal
    net: BindingName


class Placement(VariableModel):
    source: Instance
    pose: Pose
    boundary: LayoutBBox
    pins: Annotated[tuple[PlacedPin, ...], Field(max_length=4)]
    opening: LayoutBBox | None = None

    @model_validator(mode="after")
    def unique_pins(self) -> Self:
        _unique([pin.geometry.name for pin in self.pins], "observed pin")
        return self


class Finding(VariableModel):
    code: Literal[
        "missing_placement",
        "extra_placement",
        "source_mismatch",
        "anchor_origin",
        "orientation",
        "body_geometry",
        "missing_pin",
        "extra_pin",
        "pin_geometry",
        "pin_direction",
        "pin_net",
        "off_grid",
        "outside_outline",
        "symmetry",
        "wrong_side",
        "dummy_inside",
        "guard_enclosure",
        "overlap",
        "coordinate_out_of_range",
    ]
    subjects: tuple[str, ...]


class PlacementReport(VariableModel):
    source_revision: LogicalId
    max_symmetry_error_dbu: int
    overlap_area_dbu2: int
    findings: tuple[Finding, ...]

    @property
    def passed(self) -> bool:
        return not self.findings

    @property
    def missing_placements(self) -> int:
        return sum(item.code == "missing_placement" for item in self.findings)

    @property
    def missing_pins(self) -> int:
        return sum(item.code == "missing_pin" for item in self.findings)

    @property
    def orientation_mismatches(self) -> int:
        return sum(item.code in {"orientation", "pin_direction"} for item in self.findings)

    @property
    def overlapping_pairs(self) -> int:
        return sum(item.code == "overlap" for item in self.findings)


class PlacementPlan(VariableModel):
    placements: tuple[Placement, ...]
    report: PlacementReport


def _fields(value: object) -> object:
    # A normal model_dump drops unexpected fields introduced by model_copy.
    # Preserve them, including on nested pins and poses, for strict validation.
    if isinstance(value, VariableModel):
        return {key: _fields(field) for key, field in vars(value).items()}
    if isinstance(value, tuple):
        return tuple(_fields(item) for item in value)
    if isinstance(value, dict):
        return {key: _fields(field) for key, field in value.items()}
    return value


def _validated[T: VariableModel](model: type[T], value: T) -> T:
    if type(value) is not model:
        raise TypeError(f"expected {model.__name__}")
    return model.model_validate(_fields(value))


def _resolve(registry: Registry, request: PlacementRequest) -> dict[str, Variant]:
    variants = {variant.key: variant for variant in registry.variants}
    resolved = {}
    for instance in request.instances:
        name = instance.name
        variant = variants.get(instance.variant)
        if variant is None:
            raise UnsupportedLayout("unregistered_variant", name)
        if {item.name: item for item in instance.parameters} != {
            p.name: p for p in variant.parameters
        }:
            raise UnsupportedLayout("parameters_not_registered", name)
        if {item.terminal for item in instance.connections} != {p.name for p in variant.terminals}:
            raise UnsupportedLayout("terminal_set_mismatch", name)
        resolved[name] = variant

    paired: set[str] = set()
    for group in request.pairs:
        for pair in group.pairs():
            first = resolved[pair.first]
            if first.kind != "mos" or first.key != resolved[pair.second].key:
                raise UnsupportedLayout("unsupported_group", pair.first)
            paired.update((pair.first, pair.second))
    if paired != {name for name, variant in resolved.items() if variant.kind == "mos"}:
        raise UnsupportedLayout("unsupported_group", "unpaired_mos")
    guards = [name for name, variant in resolved.items() if variant.kind == "guard_ring"]
    if len(guards) > 1 or len(guards) == len(resolved):
        raise UnsupportedLayout("unsupported_group", "guard_ring")
    return resolved


def _reflect_xy(x: int, y: int, group: MirrorPair) -> tuple[int, int]:
    if group.axis == "x":
        return 2 * group.coordinate_dbu - x, y
    return x, 2 * group.coordinate_dbu - y


def _reflect_box(box: LayoutBBox, group: MirrorPair) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = _edges(box)
    a, b = _reflect_xy(x0, y0, group)
    c, d = _reflect_xy(x1, y1, group)
    return min(a, c), min(b, d), max(a, c), max(b, d)


def _direction(direction: Direction, orientation: Orientation) -> Direction:
    x, y = _DIRECTIONS[direction]
    vector = transform_point(LayoutPoint(x=x, y=y), orientation)
    return _DIRECTION_BY_VECTOR[vector.x, vector.y]


def _project(instance: Instance, variant: Variant, pose: Pose) -> Placement:
    def transform(box: LayoutBBox) -> LayoutBBox:
        return transform_bbox(box, pose.orientation, translation=pose.origin)

    nets = {item.terminal: item.net for item in instance.connections}
    pins = tuple(
        PlacedPin(
            geometry=Terminal(
                name=pin.name,
                boundary=transform(pin.boundary),
                pin=transform(pin.pin),
                direction=_direction(pin.direction, pose.orientation),
            ),
            net=nets[pin.name],
        )
        for pin in variant.terminals
    )
    return Placement(
        source=instance,
        pose=pose,
        boundary=transform(variant.boundary),
        pins=pins,
        opening=transform(variant.opening) if variant.opening is not None else None,
    )


def _grid_values(row: Placement) -> tuple[int, ...]:
    boxes = [row.boundary]
    if row.opening is not None:
        boxes.append(row.opening)
    boxes.extend(box for pin in row.pins for box in (pin.geometry.boundary, pin.geometry.pin))
    return (row.pose.origin.x, row.pose.origin.y, *(edge for box in boxes for edge in _edges(box)))


def _material(row: Placement, registered: dict[str, Variant]) -> tuple[LayoutBBox, ...]:
    variant = registered.get(row.source.name)
    if variant is None or variant.kind != "guard_ring" or row.opening is None:
        return (row.boundary,)
    if not _contains(row.boundary, row.opening, strict=True):
        return (row.boundary,)
    x0, y0, x1, y1 = _edges(row.boundary)
    a0, b0, a1, b1 = _edges(row.opening)
    return (_box(x0, y0, a0, y1), _box(a1, y0, x1, y1), _box(a0, y0, a1, b0), _box(a0, b1, a1, y1))


def _pin_findings(row: Placement, expected: Placement) -> list[Finding]:
    name = row.source.name
    found = {pin.geometry.name: pin for pin in row.pins}
    wanted = {pin.geometry.name: pin for pin in expected.pins}
    findings = [
        Finding(code="missing_pin", subjects=(name, pin))
        for pin in sorted(wanted.keys() - found.keys())
    ]
    findings.extend(
        Finding(code="extra_pin", subjects=(name, pin))
        for pin in sorted(found.keys() - wanted.keys())
    )
    for pin in sorted(wanted.keys() & found.keys()):
        a, b = found[pin], wanted[pin]
        if (a.geometry.pin, a.geometry.boundary) != (b.geometry.pin, b.geometry.boundary):
            findings.append(Finding(code="pin_geometry", subjects=(name, pin)))
        if a.geometry.direction != b.geometry.direction:
            findings.append(Finding(code="pin_direction", subjects=(name, pin)))
        if a.net != b.net:
            findings.append(Finding(code="pin_net", subjects=(name, pin)))
    return findings


def _row_findings(
    row: Placement,
    source: Instance,
    variant: Variant,
    request: PlacementRequest,
    grid: int,
    anchor: Pose | None,
) -> list[Finding]:
    name = (source.name,)
    findings = []
    if row.source != source:
        findings.append(Finding(code="source_mismatch", subjects=name))
    if anchor is not None and row.pose.origin != anchor.origin:
        findings.append(Finding(code="anchor_origin", subjects=name))
    if row.pose.orientation not in variant.orientations or (
        anchor is not None and row.pose.orientation != anchor.orientation
    ):
        findings.append(Finding(code="orientation", subjects=name))
    if any(value % grid for value in _grid_values(row)):
        findings.append(Finding(code="off_grid", subjects=name))
    if not _contains(request.outline, row.boundary):
        findings.append(Finding(code="outside_outline", subjects=name))
    try:
        expected = _project(source, variant, row.pose)
    except ValidationError:
        return [*findings, Finding(code="coordinate_out_of_range", subjects=name)]
    if (row.boundary, row.opening) != (expected.boundary, expected.opening):
        findings.append(Finding(code="body_geometry", subjects=name))
    return [*findings, *_pin_findings(row, expected)]


def _symmetry_error(first: Placement, second: Placement, group: MirrorPair) -> int:
    a, b = first.pose.origin, second.pose.origin
    distances = [abs(x - y) for x, y in zip(_reflect_xy(a.x, a.y, group), (b.x, b.y), strict=True)]
    boxes = [(first.boundary, second.boundary)]
    second_pins = {pin.geometry.name: pin.geometry for pin in second.pins}
    for pin in first.pins:
        peer = second_pins.get(pin.geometry.name)
        if peer is not None:
            boxes.extend(((pin.geometry.boundary, peer.boundary), (pin.geometry.pin, peer.pin)))
    for left, right in boxes:
        distances.extend(
            abs(x - y) for x, y in zip(_reflect_box(left, group), _edges(right), strict=True)
        )
    return max(distances)


def _dummy_error(
    active: Placement, dummy: Placement, axis: int, first: bool, findings: list[Finding]
) -> int:
    """Each dummy must be a translation of the adjacent active geometry.

    Compare physical shapes and access directions after placement. The dummy's
    own registered source determines its parameters and electrical connections.
    """
    body, outer = _edges(active.boundary), _edges(dummy.boundary)
    if (first and outer[axis + 2] > body[axis]) or (not first and outer[axis] < body[axis + 2]):
        findings.append(Finding(code="dummy_inside", subjects=(dummy.source.name,)))
        return 0

    names = (active.source.name, dummy.source.name)
    left = {pin.geometry.name: pin.geometry for pin in active.pins}
    right = {pin.geometry.name: pin.geometry for pin in dummy.pins}
    if left.keys() != right.keys():
        findings.append(Finding(code="pin_geometry", subjects=names))
    shapes = [(active.boundary, dummy.boundary)]
    for key in sorted(left.keys() & right.keys()):
        a, b = left[key], right[key]
        if a.direction != b.direction:
            findings.append(Finding(code="pin_direction", subjects=(*names, key)))
        shapes.extend(((a.boundary, b.boundary), (a.pin, b.pin)))

    shift = outer[axis] - body[axis]
    error = max(
        abs(y - x - (shift if i % 2 == axis else 0))
        for source, target in shapes
        for i, (x, y) in enumerate(zip(_edges(source), _edges(target), strict=True))
    )
    if error:
        findings.append(Finding(code="symmetry", subjects=names))
    return error


def _pair_findings(
    group: MirrorPair,
    observed: dict[str, Placement],
    findings: list[Finding],
) -> int:
    error = 0
    axis = 0 if group.axis == "x" else 1
    for pair in group.pairs():
        first, second = observed.get(pair.first), observed.get(pair.second)
        if first is None or second is None:
            continue
        names = (pair.first, pair.second)
        distance = _symmetry_error(first, second, group)
        error = max(error, distance)
        if distance:
            findings.append(Finding(code="symmetry", subjects=names))
        if second.pose.orientation != compose_orientation(
            first.pose.orientation, _MIRRORS[group.axis]
        ):
            findings.append(Finding(code="orientation", subjects=names))
        if (
            not _edges(first.boundary)[axis + 2]
            <= group.coordinate_dbu
            <= _edges(second.boundary)[axis]
        ):
            findings.append(Finding(code="wrong_side", subjects=names))

    if group.dummies is not None:
        for member, neighbor, leading in (
            (group.members.first, group.dummies.first, True),
            (group.members.second, group.dummies.second, False),
        ):
            active, dummy = observed.get(member), observed.get(neighbor)
            if active is not None and dummy is not None:
                error = max(error, _dummy_error(active, dummy, axis, leading, findings))
    return error


def _guard_opening(variant: Variant, pose: Pose) -> LayoutBBox | None:
    if variant.opening is None:
        return None
    try:
        return transform_bbox(variant.opening, pose.orientation, translation=pose.origin)
    except ValidationError:
        return None


def _check(
    grid: int,
    request: PlacementRequest,
    registered: dict[str, Variant],
    placements: tuple[Placement, ...],
) -> PlacementReport:
    _unique([row.source.name for row in placements], "observed placement")
    observed = {row.source.name: row for row in placements}
    source = {item.name: item for item in request.instances}
    anchors = {anchor.instance: anchor.pose for anchor in request.anchors}
    findings = [
        Finding(code="missing_placement", subjects=(key,))
        for key in sorted(source.keys() - observed.keys())
    ]
    findings.extend(
        Finding(code="extra_placement", subjects=(key,))
        for key in sorted(observed.keys() - source.keys())
    )
    if any(edge % grid for edge in _edges(request.outline)):
        findings.append(Finding(code="off_grid", subjects=("outline",)))
    for group in request.pairs:
        # A half-grid mirror line is legal when it maps grid points to grid points.
        if 2 * group.coordinate_dbu % grid:
            findings.append(
                Finding(code="off_grid", subjects=(group.members.first, group.members.second))
            )
    for name in sorted(source.keys() & observed.keys()):
        findings.extend(
            _row_findings(
                observed[name], source[name], registered[name], request, grid, anchors.get(name)
            )
        )
    symmetry = max(
        (_pair_findings(group, observed, findings) for group in request.pairs), default=0
    )

    materials = {row.source.name: _material(row, registered) for row in placements}
    openings = {
        name: _guard_opening(variant, anchors[name])
        for name, variant in registered.items()
        if variant.kind == "guard_ring"
    }
    area = 0
    for first, second in combinations(placements, 2):
        names = (first.source.name, second.source.name)
        overlap = sum(
            _intersection_area(a, b) for a in materials[names[0]] for b in materials[names[1]]
        )
        if overlap:
            area += overlap
            findings.append(Finding(code="overlap", subjects=names))
        for ring, enclosed in ((first, second), (second, first)):
            if ring.source.name not in openings:
                continue
            # An enlarged readback opening cannot excuse intrusion into the
            # registered ring. Overlap area above still uses observed material.
            windows = (openings[ring.source.name], ring.opening)
            shapes = (enclosed.boundary, *(pin.geometry.boundary for pin in enclosed.pins))
            if any(
                window is None or not _contains(window, shape)
                for window in windows
                for shape in shapes
            ):
                findings.append(
                    Finding(
                        code="guard_enclosure", subjects=(ring.source.name, enclosed.source.name)
                    )
                )

    return PlacementReport(
        source_revision=request.source_revision,
        max_symmetry_error_dbu=symmetry,
        overlap_area_dbu2=area,
        findings=tuple(findings),
    )


def plan_analog(registry: Registry, request: PlacementRequest) -> PlacementPlan:
    """Place anchored instances and derive mirrored poses; check the resulting geometry."""
    registry, request = _validated(Registry, registry), _validated(PlacementRequest, request)
    registered = _resolve(registry, request)
    poses = {anchor.instance: anchor.pose for anchor in request.anchors}
    for group in request.pairs:
        for pair in group.pairs():
            first = poses[pair.first]
            x, y = _reflect_xy(first.origin.x, first.origin.y, group)
            try:
                poses[pair.second] = Pose(
                    origin=LayoutPoint(x=x, y=y),
                    orientation=compose_orientation(first.orientation, _MIRRORS[group.axis]),
                )
            except ValidationError:
                raise UnsupportedLayout("coordinate_out_of_range", pair.second) from None

    placements = []
    for instance in request.instances:
        name = instance.name
        pose, variant = poses[name], registered[name]
        if pose.orientation not in variant.orientations:
            raise UnsupportedLayout("orientation_not_registered", name)
        try:
            placements.append(_project(instance, variant, pose))
        except ValidationError:
            raise UnsupportedLayout("coordinate_out_of_range", name) from None
    rows = tuple(placements)
    return PlacementPlan(
        placements=rows, report=_check(registry.grid_dbu, request, registered, rows)
    )


def check_analog(
    registry: Registry,
    request: PlacementRequest,
    placements: tuple[Placement, ...],
) -> PlacementReport:
    """Check caller-observed geometry against the immutable source and declared registry."""
    registry, request = _validated(Registry, registry), _validated(PlacementRequest, request)
    if type(placements) is not tuple or len(placements) > 128:
        raise ValueError("placements must be a bounded tuple")
    rows = tuple(_validated(Placement, row) for row in placements)
    return _check(registry.grid_dbu, request, _resolve(registry, request), rows)
