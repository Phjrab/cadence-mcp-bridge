"""Bounded, in-memory hierarchy assembly and independent readback comparison."""

from __future__ import annotations

import hashlib
import json
from itertools import combinations
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, ValidationError, model_validator

from cadence_mcp_bridge.layout_models import (
    ZERO_DIGEST,
    LayerPurpose,
    LayoutBBox,
    LayoutPoint,
    LayoutTechnology,
    Orientation,
)
from cadence_mcp_bridge.layout_transforms import (
    compose_orientation,
    transform_bbox,
    transform_point,
)
from cadence_mcp_bridge.layout_verification import (
    DrcResult,
    FixedCheckProfile,
    LvsResult,
    SchematicReference,
)
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.schematic_plan import RevisionBinding, TerminalConnection
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)

MAX_CELLS = 64
MAX_DEPTH = 16
MAX_OCCURRENCES = 512
MAX_PORTS = 32
_DIGEST = TypeAdapter(Digest)
_RevisionKey = tuple[str, str, str]


class HierarchyRejected(ValueError):
    def __init__(self, reason: str, subject: str):
        self.reason = reason
        self.subject = subject
        super().__init__(f"{reason} ({subject})")


def _key(binding: RevisionBinding) -> _RevisionKey:
    return binding.workspace_id, binding.design_id, binding.revision_id


def _unique(values: list[str], field: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"duplicate {field}")


def _pins_required(*pins: str | None) -> None:
    if any(pin is None or pin == ZERO_DIGEST for pin in pins):
        raise ValueError("nonzero evidence pins required")


def _contains(outer: LayoutBBox, inner: LayoutBBox) -> bool:
    return (
        outer.lower_left.x <= inner.lower_left.x <= inner.upper_right.x <= outer.upper_right.x
        and outer.lower_left.y <= inner.lower_left.y <= inner.upper_right.y <= outer.upper_right.y
    )


def _overlaps(a: LayoutBBox, b: LayoutBBox) -> bool:
    return max(a.lower_left.x, b.lower_left.x) < min(a.upper_right.x, b.upper_right.x) and max(
        a.lower_left.y, b.lower_left.y
    ) < min(a.upper_right.y, b.upper_right.y)


def _touches(a: LayoutBBox, b: LayoutBBox) -> bool:
    # Conductors can short at an edge or a single corner. Cell boundaries may abut.
    return (
        a.lower_left.x <= b.upper_right.x
        and b.lower_left.x <= a.upper_right.x
        and a.lower_left.y <= b.upper_right.y
        and b.lower_left.y <= a.upper_right.y
    )


def _corners(box: LayoutBBox) -> tuple[LayoutPoint, LayoutPoint]:
    return box.lower_left, box.upper_right


class CellRef(VariableModel):
    binding: RevisionBinding
    layout_sha256: Digest

    @model_validator(mode="after")
    def pinned(self) -> Self:
        _pins_required(self.layout_sha256, self.binding.source_baseline_sha256)
        if self.binding.parent_revision_id is not None:
            _pins_required(self.binding.parent_revision_sha256)
        return self


class Port(LayerPurpose):
    port_id: LogicalId
    net_id: LogicalId
    bbox_dbu: LayoutBBox


class ChildPlacement(VariableModel):
    instance_id: LogicalId
    child: CellRef
    origin_dbu: LayoutPoint
    orientation: Orientation
    connections: Annotated[tuple[TerminalConnection, ...], Field(max_length=MAX_PORTS)]

    @model_validator(mode="after")
    def canonical_connections(self) -> Self:
        _unique([row.terminal_id for row in self.connections], "instance terminal")
        object.__setattr__(
            self, "connections", tuple(sorted(self.connections, key=lambda row: row.terminal_id))
        )
        return self


class CellDefinition(VariableModel):
    schema_version: Literal[1] = 1
    binding: RevisionBinding
    layout_top: BindingName
    schematic: SchematicReference
    boundary: LayoutBBox
    nets: Annotated[tuple[LogicalId, ...], Field(max_length=128)]
    ports: Annotated[tuple[Port, ...], Field(max_length=MAX_PORTS)]
    instances: Annotated[tuple[ChildPlacement, ...], Field(max_length=64)]

    @model_validator(mode="after")
    def canonical_definition(self) -> Self:
        _pins_required(self.binding.source_baseline_sha256, self.schematic.semantic_sha256)
        if self.binding.parent_revision_id is not None:
            _pins_required(self.binding.parent_revision_sha256)
        _unique(list(self.nets), "net")
        _unique([port.port_id for port in self.ports], "port")
        _unique([row.instance_id for row in self.instances], "instance")
        object.__setattr__(self, "nets", tuple(sorted(self.nets)))
        object.__setattr__(self, "ports", tuple(sorted(self.ports, key=lambda port: port.port_id)))
        object.__setattr__(
            self, "instances", tuple(sorted(self.instances, key=lambda row: row.instance_id))
        )
        return self

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class CellRevision(VariableModel):
    reference: CellRef
    definition: CellDefinition

    @model_validator(mode="after")
    def exact_binding(self) -> Self:
        if self.definition.binding != self.reference.binding:
            raise ValueError("cell reference and definition bind different revisions")
        return self


class ReopenRecord(VariableModel):
    """Reviewed projection of the original save and independent reopen evidence."""

    schema_version: Literal[1] = 1
    saved: CellRef
    reopened: CellRef
    save_operation_id: OperationId
    reopen_operation_id: OperationId
    save_receipt_sha256: Digest
    reopen_receipt_sha256: Digest
    reopen_previous_receipt_sha256: Digest
    projection_sha256: Digest

    @model_validator(mode="after")
    def independent(self) -> Self:
        _pins_required(self.save_receipt_sha256, self.reopen_receipt_sha256, self.projection_sha256)
        if self.saved != self.reopened:
            raise ValueError("saved and reopened layout identities differ")
        if self.reopen_receipt_sha256 == self.save_receipt_sha256:
            raise ValueError("distinct save and reopen receipts required")
        if self.reopen_previous_receipt_sha256 != self.save_receipt_sha256:
            raise ValueError("reopen predecessor must bind the original save receipt")
        return self

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class RequiredCheck(VariableModel):
    reference: CellRef
    check_profile_sha256: Digest
    report_sha256: Digest
    violations: Annotated[int, Field(ge=0, le=4096)]

    @model_validator(mode="after")
    def pinned(self) -> Self:
        _pins_required(self.check_profile_sha256, self.report_sha256)
        return self


class ChildApproval(VariableModel):
    """Bind each check to the saved revision and its independent readback.

    A leaf projects to its CellDefinition. An assembled cell projects to the
    complete HierarchyImage in its own frame, as checked by compare_reopened.
    """

    schema_version: Literal[1] = 1
    readback: ReopenRecord
    drc: DrcResult
    lvs: LvsResult
    required: RequiredCheck

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class HierarchyTrust(VariableModel):
    """Inputs supplied by the integrating application through its trusted evidence path."""

    technology: LayoutTechnology
    verification_fingerprint_sha256: Digest
    approved_child_sha256s: Annotated[tuple[Digest, ...], Field(max_length=256)]

    @model_validator(mode="after")
    def pinned(self) -> Self:
        _unique(list(self.approved_child_sha256s), "trusted child pin")
        _pins_required(self.verification_fingerprint_sha256, *self.approved_child_sha256s)
        return self


def verification_fingerprint(
    technology: LayoutTechnology,
    drc_profile: FixedCheckProfile,
    lvs_profile: FixedCheckProfile,
    required_check_sha256: str,
) -> str:
    """Fingerprint shared policy; bind each top and schematic separately at admission."""
    technology = _validated(LayoutTechnology, technology)
    drc_profile = _validated(FixedCheckProfile, drc_profile)
    lvs_profile = _validated(FixedCheckProfile, lvs_profile)
    if drc_profile.kind != "drc" or lvs_profile.kind != "lvs":
        raise ValueError("expected a DRC profile followed by an LVS profile")
    _pins_required(_DIGEST.validate_python(required_check_sha256, strict=True))
    shared = {"layout_top", "schematic"}
    scope = {
        "schema": "hierarchy-verification-v1",
        "technology_sha256": technology.semantic_sha256,
        "drc": drc_profile.model_dump(mode="json", exclude=shared),
        "lvs": lvs_profile.model_dump(mode="json", exclude=shared),
        "required_check_sha256": required_check_sha256,
    }
    return hashlib.sha256(
        json.dumps(scope, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class Occurrence(VariableModel):
    path: Annotated[tuple[LogicalId, ...], Field(min_length=1, max_length=MAX_DEPTH)]
    placement: ChildPlacement
    definition_sha256: Digest
    world_origin_dbu: LayoutPoint
    world_orientation: Orientation
    world_boundary: LayoutBBox
    world_ports: Annotated[tuple[Port, ...], Field(max_length=MAX_PORTS)]

    @model_validator(mode="after")
    def canonical_ports(self) -> Self:
        _pins_required(self.definition_sha256)
        if self.path[-1] != self.placement.instance_id:
            raise ValueError("occurrence path must end in the instance ID")
        _unique([port.port_id for port in self.world_ports], "world port")
        object.__setattr__(
            self, "world_ports", tuple(sorted(self.world_ports, key=lambda port: port.port_id))
        )
        return self


class HierarchyImage(VariableModel):
    schema_version: Literal[1] = 1
    root: CellDefinition
    technology_sha256: Digest
    occurrences: Annotated[tuple[Occurrence, ...], Field(max_length=MAX_OCCURRENCES)]

    @model_validator(mode="after")
    def canonical_occurrences(self) -> Self:
        _pins_required(self.technology_sha256)
        _unique(["/".join(row.path) for row in self.occurrences], "occurrence path")
        object.__setattr__(
            self, "occurrences", tuple(sorted(self.occurrences, key=lambda row: row.path))
        )
        return self

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class HierarchyPlan(VariableModel):
    schema_version: Literal[1] = 1
    image: HierarchyImage
    verification_fingerprint_sha256: Digest
    child_approval_sha256s: Annotated[tuple[Digest, ...], Field(min_length=1, max_length=MAX_CELLS)]
    # Retain the identities needed to detect parent reuse after a restart. One
    # save/reopen pair may share an operation, but never a receipt.
    child_evidence_sha256s: Annotated[
        tuple[Digest, ...], Field(min_length=8, max_length=9 * MAX_CELLS)
    ]

    @model_validator(mode="after")
    def canonical_pins(self) -> Self:
        _pins_required(
            self.verification_fingerprint_sha256,
            *self.child_approval_sha256s,
            *self.child_evidence_sha256s,
        )
        _unique(list(self.child_approval_sha256s), "plan approval pin")
        _unique(list(self.child_evidence_sha256s), "plan evidence pin")
        revisions = {_key(row.placement.child.binding) for row in self.image.occurrences}
        count = len(revisions)
        if len(self.child_approval_sha256s) != count or not (
            8 * count <= len(self.child_evidence_sha256s) <= 9 * count
        ):
            raise ValueError("incomplete plan evidence")
        object.__setattr__(
            self, "child_approval_sha256s", tuple(sorted(self.child_approval_sha256s))
        )
        object.__setattr__(
            self, "child_evidence_sha256s", tuple(sorted(self.child_evidence_sha256s))
        )
        return self

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class VerifiedAssembly(VariableModel):
    revision: CellRef
    plan_sha256: Digest
    image_sha256: Digest
    readback_record_sha256: Digest


def _raw(value: object) -> object:
    # model_copy(update=...) bypasses validation. A schema-driven model_dump
    # silently drops extra fields, including ones on nested evidence records.
    if isinstance(value, VariableModel):
        value = dict(value)
    if isinstance(value, dict):
        if "schema_version" in value and type(value["schema_version"]) is not int:
            raise ValueError("hierarchy schema version must be an integer")
        return {key: _raw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return tuple(_raw(item) for item in value)
    return value


def _validated[Model: VariableModel](model: type[Model], value: Model) -> Model:
    if type(value) is not model:
        raise TypeError(f"expected {model.__name__}")
    return model.model_validate(_raw(value))


def _recheck_rows[Model: VariableModel](
    model: type[Model], rows: tuple[Model, ...]
) -> tuple[Model, ...]:
    if type(rows) is not tuple or len(rows) > MAX_CELLS:
        raise ValueError("expected a bounded tuple of records")
    return tuple(_validated(model, row) for row in rows)


def _operation_pin(operation_id: str) -> str:
    return hashlib.sha256(("hierarchy-operation:" + operation_id).encode("ascii")).hexdigest()


def _readback_pins(record: ReopenRecord) -> tuple[str, ...]:
    operations = {record.save_operation_id, record.reopen_operation_id}
    return (
        record.save_receipt_sha256,
        record.reopen_receipt_sha256,
        *(_operation_pin(operation) for operation in operations),
    )


def _admit(
    revision: CellRevision, approval: ChildApproval, trust: HierarchyTrust, evidence: set[str]
) -> None:
    ref, cell = revision.reference, revision.definition
    subject = cell.binding.revision_id
    if approval.sha256 not in trust.approved_child_sha256s:
        raise HierarchyRejected("untrusted_child_approval", subject)
    # Projection comparison requires the checked and bounded catalog below.
    if approval.readback.reopened != ref:
        raise HierarchyRejected("child_readback_mismatch", subject)
    drc, lvs, required = approval.drc, approval.lvs, approval.required
    for check in (drc, lvs):
        context = check.context
        if (
            context.request.binding != ref.binding
            or context.request.expected_layout_sha256 != ref.layout_sha256
            or context.profile.layout_top != cell.layout_top
        ):
            raise HierarchyRejected("child_report_revision_mismatch", subject)
        if context.profile.dbu_per_um != trust.technology.dbu_per_um:
            raise HierarchyRejected("child_verification_fingerprint_mismatch", subject)
    if lvs.context.profile.schematic != cell.schematic or required.reference != ref:
        raise HierarchyRejected("child_report_revision_mismatch", subject)
    drc_profile, lvs_profile = drc.context.profile, lvs.context.profile
    fingerprint = verification_fingerprint(
        trust.technology, drc_profile, lvs_profile, required.check_profile_sha256
    )
    if (
        drc_profile.rule_pack_sha256 != lvs_profile.rule_pack_sha256
        or fingerprint != trust.verification_fingerprint_sha256
    ):
        raise HierarchyRejected("child_verification_fingerprint_mismatch", subject)
    pins = (
        *_readback_pins(approval.readback),
        _operation_pin(drc.context.request.operation_id),
        _operation_pin(lvs.context.request.operation_id),
        drc.context.report_sha256,
        lvs.context.report_sha256,
        required.report_sha256,
    )
    if len(set(pins)) != len(pins) or evidence.intersection(pins):
        raise HierarchyRejected("child_checks_not_independent", subject)
    if drc.total_violations != 0 or not lvs.matches or required.violations != 0:
        raise HierarchyRejected("child_verification_failed", subject)
    evidence.update(pins)


def _index(
    catalog: tuple[CellRevision, ...], root: CellDefinition
) -> dict[_RevisionKey, CellRevision]:
    cells: dict[_RevisionKey, CellRevision] = {}
    for revision in catalog:
        binding = revision.reference.binding
        key = _key(binding)
        if binding.workspace_id != root.binding.workspace_id:
            raise HierarchyRejected("workspace_mismatch", binding.revision_id)
        if key in cells or key == _key(root.binding):
            raise HierarchyRejected("duplicate_revision", binding.revision_id)
        cells[key] = revision
    return cells


def _reachable(root: CellDefinition, catalog: dict[_RevisionKey, CellRevision]) -> None:
    visited: set[_RevisionKey] = set()
    active: set[_RevisionKey] = set()

    def visit(cell: CellDefinition) -> None:
        key = _key(cell.binding)
        if key in active:
            raise HierarchyRejected("cyclic_reference", cell.binding.revision_id)
        if key in visited:
            return
        active.add(key)
        for placement in cell.instances:
            ref = placement.child
            child_key = _key(ref.binding)
            if child_key in active:
                raise HierarchyRejected("cyclic_reference", placement.instance_id)
            revision = catalog.get(child_key)
            if revision is None:
                raise HierarchyRejected("missing_child_revision", placement.instance_id)
            if revision.reference != ref:
                raise HierarchyRejected("child_reference_mismatch", placement.instance_id)
            visit(revision.definition)
        active.remove(key)
        visited.add(key)

    visit(root)
    if visited != set(catalog) | {_key(root.binding)}:
        raise HierarchyRejected("unreferenced_child_revision", root.binding.revision_id)


def _check_ports(cell: CellDefinition, technology: LayoutTechnology) -> None:
    grid = technology.manufacturing_grid_dbu
    subject = cell.binding.revision_id
    nets = set(cell.nets)
    layers = {(row.layer, row.purpose) for row in technology.allowed_layer_purposes}
    boxes = (cell.boundary, *(port.bbox_dbu for port in cell.ports))
    if any(point.x % grid or point.y % grid for box in boxes for point in _corners(box)):
        raise HierarchyRejected("off_grid", subject)
    for port in cell.ports:
        if port.net_id not in nets:
            raise HierarchyRejected("undeclared_port_net", port.port_id)
        if (port.layer, port.purpose) not in layers or not _contains(cell.boundary, port.bbox_dbu):
            raise HierarchyRejected("invalid_port_geometry", port.port_id)
    for first, second in combinations(cell.ports, 2):
        if (
            first.net_id != second.net_id
            and first.layer == second.layer
            and _touches(first.bbox_dbu, second.bbox_dbu)
        ):
            raise HierarchyRejected("port_overlap", f"{first.port_id}/{second.port_id}")


def _check_connections(
    row: ChildPlacement, child: CellDefinition, parent_nets: set[str]
) -> set[str]:
    ports = {port.port_id: port for port in child.ports}
    connections = {link.terminal_id: link.net_id for link in row.connections}
    used_nets = set(connections.values())
    if connections.keys() != ports.keys() or not used_nets <= parent_nets:
        raise HierarchyRejected("parent_connection_mismatch", row.instance_id)
    net_mapping: dict[str, str] = {}
    for port_id, net_id in connections.items():
        if net_mapping.setdefault(ports[port_id].net_id, net_id) != net_id:
            raise HierarchyRejected("child_net_split", row.instance_id)
    return used_nets


def _check_cell(
    cell: CellDefinition,
    catalog: dict[_RevisionKey, CellRevision],
    technology: LayoutTechnology,
) -> None:
    _check_ports(cell, technology)
    grid = technology.manufacturing_grid_dbu
    nets = set(cell.nets)
    used: set[str] = set()
    placed = []
    for row in cell.instances:
        child = catalog[_key(row.child.binding)].definition
        if row.orientation not in technology.supported_orientations:
            raise HierarchyRejected("unsupported_orientation", row.instance_id)
        if row.origin_dbu.x % grid or row.origin_dbu.y % grid:
            raise HierarchyRejected("off_grid", row.instance_id)
        used.update(_check_connections(row, child, nets))
        try:
            box = transform_bbox(child.boundary, row.orientation, translation=row.origin_dbu)
        except ValidationError:
            raise HierarchyRejected("coordinate_out_of_range", row.instance_id) from None
        if not _contains(cell.boundary, box):
            raise HierarchyRejected("child_outside_parent", row.instance_id)
        placed.append((row.instance_id, box))
    if cell.instances and used != nets:
        raise HierarchyRejected("unconnected_parent_net", cell.binding.revision_id)
    for (first, a), (second, b) in combinations(placed, 2):
        if _overlaps(a, b):
            raise HierarchyRejected("sibling_overlap", f"{first}/{second}")


def _flatten(
    root: CellDefinition, catalog: dict[_RevisionKey, CellRevision]
) -> tuple[Occurrence, ...]:
    occurrences: list[Occurrence] = []
    # Internal nets are local to an occurrence, even when two cells reuse a
    # name. Follow exposed terminals up to the first enclosing net declaration.
    type Net = tuple[tuple[str, ...], str]
    type Contacts = tuple[tuple[Port, Net], ...]
    root_ports: Contacts = tuple((port, ((), port.net_id)) for port in root.ports)
    placed: list[tuple[LayoutBBox, Contacts]] = [(root.boundary, root_ports)]

    def visit(
        cell: CellDefinition,
        path: tuple[str, ...],
        origin: LayoutPoint,
        orientation: Orientation,
        exposed: dict[str, Net],
    ) -> None:
        for row in cell.instances:
            child = catalog[_key(row.child.binding)].definition
            child_path = (*path, row.instance_id)
            if len(child_path) > MAX_DEPTH or len(occurrences) == MAX_OCCURRENCES:
                raise HierarchyRejected("hierarchy_limit", "/".join(child_path))
            try:
                child_origin = transform_point(row.origin_dbu, orientation, translation=origin)
                child_orientation = compose_orientation(row.orientation, orientation)
                world_boundary = transform_bbox(
                    child.boundary, child_orientation, translation=child_origin
                )
                ports = tuple(
                    port.model_copy(
                        update={
                            "bbox_dbu": transform_bbox(
                                port.bbox_dbu, child_orientation, translation=child_origin
                            ),
                        }
                    )
                    for port in child.ports
                )
            except ValidationError:
                raise HierarchyRejected("coordinate_out_of_range", "/".join(child_path)) from None
            links = {
                link.terminal_id: exposed.get(link.net_id, (path, link.net_id))
                for link in row.connections
            }
            child_nets = {port.net_id: links[port.port_id] for port in ports}
            contacts = tuple((port, child_nets[port.net_id]) for port in ports)
            # Check every earlier branch. Ports are contained in their own cell,
            # so disjoint world boundaries rule out contact cheaply.
            for boundary, others in placed:
                if not _touches(world_boundary, boundary):
                    continue
                for port, net in contacts:
                    if any(
                        net != other_net
                        and port.layer == other.layer
                        and _touches(port.bbox_dbu, other.bbox_dbu)
                        for other, other_net in others
                    ):
                        raise HierarchyRejected(
                            "port_overlap", "/".join((*child_path, port.port_id))
                        )
            placed.append((world_boundary, contacts))
            occurrences.append(
                Occurrence(
                    path=child_path,
                    placement=row,
                    definition_sha256=child.sha256,
                    world_origin_dbu=child_origin,
                    world_orientation=child_orientation,
                    world_boundary=world_boundary,
                    world_ports=ports,
                )
            )
            visit(child, child_path, child_origin, child_orientation, child_nets)

    visit(root, (), LayoutPoint(x=0, y=0), "R0", {})
    return tuple(occurrences)


def _image(
    root: CellDefinition, catalog: dict[_RevisionKey, CellRevision], technology_sha256: str
) -> HierarchyImage:
    return HierarchyImage(
        root=root, technology_sha256=technology_sha256, occurrences=_flatten(root, catalog)
    )


def _matches_image(readback: ReopenRecord, image: HierarchyImage) -> bool:
    return (
        readback.reopened.binding == image.root.binding
        and readback.projection_sha256 == image.sha256
        and all(
            row.placement.child.layout_sha256 != readback.reopened.layout_sha256
            for row in image.occurrences
        )
    )


def assemble_hierarchy(
    root: CellDefinition,
    catalog: tuple[CellRevision, ...],
    approvals: tuple[ChildApproval, ...],
    *,
    trust: HierarchyTrust,
) -> HierarchyPlan:
    """Return a planned image and the evidence pins of its approved child revisions."""
    root, trust = _validated(CellDefinition, root), _validated(HierarchyTrust, trust)
    catalog = _recheck_rows(CellRevision, catalog)
    approvals = _recheck_rows(ChildApproval, approvals)
    if not root.instances:
        raise HierarchyRejected("empty_assembly", root.binding.revision_id)
    cells = _index(catalog, root)
    _reachable(root, cells)
    approval_by_key: dict[_RevisionKey, ChildApproval] = {}
    for approval in approvals:
        binding = approval.readback.reopened.binding
        key = _key(binding)
        if key in approval_by_key:
            raise HierarchyRejected("duplicate_child_approval", binding.revision_id)
        if key not in cells:
            raise HierarchyRejected("unreferenced_child_approval", binding.revision_id)
        approval_by_key[key] = approval
    evidence: set[str] = set()
    for key, revision in cells.items():
        admitted = approval_by_key.get(key)
        if admitted is None:
            raise HierarchyRejected(
                "missing_child_approval", revision.reference.binding.revision_id
            )
        _admit(revision, admitted, trust, evidence)
    for cell in (root, *(item.definition for item in cells.values())):
        _check_cell(cell, cells, trust.technology)
    # Bound the entire expansion before rebuilding any local subtree. A leaf
    # records its definition. An assembly records its complete local image,
    # including the technology and all descendants before parent placement.
    image = _image(root, cells, trust.technology.semantic_sha256)
    for key, revision in cells.items():
        cell = revision.definition
        record = approval_by_key[key].readback
        if cell.instances:
            matches = _matches_image(record, _image(cell, cells, image.technology_sha256))
        else:
            matches = record.projection_sha256 == cell.sha256
        if not matches:
            raise HierarchyRejected("child_readback_mismatch", cell.binding.revision_id)
    return HierarchyPlan(
        image=image,
        verification_fingerprint_sha256=trust.verification_fingerprint_sha256,
        child_approval_sha256s=tuple(approval.sha256 for approval in approvals),
        child_evidence_sha256s=tuple(sorted(evidence)),
    )


def compare_reopened(
    expected: HierarchyPlan,
    observed: HierarchyImage,
    readback: ReopenRecord,
    *,
    trusted_readback_sha256: str,
    trusted_plan_sha256: str,
) -> VerifiedAssembly:
    """Compare independently recorded plan and readback pins with their retained inputs.

    The caller retrieves the plan pin from the approval journal and the readback
    pin from the reviewed save/reopen record, independently of the input objects.
    """
    expected, observed = _validated(HierarchyPlan, expected), _validated(HierarchyImage, observed)
    readback = _validated(ReopenRecord, readback)
    trusted_pin = _DIGEST.validate_python(trusted_readback_sha256, strict=True)
    planned = expected.image
    subject = planned.root.binding.revision_id
    if expected.sha256 != _DIGEST.validate_python(trusted_plan_sha256, strict=True):
        raise HierarchyRejected("untrusted_parent_plan", subject)
    if readback.sha256 != trusted_pin:
        raise HierarchyRejected("untrusted_parent_readback", subject)
    if set(expected.child_evidence_sha256s).intersection(_readback_pins(readback)):
        raise HierarchyRejected("parent_readback_not_independent", subject)
    if not _matches_image(readback, observed):
        raise HierarchyRejected("parent_readback_mismatch", subject)
    if planned.root != observed.root or planned.technology_sha256 != observed.technology_sha256:
        raise HierarchyRejected("reopened_root_mismatch", subject)
    if planned.occurrences != observed.occurrences:
        raise HierarchyRejected("reopened_occurrences_mismatch", subject)
    return VerifiedAssembly(
        revision=readback.reopened,
        plan_sha256=expected.sha256,
        image_sha256=observed.sha256,
        readback_record_sha256=readback.sha256,
    )
