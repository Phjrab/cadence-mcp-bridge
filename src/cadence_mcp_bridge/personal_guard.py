"""Offline verification of one registered, rectangular guard and its explicit tap domains.

The caller authenticates the registration and independent full shape projection.
All boxes are in world DBU. A physical ID roster covers the complete region of
interest, including foreign material. This geometric check does not run DRC,
extract electrical resistance or establish that a native capture is complete.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations, pairwise
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge import personal_analog as analog
from cadence_mcp_bridge.layout_models import ZERO_DIGEST, LayoutBBox, PositiveDBU
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)

type _Box = tuple[int, int, int, int]
type _Point = tuple[Fraction, Fraction]
type _Margin = Annotated[int, Field(ge=0, lt=2**31)]
type _IDs = Annotated[tuple[LogicalId, ...], Field(min_length=1, max_length=64)]
type Role = Literal["active", "implant", "metal", "contact"]


class Domain(VariableModel):
    region: BindingName
    net: BindingName
    potential: Literal["power", "substrate"]
    polarity: Literal["n", "p"]


class Band(VariableModel):
    layer: BindingName
    outer: LayoutBBox
    opening: LayoutBBox
    objects: _IDs

    @model_validator(mode="after")
    def annulus(self) -> Self:
        if not analog._contains(self.outer, self.opening, strict=True):
            raise ValueError("nonpositive guard band")
        return self


class ContactRule(VariableModel):
    layer: BindingName
    objects: _IDs
    width_dbu: PositiveDBU
    height_dbu: PositiveDBU
    active_enclosure_dbu: _Margin
    implant_enclosure_dbu: _Margin
    metal_enclosure_dbu: _Margin
    spacing_metric: Literal["euclidean_edge"]
    min_spacing_dbu: PositiveDBU


class Area(VariableModel):
    name: LogicalId
    domain: Domain
    box: LayoutBBox


class Protected(VariableModel):
    area: Area
    max_distance_dbu: PositiveDBU


class GuardRegistration(VariableModel):
    registry: analog.Registry
    request: analog.PlacementRequest
    revision: LogicalId
    instance: BindingName
    domain: Domain
    active: Band
    implant: Band
    metal: Band
    implant_over_active_dbu: _Margin
    contacts: ContactRule
    distance_metric: Literal["euclidean_to_cut_center"]
    max_band_distance_dbu: PositiveDBU
    protected: Annotated[tuple[Protected, ...], Field(min_length=1, max_length=32)]

    @model_validator(mode="after")
    def explicit(self) -> Self:
        records = (self.active, self.implant, self.metal, self.contacts)
        analog._unique([row.layer for row in records], "guard layer")
        analog._unique([key for row in records for key in row.objects], "physical ID")
        if (
            self.contacts.width_dbu % self.registry.grid_dbu
            or self.contacts.height_dbu % self.registry.grid_dbu
        ):
            raise ValueError("off-grid registered cut size")
        analog._unique(["active", *(p.area.name for p in self.protected)], "guard domain area")
        if any(p.area.domain != self.domain for p in self.protected):
            raise ValueError("interior region belongs to another tap domain")
        boxes = [
            b
            for band in (self.active, self.implant, self.metal)
            for b in (band.outer, band.opening)
        ]
        boxes.extend(p.area.box for p in self.protected)
        if any(c % self.registry.grid_dbu for box in boxes for c in analog._edges(box)):
            raise ValueError("registered guard geometry off grid")
        return self


class Shape(VariableModel):
    object_id: LogicalId
    role: Role
    domain: Domain
    layer: BindingName
    box: LayoutBBox


class GuardReadback(VariableModel):
    registration_sha256: Digest
    source_revision: LogicalId
    saved_revision: LogicalId
    reopened_revision: LogicalId
    saved_layout_sha256: Digest
    reopened_layout_sha256: Digest
    save_receipt_sha256: Digest
    reopen_receipt_sha256: Digest
    reopen_previous_receipt_sha256: Digest
    placements: Annotated[tuple[analog.Placement, ...], Field(min_length=1, max_length=128)]
    terminal_layer: BindingName
    shapes: Annotated[tuple[Shape, ...], Field(max_length=320)]
    areas: Annotated[tuple[Area, ...], Field(max_length=32)]

    @model_validator(mode="after")
    def independent(self) -> Self:
        analog._unique([s.object_id for s in self.shapes], "observed guard object")
        analog._unique([a.name for a in self.areas], "observed guard area")
        if (
            self.saved_revision != self.reopened_revision
            or self.saved_layout_sha256 != self.reopened_layout_sha256
            or self.save_receipt_sha256 == self.reopen_receipt_sha256
            or self.reopen_previous_receipt_sha256 != self.save_receipt_sha256
            or ZERO_DIGEST
            in (self.saved_layout_sha256, self.save_receipt_sha256, self.reopen_receipt_sha256)
        ):
            raise ValueError("guard receipt linkage")
        return self


@dataclass(frozen=True)
class Finding:
    code: str
    subjects: tuple[str, ...]
    area_dbu2: int | None = None


@dataclass(frozen=True)
class Distance:
    area: str
    limit_dbu: int
    maximum_squared_dbu2: Fraction | None

    @property
    def status(self) -> Literal["pass", "violation", "unverified"]:
        if self.maximum_squared_dbu2 is None:
            return "unverified"
        return "pass" if self.maximum_squared_dbu2 <= self.limit_dbu**2 else "violation"


@dataclass(frozen=True)
class GuardReport:
    findings: tuple[Finding, ...]
    contact_count: int
    minimum_spacing_squared_dbu2: int | None
    distances: tuple[Distance, ...]

    @property
    def passed(self) -> bool:
        return (
            not self.findings
            and bool(self.distances)
            and all(d.status == "pass" for d in self.distances)
        )


def _strips(band: Band) -> tuple[_Box, ...]:
    x, y, u, v = analog._edges(band.outer)
    a, b, c, d = analog._edges(band.opening)
    return ((x, y, a, v), (c, y, u, v), (a, y, c, b), (a, d, c, v))


def _expand(box: _Box, margin: int) -> _Box:
    x, y, u, v = box
    return x - margin, y - margin, u + margin, v + margin


def _size(rect: _Box) -> int:
    return (rect[2] - rect[0]) * (rect[3] - rect[1])


def _area(rectangles: list[_Box]) -> int:
    """Union area from non-overlapping x slabs, never a sum of overlapping patches."""
    edges = sorted({x for r in rectangles for x in (r[0], r[2])})
    result = 0
    for left, right in pairwise(edges):
        end = None
        for bottom, top in sorted((b, d) for a, b, c, d in rectangles if a <= left and c >= right):
            result += (right - left) * (
                top - bottom if end is None else max(0, top - max(bottom, end))
            )
            end = top if end is None else max(end, top)
    return result


def _covered(box: _Box, rectangles: list[_Box]) -> int:
    x, y, u, v = box
    return _area(
        [
            (max(x, a), max(y, b), min(u, c), min(v, d))
            for a, b, c, d in rectangles
            if x < c and a < u and y < d and b < v
        ]
    )


def _connected(rectangles: list[_Box]) -> bool:
    remaining = list(rectangles)
    if not remaining:
        return False
    todo = [remaining.pop()]
    while todo:
        x, y, u, v = todo.pop()
        for other in remaining[:]:
            a, b, c, d = other
            dx, dy = min(c, u) - max(x, a), min(d, v) - max(y, b)
            if min(dx, dy) >= 0 and max(dx, dy) > 0:
                todo.append(other)
                remaining.remove(other)
    return not remaining


def _spacing(a: _Box, b: _Box) -> int:
    return sum(max(0, a[k] - b[k + 2], b[k] - a[k + 2]) ** 2 for k in (0, 1))


def _clip(vertices: list[_Point], a: Fraction, b: Fraction, c: Fraction) -> list[_Point]:
    """Clip a convex polygon to a*x + b*y <= c without rounding bisectors."""
    if not vertices:
        return []
    output = []
    x, y = vertices[-1]
    first = a * x + b * y - c
    for u, v in vertices:
        second = a * u + b * v - c
        if (first < 0 < second) or (second < 0 < first):
            t = first / (first - second)
            output.append((x + t * (u - x), y + t * (v - y)))
        if second <= 0:
            output.append((u, v))
        x, y, first = u, v, second
    return output


type _Cell = tuple[_Point, list[_Point]]


def _cells(centers: list[_Point], outline: _Box) -> list[_Cell]:
    """Reuse the same nearest-center partition for every application area."""
    left, bottom, right, top = outline
    corners = [
        (Fraction(a), Fraction(b))
        for a, b in ((left, bottom), (right, bottom), (right, top), (left, top))
    ]
    cells = []
    for x, y in centers:
        polygon = corners
        for u, v in centers:
            if (u, v) != (x, y):
                polygon = _clip(polygon, 2 * (u - x), 2 * (v - y), u * u + v * v - x * x - y * y)
        cells.append(((x, y), polygon))
    return cells


def _maximum(boxes: tuple[_Box, ...], cells: list[_Cell]) -> Fraction | None:
    # On each closed Voronoi cell the squared distance is a convex quadratic
    # to one fixed center. Its maximum on a clipped rectangle is at a vertex.
    result = None
    one, zero = Fraction(1), Fraction(0)
    for (x, y), cell in cells:
        for left, bottom, right, top in boxes:
            polygon = _clip(cell, -one, zero, Fraction(-left))
            polygon = _clip(polygon, one, zero, Fraction(right))
            polygon = _clip(polygon, zero, -one, Fraction(-bottom))
            polygon = _clip(polygon, zero, one, Fraction(top))
            for a, b in polygon:
                distance = (a - x) ** 2 + (b - y) ** 2
                result = distance if result is None else max(result, distance)
    return result


def _admit(spec: GuardRegistration, obs: GuardReadback) -> _Box:
    if (
        obs.source_revision != spec.request.source_revision
        or obs.saved_revision != spec.revision
        or not analog.check_analog(spec.registry, spec.request, obs.placements).passed
    ):
        raise ValueError("guard placement not established")
    guard = next((p for p in obs.placements if p.source.name == spec.instance), None)
    if guard is None or guard.opening is None or guard.pins[0].net != spec.domain.net:
        raise ValueError("registered guard instance or terminal mismatch")
    for band in (spec.active, spec.implant, spec.metal):
        if not analog._contains(guard.boundary, band.outer) or not analog._contains(
            band.opening, guard.opening
        ):
            raise ValueError("registered band escapes the analog guard")
    if any(not analog._contains(guard.opening, p.area.box) for p in spec.protected):
        raise ValueError("application area outside the analog opening")
    return analog._edges(guard.pins[0].geometry.pin)


def _inventory(
    spec: GuardRegistration, obs: GuardReadback, issues: list[Finding]
) -> dict[Role, dict[str, _Box]]:
    expected: dict[str, tuple[Role, str]] = {}
    layers: dict[Role, Band | ContactRule] = {
        "active": spec.active,
        "implant": spec.implant,
        "metal": spec.metal,
        "contact": spec.contacts,
    }
    for role, layer in layers.items():
        for key in layer.objects:
            expected[key] = (role, layer.layer)
    result: dict[Role, dict[str, _Box]] = {role: {} for role in layers}
    for key in sorted(expected.keys() - {s.object_id for s in obs.shapes}):
        issues.append(Finding("missing_shape", (key,)))
    for s in sorted(obs.shapes, key=lambda shape: shape.object_id):
        key = s.object_id
        rect = analog._edges(s.box)
        previous = len(issues)
        if key not in expected:
            issues.append(Finding("extra_shape", (key,)))
        elif expected[key] != (s.role, s.layer):
            issues.append(Finding("role_or_layer", (key,)))
        if s.domain.net != spec.domain.net:
            issues.append(Finding("foreign_net", (key,)))
        if s.domain.polarity != spec.domain.polarity:
            issues.append(Finding("polarity", (key,)))
        if (s.domain.region, s.domain.potential) != (spec.domain.region, spec.domain.potential):
            issues.append(Finding("foreign_domain", (key,)))
        if any(n % spec.registry.grid_dbu for n in rect):
            issues.append(Finding("off_grid", (key,)))
        if len(issues) == previous:
            result[s.role][key] = rect
    return result


def _band(role: Role, band: Band, shapes: dict[str, _Box], issues: list[Finding]) -> None:
    target = _strips(band)
    parts = list(shapes.values())
    covered = sum(_covered(b, parts) for b in target)
    holes = sum(map(_size, target)) - covered
    outside = _area(parts) - covered
    if holes:
        issues.append(Finding("band_gap", (role,), holes))
    if outside:
        issues.append(Finding("band_patch", (role,), outside))
    if not _connected(parts):
        issues.append(Finding("disconnected_band", (role,)))
    x, y, u, v = analog._edges(band.outer)
    a, b, c, d = analog._edges(band.opening)
    for i, corner in enumerate(((x, y, a, b), (c, y, u, b), (c, d, u, v), (x, d, a, v))):
        missing = _size(corner) - _covered(corner, parts)
        if missing:
            issues.append(Finding("open_corner", (role, str(i)), missing))
    for key, box in shapes.items():
        if _covered(box, [r for k, r in shapes.items() if k != key]) == _size(box):
            issues.append(Finding("redundant_patch", (role, key)))


def check_guard(
    spec: GuardRegistration,
    readback: GuardReadback,
    *,
    trusted_spec_sha256: str,
    trusted_readback_sha256: str,
) -> GuardReport:
    """Validate one guard against independent pins supplied by the caller.

    Spacing is the minimum distance between closed cut boxes. The two kinds
    of distance limits apply to every point of the active band or explicitly
    supplied interior area, using the nearest valid same-domain cut center.
    Squared distances are exact rational DBU². Incomplete geometry or ambiguous
    applicability cannot certify distances. No process rules are inferred.
    """
    spec = analog._validated(GuardRegistration, spec)
    obs = analog._validated(GuardReadback, readback)
    if (
        type(trusted_spec_sha256) is not str
        or type(trusted_readback_sha256) is not str
        or canonical_digest(spec) != trusted_spec_sha256
        or obs.registration_sha256 != trusted_spec_sha256
        or canonical_digest(obs) != trusted_readback_sha256
    ):
        raise ValueError("untrusted guard evidence")
    terminal = _admit(spec, obs)
    issues: list[Finding] = []
    shapes = _inventory(spec, obs, issues)
    if {a.name: a for a in obs.areas} != {p.area.name: p.area for p in spec.protected}:
        issues.append(Finding("application_area_mismatch", (spec.instance,)))
    _band("active", spec.active, shapes["active"], issues)
    _band("implant", spec.implant, shapes["implant"], issues)
    _band("metal", spec.metal, shapes["metal"], issues)
    boxes = {role: list(layer.values()) for role, layer in shapes.items()}
    if obs.terminal_layer != spec.metal.layer or _covered(terminal, boxes["metal"]) != _size(
        terminal
    ):
        issues.append(Finding("unconnected_terminal", (spec.instance,)))
    for key, active in shapes["active"].items():
        region = _expand(active, spec.implant_over_active_dbu)
        if _covered(region, boxes["implant"]) != _size(region):
            issues.append(Finding("implant_enclosure", (key,)))

    rule = spec.contacts
    cuts = shapes["contact"]
    margins: dict[Role, int] = {
        "active": rule.active_enclosure_dbu,
        "implant": rule.implant_enclosure_dbu,
        "metal": rule.metal_enclosure_dbu,
    }
    for key, (x, y, u, v) in cuts.items():
        if (u - x, v - y) != (rule.width_dbu, rule.height_dbu):
            issues.append(Finding("cut_size", (key,)))
        for role, margin in margins.items():
            needed = _expand(cuts[key], margin)
            if _covered(needed, boxes[role]) != _size(needed):
                issues.append(Finding("contact_enclosure", (key, role)))
    minimum = None
    for left, right in combinations(sorted(cuts), 2):
        distance = _spacing(cuts[left], cuts[right])
        minimum = distance if minimum is None else min(minimum, distance)
        if distance < rule.min_spacing_dbu**2:
            issues.append(Finding("contact_spacing", (left, right)))
    centers = [(Fraction(x + u, 2), Fraction(y + v, 2)) for x, y, u, v in cuts.values()]
    cells = [] if issues else _cells(centers, analog._edges(spec.request.outline))
    domains = [("active", spec.max_band_distance_dbu, _strips(spec.active))]
    domains.extend(
        (p.area.name, p.max_distance_dbu, (analog._edges(p.area.box),)) for p in spec.protected
    )
    distances = tuple(
        Distance(name, limit, _maximum(rects, cells)) for name, limit, rects in domains
    )
    for result in distances:
        if result.status == "violation":
            issues.append(Finding("distance", (result.area,)))
    return GuardReport(tuple(issues), len(cuts), minimum, distances)
