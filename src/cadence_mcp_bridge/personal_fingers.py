"""Check an explicitly registered synthetic MOS finger and multiplier footprint."""

from __future__ import annotations

from bisect import bisect_left
from fractions import Fraction
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, ValidationError, field_validator, model_validator

from cadence_mcp_bridge.layout_models import (
    ZERO_DIGEST,
    LayoutBBox,
    Orientation,
    PositiveDBU,
)
from cadence_mcp_bridge.layout_transforms import (
    compose_orientation,
    transform_bbox,
    transform_point,
)
from cadence_mcp_bridge.personal_analog import (
    Connection,
    Instance,
    Parameters,
    PlacedPin,
    Pose,
    Terminal,
    _contains,
    _direction,
    _edges,
    _validated,
)
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    NumberText,
    VariableModel,
    canonical_digest,
    number_text,
)

MAX_MULTIPLIER = 16
MAX_FINGERS = 32
MAX_UNITS = 128
MAX_ACCESSES = 32
Multiplier = Annotated[int, Field(ge=1, le=MAX_MULTIPLIER)]
FingerCount = Annotated[int, Field(ge=1, le=MAX_FINGERS)]
ParallelCount = Annotated[int, Field(ge=1, le=MAX_UNITS)]
Connections = Annotated[tuple[Connection, ...], Field(max_length=4)]
LengthUnit = Literal["nm", "um", "m"]

_DIGEST = TypeAdapter(Digest)
_NANOMETRES = {"nm": 1, "um": 1_000, "m": 1_000_000_000}


class FingersRejected(ValueError):
    """Well-formed input cannot be admitted under the exact registration or evidence pin."""

    def __init__(self, reason: str, subject: str):
        self.reason = reason
        self.subject = subject
        super().__init__(f"{reason} ({subject})")


def _unique[K](keys: list[K], label: str) -> None:
    if len(keys) != len(set(keys)):
        raise ValueError(f"duplicate {label}")


def _translate(box: LayoutBBox, pose: Pose) -> LayoutBBox:
    return transform_bbox(box, pose.orientation, translation=pose.origin)


def _terminal_at(terminal: Terminal, pose: Pose) -> Terminal:
    return Terminal(
        name=terminal.name,
        boundary=_translate(terminal.boundary, pose),
        pin=_translate(terminal.pin, pose),
        direction=_direction(terminal.direction, pose.orientation),
    )


def _distinct_pins(sites: dict[str, Terminal]) -> None:
    """Shared sites have already been folded by ID in the device frame.

    Sweep actual pin boxes, allowing adjacent edges and overlapping access
    boundaries. Every distinct ID must describe a physically distinct pin.
    """
    events: list[tuple[int, bool, tuple[int, int]]] = []
    for terminal in sites.values():
        left, bottom, right, top = _edges(terminal.pin)
        events.extend(((left, True, (bottom, top)), (right, False, (bottom, top))))
    active: list[tuple[int, int]] = []
    for _, enter, interval in sorted(events):
        index = bisect_left(active, interval)
        if not enter:
            active.pop(index)
            continue
        if (index and active[index - 1][1] > interval[0]) or (
            index < len(active) and active[index][0] < interval[1]
        ):
            raise ValueError("distinct registered access pins overlap")
        active.insert(index, interval)


class Length(VariableModel):
    value: NumberText
    unit: LengthUnit

    @field_validator("value")
    @classmethod
    def positive(cls, value: str) -> str:
        number_text(value)
        if Fraction(value) <= 0:
            raise ValueError("length must be positive")
        return value

    def nanometres(self) -> Fraction:
        """Convert only for exact arithmetic; preserve the enrolled value and unit."""
        return Fraction(self.value) * _NANOMETRES[self.unit]


class MosValues(VariableModel):
    finger_width: Length
    length: Length
    total_width: Length
    total_width_basis: Literal["per_copy", "overall"]
    m: Multiplier
    fingers: FingerCount
    effective_parallel: ParallelCount

    def arithmetic_valid(self) -> bool:
        copies = self.m if self.total_width_basis == "overall" else 1
        return (
            self.m * self.fingers == self.effective_parallel
            and self.total_width.nanometres()
            == self.finger_width.nanometres() * self.fingers * copies
        )


class SizingBindings(VariableModel):
    """Exact parameter names for joining typed values to the analog source instance."""

    finger_width: BindingName
    length: BindingName
    total_width: BindingName
    m: BindingName
    fingers: BindingName
    effective_parallel: BindingName | None = None

    @model_validator(mode="after")
    def distinct(self) -> Self:
        _unique(list(self.model_dump(exclude_none=True).values()), "sizing parameter binding")
        return self


class MosTerminals(VariableModel):
    drain: BindingName
    gate: BindingName
    source: BindingName
    bulk: BindingName

    @model_validator(mode="after")
    def distinct(self) -> Self:
        _unique(list(self.model_dump().values()), "terminal role")
        return self


class UnitKey(VariableModel):
    copy_index: Multiplier
    finger_index: FingerCount

    @property
    def identity(self) -> tuple[int, int]:
        return self.copy_index, self.finger_index


def _unit_keys(values: MosValues) -> set[tuple[int, int]]:
    return {
        (copy, finger) for copy in range(1, values.m + 1) for finger in range(1, values.fingers + 1)
    }


class Access(VariableModel):
    access_id: LogicalId
    geometry: Terminal


class PlacedAccess(Access):
    net: BindingName


class UnitGeometry(VariableModel):
    key: UnitKey
    pose: Pose
    width: Length
    length: Length
    boundary: LayoutBBox


class RegisteredUnit(UnitGeometry):
    """Pose is device-local; the boundary and access boxes are unit-local."""

    accesses: Annotated[tuple[Access, ...], Field(min_length=1, max_length=MAX_ACCESSES)]

    @model_validator(mode="after")
    def registered_accesses(self) -> Self:
        _unique([item.access_id for item in self.accesses], "registered unit access")
        if any(not _contains(self.boundary, access.geometry.boundary) for access in self.accesses):
            raise ValueError("registered access outside unit boundary")
        return self


class UnitConnections(VariableModel):
    key: UnitKey
    connections: Connections

    @model_validator(mode="after")
    def distinct(self) -> Self:
        _unique([row.terminal for row in self.connections], "unit connection terminal")
        return self


class PlacedUnit(UnitGeometry):
    """Pose, boundary and access boxes are all expressed in world coordinates."""

    connections: Connections
    accesses: Annotated[tuple[PlacedAccess, ...], Field(max_length=MAX_ACCESSES)]

    @model_validator(mode="after")
    def distinct(self) -> Self:
        _unique([item.access_id for item in self.accesses], "observed unit access")
        _unique([row.terminal for row in self.connections], "observed unit connection terminal")
        return self


def _bound_values(bindings: SizingBindings, values: MosValues) -> dict[str, tuple[str, str]]:
    expected = {
        bindings.finger_width: (values.finger_width.value, values.finger_width.unit),
        bindings.length: (values.length.value, values.length.unit),
        bindings.total_width: (values.total_width.value, values.total_width.unit),
        bindings.m: (str(values.m), "1"),
        bindings.fingers: (str(values.fingers), "1"),
    }
    if bindings.effective_parallel is not None:
        expected[bindings.effective_parallel] = str(values.effective_parallel), "1"
    return expected


class FingerVariant(VariableModel):
    key: LogicalId
    values: MosValues
    sizing_bindings: SizingBindings
    parameters: Parameters
    terminals: MosTerminals
    boundary: LayoutBBox
    orientations: Annotated[tuple[Orientation, ...], Field(min_length=1, max_length=8)]
    units: Annotated[tuple[RegisteredUnit, ...], Field(min_length=1, max_length=MAX_UNITS)]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        _unique([row.name for row in self.parameters], "registered parameter")
        _unique(list(self.orientations), "registered orientation")
        keys = [row.key.identity for row in self.units]
        _unique(keys, "registered unit")
        if not self.values.arithmetic_valid() or set(keys) != _unit_keys(self.values):
            raise ValueError("inconsistent registered width, parallel count or unit inventory")
        parameters = {row.name: (row.value, row.unit) for row in self.parameters}
        if any(
            parameters.get(key) != value
            for key, value in _bound_values(self.sizing_bindings, self.values).items()
        ):
            raise ValueError("registered analog parameters do not match the declared sizing")

        names = set(self.terminals.model_dump().values())
        shared: dict[str, Terminal] = {}
        bodies = []
        for unit in self.units:
            if unit.width != self.values.finger_width or unit.length != self.values.length:
                raise ValueError("unit values do not match registered finger width and length")
            body = _translate(unit.boundary, unit.pose)
            if not _contains(self.boundary, body):
                raise ValueError("registered unit outside device boundary")
            bodies.append(_edges(body))
            # The same physical site may explicitly belong to several fingers.
            # A netlist connection alone does not prove physical accessibility.
            if {access.geometry.name for access in unit.accesses} != names:
                raise ValueError("incomplete or unregistered MOS terminal access")
            for access in unit.accesses:
                placed = _terminal_at(access.geometry, unit.pose)
                if shared.setdefault(access.access_id, placed) != placed:
                    raise ValueError("inconsistent geometry or terminal for shared access ID")
        _unique(bodies, "registered device-local unit body")
        _distinct_pins(shared)
        return self


class FingerRegistry(VariableModel):
    grid_dbu: PositiveDBU
    variants: Annotated[tuple[FingerVariant, ...], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def registered_grid(self) -> Self:
        _unique([row.key for row in self.variants], "registered variant")
        for variant in self.variants:
            boxes = [variant.boundary]
            for unit in variant.units:
                if unit.pose.origin.x % self.grid_dbu or unit.pose.origin.y % self.grid_dbu:
                    raise ValueError("registered unit origin off grid")
                boxes.append(unit.boundary)
                boxes.extend(
                    box
                    for access in unit.accesses
                    for box in (access.geometry.boundary, access.geometry.pin)
                )
            if any(edge % self.grid_dbu for box in boxes for edge in _edges(box)):
                raise ValueError("registered geometry off grid")
        return self


class FingersRequest(VariableModel):
    """Inputs from a pinned source and a separately checked analog placement.

    For analog integration, pass the source, pose, expected_boundary and all
    expected_pins from the same checked row. Each pin represents one explicit
    physical access for its terminal. Standalone requests without expected_pins
    verify the finger registry only, without claiming an analog pin comparison.
    """

    source_revision: LogicalId
    placement_revision: LogicalId
    source: Instance
    pose: Pose
    outline: LayoutBBox
    expected_boundary: LayoutBBox | None = None
    values: MosValues
    units: Annotated[tuple[UnitConnections, ...], Field(max_length=MAX_UNITS)]
    expected_pins: Annotated[tuple[PlacedPin, ...], Field(min_length=4, max_length=4)] | None = None

    @model_validator(mode="after")
    def sizing(self) -> Self:
        if not self.values.arithmetic_valid():
            raise ValueError("inconsistent width or effective parallel count")
        _unique([row.key.identity for row in self.units], "source unit")
        if self.expected_pins is not None:
            _unique([p.geometry.name for p in self.expected_pins], "analog terminal")
            if self.expected_boundary is None:
                raise ValueError("analog pin comparison requires the analog boundary")
        return self


class FingersPlacement(VariableModel):
    source_revision: LogicalId
    placement_revision: LogicalId
    source: Instance
    pose: Pose
    values: MosValues
    boundary: LayoutBBox
    units: Annotated[tuple[PlacedUnit, ...], Field(max_length=MAX_UNITS)]

    @model_validator(mode="after")
    def distinct(self) -> Self:
        _unique([row.key.identity for row in self.units], "observed unit")
        return self


class FingersReadback(VariableModel):
    schema_version: Literal[1] = 1
    placement: FingersPlacement
    saved_revision: LogicalId
    saved_layout_sha256: Digest
    reopened_layout_sha256: Digest
    save_receipt_sha256: Digest
    reopen_receipt_sha256: Digest
    reopen_previous_receipt_sha256: Digest

    @field_validator("schema_version", mode="before")
    @classmethod
    def strict_schema(cls, version: object) -> int:
        if type(version) is not int:
            raise ValueError("integer readback schema required")
        return version

    @model_validator(mode="after")
    def linked(self) -> Self:
        if ZERO_DIGEST in (
            self.saved_layout_sha256,
            self.save_receipt_sha256,
            self.reopen_receipt_sha256,
        ):
            raise ValueError("nonzero readback pins required")
        if (
            self.saved_revision != self.placement.placement_revision
            or self.saved_layout_sha256 != self.reopened_layout_sha256
        ):
            raise ValueError("saved and reopened layouts differ")
        if self.save_receipt_sha256 == self.reopen_receipt_sha256:
            raise ValueError("distinct save and reopen receipts required")
        if self.reopen_previous_receipt_sha256 != self.save_receipt_sha256:
            raise ValueError("reopen predecessor must bind the original save receipt")
        return self

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class FingerFinding(VariableModel):
    code: Literal[
        "off_grid",
        "outside_outline",
        "analog_boundary_mismatch",
        "analog_pin_mismatch",
        "revision_mismatch",
        "source_mismatch",
        "device_values",
        "device_pose",
        "device_boundary",
        "missing_unit",
        "extra_unit",
        "unit_values",
        "unit_pose",
        "unit_boundary",
        "unit_connections",
        "missing_access",
        "extra_access",
        "access_geometry",
        "access_direction",
        "access_terminal",
        "access_net",
    ]
    unit: UnitKey | None = None
    access_id: LogicalId | None = None


class FingersReport(VariableModel):
    source_revision: LogicalId
    placement_revision: LogicalId
    findings: tuple[FingerFinding, ...]
    max_geometry_error_dbu: int = 0
    readback_sha256: Digest | None = None
    reopened_layout_sha256: Digest | None = None

    @property
    def passed(self) -> bool:
        return not self.findings and self.max_geometry_error_dbu == 0

    @property
    def readback_verified(self) -> bool:
        return (
            self.passed
            and self.readback_sha256 not in (None, ZERO_DIGEST)
            and self.reopened_layout_sha256 not in (None, ZERO_DIGEST)
        )

    @property
    def missing_units(self) -> int:
        return sum(finding.code == "missing_unit" for finding in self.findings)

    @property
    def missing_accesses(self) -> int:
        return sum(finding.code == "missing_access" for finding in self.findings)


class FingersPlan(VariableModel):
    placement: FingersPlacement
    report: FingersReport


def _connection_map(rows: Connections) -> dict[str, str]:
    return {row.terminal: row.net for row in rows}


def _admit(
    registry: FingerRegistry, request: FingersRequest
) -> tuple[FingerVariant, dict[tuple[int, int], UnitConnections]]:
    source = request.source
    variant = next((item for item in registry.variants if item.key == source.variant), None)
    if variant is None:
        raise FingersRejected("unregistered_variant", source.name)
    if variant.values != request.values:
        raise FingersRejected("sizing_not_registered", source.name)
    if {row.name: row for row in variant.parameters} != {
        row.name: row for row in source.parameters
    }:
        raise FingersRejected("parameters_not_registered", source.name)
    if request.pose.orientation not in variant.orientations:
        raise FingersRejected("orientation_not_registered", source.name)
    nets = _connection_map(source.connections)
    if nets.keys() != set(variant.terminals.model_dump().values()):
        raise FingersRejected("terminal_set_mismatch", source.name)
    units = {row.key.identity: row for row in request.units}
    if units.keys() != _unit_keys(variant.values):
        raise FingersRejected("unit_binding_set_mismatch", source.name)
    for row in units.values():
        if _connection_map(row.connections) != nets:
            copy, finger = row.key.identity
            raise FingersRejected("unit_connection_mismatch", f"{source.name}/{copy}/{finger}")
    return variant, units


def _project_unit(template: RegisteredUnit, parent: Pose, binding: UnitConnections) -> PlacedUnit:
    pose = Pose(
        origin=transform_point(template.pose.origin, parent.orientation, translation=parent.origin),
        orientation=compose_orientation(template.pose.orientation, parent.orientation),
    )
    nets = _connection_map(binding.connections)
    return PlacedUnit(
        key=template.key,
        pose=pose,
        width=template.width,
        length=template.length,
        boundary=_translate(template.boundary, pose),
        connections=binding.connections,
        accesses=tuple(
            PlacedAccess(
                access_id=row.access_id,
                geometry=_terminal_at(row.geometry, pose),
                net=nets[row.geometry.name],
            )
            for row in template.accesses
        ),
    )


def _matches_analog(request: FingersRequest, units: tuple[PlacedUnit, ...]) -> bool:
    if request.expected_pins is None:
        return True
    # Select an actual registered access, never a union box or an inferred point.
    return all(
        any(
            access.geometry == pin.geometry and access.net == pin.net
            for unit in units
            for access in unit.accesses
        )
        for pin in request.expected_pins
    )


def plan_fingers(registry: FingerRegistry, request: FingersRequest) -> FingersPlan:
    """Project explicitly registered unit bodies and pin boxes using the analog pose."""
    registry, request = _validated(FingerRegistry, registry), _validated(FingersRequest, request)
    variant, bindings = _admit(registry, request)
    try:
        boundary = _translate(variant.boundary, request.pose)
        units = tuple(
            _project_unit(row, request.pose, bindings[row.key.identity]) for row in variant.units
        )
    except ValidationError:
        raise FingersRejected("coordinate_out_of_range", request.source.name) from None

    findings = []
    grid = registry.grid_dbu
    if any(
        value % grid
        for value in (*_edges(request.outline), request.pose.origin.x, request.pose.origin.y)
    ):
        findings.append(FingerFinding(code="off_grid"))
    if not _contains(request.outline, boundary):
        findings.append(FingerFinding(code="outside_outline"))
    if request.expected_boundary is not None and request.expected_boundary != boundary:
        findings.append(FingerFinding(code="analog_boundary_mismatch"))
    if not _matches_analog(request, units):
        findings.append(FingerFinding(code="analog_pin_mismatch"))
    return FingersPlan(
        placement=FingersPlacement(
            source_revision=request.source_revision,
            placement_revision=request.placement_revision,
            source=request.source,
            pose=request.pose,
            values=request.values,
            boundary=boundary,
            units=units,
        ),
        report=FingersReport(
            source_revision=request.source_revision,
            placement_revision=request.placement_revision,
            findings=tuple(findings),
        ),
    )


def _box_error(first: LayoutBBox, second: LayoutBBox) -> int:
    return max(abs(a - b) for a, b in zip(_edges(first), _edges(second), strict=True))


def _pose_error(first: Pose, second: Pose) -> int:
    return max(abs(first.origin.x - second.origin.x), abs(first.origin.y - second.origin.y))


def _check_unit(expected: PlacedUnit, observed: PlacedUnit, findings: list[FingerFinding]) -> int:
    key = expected.key
    if (expected.width, expected.length) != (observed.width, observed.length):
        findings.append(FingerFinding(code="unit_values", unit=key))
    if expected.pose != observed.pose:
        findings.append(FingerFinding(code="unit_pose", unit=key))
    if expected.boundary != observed.boundary:
        findings.append(FingerFinding(code="unit_boundary", unit=key))
    if _connection_map(expected.connections) != _connection_map(observed.connections):
        findings.append(FingerFinding(code="unit_connections", unit=key))
    error = max(
        _box_error(expected.boundary, observed.boundary), _pose_error(expected.pose, observed.pose)
    )

    wanted = {row.access_id: row for row in expected.accesses}
    actual = {row.access_id: row for row in observed.accesses}
    findings.extend(
        FingerFinding(code="missing_access", unit=key, access_id=site)
        for site in sorted(wanted.keys() - actual.keys())
    )
    findings.extend(
        FingerFinding(code="extra_access", unit=key, access_id=site)
        for site in sorted(actual.keys() - wanted.keys())
    )
    for site in sorted(wanted.keys() & actual.keys()):
        a, b = wanted[site], actual[site]
        distance = max(
            _box_error(a.geometry.boundary, b.geometry.boundary),
            _box_error(a.geometry.pin, b.geometry.pin),
        )
        error = max(error, distance)
        if distance:
            findings.append(FingerFinding(code="access_geometry", unit=key, access_id=site))
        if a.geometry.direction != b.geometry.direction:
            findings.append(FingerFinding(code="access_direction", unit=key, access_id=site))
        if a.geometry.name != b.geometry.name:
            findings.append(FingerFinding(code="access_terminal", unit=key, access_id=site))
        if a.net != b.net:
            findings.append(FingerFinding(code="access_net", unit=key, access_id=site))
    return error


def check_fingers(
    registry: FingerRegistry,
    request: FingersRequest,
    readback: FingersReadback,
    *,
    trusted_readback_sha256: str,
) -> FingersReport:
    """Compare with a separately authenticated reopen record.

    The caller must pin the source, registry and analog inputs and obtain the
    readback digest from a trusted receipt independent of the supplied record.
    This pure comparison cannot establish provenance or perform a native reopen.
    """
    readback = _validated(FingersReadback, readback)
    if readback.sha256 != _DIGEST.validate_python(trusted_readback_sha256, strict=True):
        raise FingersRejected("untrusted_readback", readback.placement.source.name)
    request = _validated(FingersRequest, request)
    plan = plan_fingers(registry, request)
    expected, observed = plan.placement, readback.placement
    findings = list(plan.report.findings)
    codes = {finding.code for finding in findings}
    if "analog_pin_mismatch" not in codes and not _matches_analog(request, observed.units):
        findings.append(FingerFinding(code="analog_pin_mismatch"))
    # Include extra units and extra accesses in physical checks too.
    poses = [observed.pose, *(u.pose for u in observed.units)]
    boxes = [observed.boundary, *(u.boundary for u in observed.units)]
    boxes.extend(
        box
        for u in observed.units
        for a in u.accesses
        for box in (a.geometry.boundary, a.geometry.pin)
    )
    if "off_grid" not in codes and (
        any(c % registry.grid_dbu for p in poses for c in (p.origin.x, p.origin.y))
        or any(c % registry.grid_dbu for box in boxes for c in _edges(box))
    ):
        findings.append(FingerFinding(code="off_grid"))
    if "outside_outline" not in codes and any(not _contains(request.outline, b) for b in boxes):
        findings.append(FingerFinding(code="outside_outline"))
    if (expected.source_revision, expected.placement_revision) != (
        observed.source_revision,
        observed.placement_revision,
    ):
        findings.append(FingerFinding(code="revision_mismatch"))
    if expected.source != observed.source:
        findings.append(FingerFinding(code="source_mismatch"))
    if expected.values != observed.values:
        findings.append(FingerFinding(code="device_values"))
    if expected.pose != observed.pose:
        findings.append(FingerFinding(code="device_pose"))
    if expected.boundary != observed.boundary:
        findings.append(FingerFinding(code="device_boundary"))
    error = max(
        _box_error(expected.boundary, observed.boundary), _pose_error(expected.pose, observed.pose)
    )

    wanted = {row.key.identity: row for row in expected.units}
    actual = {row.key.identity: row for row in observed.units}
    findings.extend(
        FingerFinding(code="missing_unit", unit=wanted[key].key)
        for key in sorted(wanted.keys() - actual.keys())
    )
    findings.extend(
        FingerFinding(code="extra_unit", unit=actual[key].key)
        for key in sorted(actual.keys() - wanted.keys())
    )
    for key in sorted(wanted.keys() & actual.keys()):
        error = max(error, _check_unit(wanted[key], actual[key], findings))
    return FingersReport(
        source_revision=expected.source_revision,
        placement_revision=expected.placement_revision,
        max_geometry_error_dbu=error,
        findings=tuple(findings),
        readback_sha256=readback.sha256,
        reopened_layout_sha256=readback.reopened_layout_sha256,
    )
