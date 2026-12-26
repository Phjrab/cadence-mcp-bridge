"""Bind direct block terminals to the offline two-layer channel router.

The plan, save/reopen evidence and registration pins come from independent
trusted records. The registration contains local coordinates, while the channel
problem uses measured world geometry. The returned plans and reviews do not
attest to a tool run, approve a revision or establish DRC or LVS status.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Annotated, Literal

from pydantic import Field

from cadence_mcp_bridge import personal_channels as ch
from cadence_mcp_bridge import personal_hierarchy as hierarchy
from cadence_mcp_bridge.layout_models import (
    LayerPurpose,
    LayoutBBox,
    LayoutPoint,
    LayoutTechnology,
    Orientation,
)
from cadence_mcp_bridge.layout_transforms import transform_bbox, transform_point
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest


class NetClass(VariableModel):
    net_id: LogicalId
    role: Literal["signal", "sensitive", "clock", "control"]


class TerminalAccess(LayerPurpose):
    """A null instance names a top port. All other names are direct child IDs."""

    instance_id: LogicalId | None
    port_id: LogicalId
    local_net_id: LogicalId
    root_net_id: LogicalId
    local_bbox_dbu: LayoutBBox
    local_access_dbu: LayoutPoint


class BlockRegistration(VariableModel):
    """Reviewed pin access, net priority and fixed channel rules for one plan."""

    plan_sha256: Digest
    technology: LayoutTechnology
    channels: ch.Registration
    nets: Annotated[tuple[NetClass, ...], Field(min_length=1, max_length=32)]
    terminals: Annotated[tuple[TerminalAccess, ...], Field(min_length=2, max_length=64)]
    max_states: Annotated[int, Field(ge=1, le=50_000)] = 5_000

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class BlockRoutingPlan(VariableModel):
    """Candidate for an independent journal pin before writing the new revision."""

    hierarchy_plan_sha256: Digest
    hierarchy_readback_sha256: Digest
    registration_sha256: Digest
    target: RevisionBinding
    ports: Annotated[tuple[ch.Port, ...], Field(min_length=2, max_length=64)]
    route: ch.Route

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class BlockRoutingImage(VariableModel):
    """Complete post-route capture, including the remeasured hierarchy and terminals."""

    routing_plan_sha256: Digest
    assembly: hierarchy.HierarchyImage
    ports: Annotated[tuple[ch.Port, ...], Field(min_length=2, max_length=64)]
    route: ch.Route

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class BlockRoutingReadback(VariableModel):
    """The routed save follows the fixed reopen.

    Retain the native hierarchy record with its own projection digest. The outer
    record also binds the route and measured ports to that exact save/reopen.
    """

    save_previous_receipt_sha256: Digest
    routing_image_sha256: Digest
    hierarchy_readback: hierarchy.ReopenRecord

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class VerifiedBlockRouting(VariableModel):
    """A local match against three external pins. This carries no signoff authority."""

    revision: hierarchy.CellRef
    routing_plan_sha256: Digest
    routing_image_sha256: Digest
    routing_readback_sha256: Digest


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _box(bbox: LayoutBBox) -> ch.Box:
    a, b = bbox.lower_left, bbox.upper_right
    return ch.Box(a.x, a.y, b.x, b.y)


def _rules(reg: BlockRegistration) -> dict[str, ch.Metal]:
    technology, channels = reg.technology, reg.channels
    grid = technology.manufacturing_grid_dbu
    _require(
        type(channels) is ch.Registration
        and type(channels.grid) is int
        and channels.grid > 0
        and channels.grid % grid == 0
        and type(channels.sensitive_clock_spacing) is int
        and channels.sensitive_clock_spacing >= 0
        and type(channels.layers) is tuple
        and len(channels.layers) == 2
        and all(
            type(layer) is ch.Metal and type(layer.name) is str and type(layer.direction) is str
            for layer in channels.layers
        )
        and type(channels.via) is ch.ViaRule,
        "unsupported_channel_registration",
    )
    layers = {m.name: m for m in channels.layers}
    _require(
        len(layers) == 2
        and {layer.direction for layer in channels.layers} == {"H", "V"}
        and set(layers) <= {p.layer for p in technology.allowed_layer_purposes},
        "unbound_channel_layer",
    )
    for metal in layers.values():
        _require(
            type(metal.width) is int
            and metal.width > 0
            and metal.width % (2 * grid) == 0
            and type(metal.obstacle_spacing) is int
            and metal.obstacle_spacing >= 0,
            "invalid_access_rule",
        )
    via = channels.via
    _require(
        type(via.cut_size) is int
        and via.cut_size > 0
        and via.cut_size % (2 * grid) == 0
        and all(
            type(n) is int and n >= 0 and n % grid == 0
            for n in (via.lower_enclosure, via.upper_enclosure)
        ),
        "invalid_channel_via",
    )
    return layers


def _port(
    access: TerminalAccess,
    measured: hierarchy.Port,
    net: str,
    instance: hierarchy.Occurrence | None,
    metal: ch.Metal,
    grid: int,
) -> ch.Port:
    orient: Orientation = instance.world_orientation if instance else "R0"
    origin = instance.world_origin_dbu if instance else LayoutPoint(x=0, y=0)
    bounds = transform_bbox(access.local_bbox_dbu, orient, translation=origin)
    point = transform_point(access.local_access_dbu, orient, translation=origin)
    _require(
        access.root_net_id == net
        and access.local_net_id == measured.net_id
        and access.layer == measured.layer
        and access.purpose == measured.purpose
        and bounds == measured.bbox_dbu,
        "unbound_terminal",
    )
    box = _box(measured.bbox_dbu)
    x, y = point.x, point.y
    half = metal.width // 2
    _require(
        x % grid == y % grid == 0 and box.contains(ch.Box(x - half, y - half, x + half, y + half)),
        "invalid_terminal_access",
    )
    # Logical IDs cannot contain '/', so top and instance names cannot collide.
    prefix = "top" if instance is None else "child/" + instance.placement.instance_id
    return ch.Port(f"{prefix}/{measured.port_id}", net, measured.layer, box, (x, y))


def _subtract(box: ch.Box, window: ch.Box) -> list[ch.Box]:
    """A disjoint rectangle cover of the block minus one reviewed opening."""
    x0, y0 = max(box.x0, window.x0), max(box.y0, window.y0)
    x1, y1 = min(box.x1, window.x1), min(box.y1, window.y1)
    if x0 >= x1 or y0 >= y1:
        return [box]
    pieces = (
        ch.Box(box.x0, box.y0, x0, box.y1),
        ch.Box(x1, box.y0, box.x1, box.y1),
        ch.Box(x0, box.y0, x1, y0),
        ch.Box(x0, y1, x1, box.y1),
    )
    return [piece for piece in pieces if piece.valid()]


def _obstacles(
    instance: str, bounds: ch.Box, metal: ch.Metal, ports: list[ch.Port]
) -> list[ch.Obstacle]:
    # The router applies clearance to both wires and fixed ports. Open only
    # that clearance around the measured edge pad on its own routing layer.
    # No clearance window may join two sides or another access window.
    blocked = [bounds]
    windows: list[ch.Box] = []
    for port in ports:
        if port.layer != metal.name:
            continue
        pin = port.box
        window = pin.expand(max(1, metal.obstacle_spacing))
        sides = (
            window.x0 <= bounds.x0,
            window.x1 >= bounds.x1,
            window.y0 <= bounds.y0,
            window.y1 >= bounds.y1,
        )
        edge = (
            pin.x0 == bounds.x0 or pin.x1 == bounds.x1
            if metal.direction == "H"
            else pin.y0 == bounds.y0 or pin.y1 == bounds.y1
        )
        _require(bounds.contains(pin) and edge and sum(sides) == 1, "unsupported_block_access")
        _require(all(max(window.gaps(other)) > 0 for other in windows), "overlapping_access")
        windows.append(window)
        blocked = [piece for box in blocked for piece in _subtract(box, window)]
        _require(0 < len(blocked) <= 128, "unsupported_block_obstacles")
    return [
        ch.Obstacle(f"block/{instance}/{metal.name}/{index}", metal.name, box)
        for index, box in enumerate(blocked)
    ]


def _problem(reg: BlockRegistration, image: hierarchy.HierarchyImage) -> ch.Problem:
    layers = _rules(reg)
    root = image.root
    direct = {row.path[0]: row for row in image.occurrences if len(row.path) == 1}
    _require(
        bool(direct)
        and {key: row.placement for key, row in direct.items()}
        == {inst.instance_id: inst for inst in root.instances},
        "invalid_direct_inventory",
    )
    kinds = {n.net_id: "clock" if n.role == "control" else n.role for n in reg.nets}
    _require(len(kinds) == len(reg.nets) and set(kinds) == set(root.nets), "invalid_net_classes")
    if {"sensitive", "clock"} <= set(kinds.values()):
        _require(reg.channels.sensitive_clock_spacing > 0, "missing_control_isolation")
    accesses = {(a.instance_id, a.port_id): a for a in reg.terminals}
    _require(len(accesses) == len(reg.terminals), "duplicate_terminal")
    ports: list[ch.Port] = []
    obstacles: list[ch.Obstacle] = []
    outline = _box(root.boundary)
    blocks = [_box(row.world_boundary) for row in direct.values()]
    _require(
        all(outline.contains(b) for b in blocks)
        and all(max(a.gaps(b)) >= 0 for a, b in combinations(blocks, 2)),
        "invalid_block_footprints",
    )

    def contact(
        measured: hierarchy.Port, net: str, occurrence: hierarchy.Occurrence | None
    ) -> ch.Port:
        key = occurrence.placement.instance_id if occurrence else None
        access = accesses.pop((key, measured.port_id), None)
        if access is None or measured.layer not in layers or net not in kinds:
            raise ValueError("missing_terminal_binding")
        return _port(access, measured, net, occurrence, layers[measured.layer], reg.channels.grid)

    for terminal in root.ports:
        top = contact(terminal, terminal.net_id, None)
        _require(all(max(top.box.gaps(b)) > 0 for b in blocks), "top_port_on_block")
        ports.append(top)
    for instance, row in sorted(direct.items()):
        links = {link.terminal_id: link.net_id for link in row.placement.connections}
        _require(set(links) == {p.port_id for p in row.world_ports}, "missing_child_terminal")
        pads = [contact(p, links[p.port_id], row) for p in row.world_ports]
        ports.extend(pads)
        for metal in reg.channels.layers:
            obstacles.extend(_obstacles(instance, _box(row.world_boundary), metal, pads))
            _require(len(obstacles) <= 128, "unsupported_block_obstacles")
    _require(not accesses, "unexpected_terminal_binding")
    _require(all(sum(p.net == net for p in ports) >= 2 for net in kinds), "unroutable_net")
    for a, b in combinations(ports, 2):
        gap = max(a.box.gaps(b.box))
        if a.layer == b.layer:
            _require(gap > 0, "overlapping_terminals")
        if {kinds[a.net], kinds[b.net]} == {"sensitive", "clock"}:
            _require(gap >= reg.channels.sensitive_clock_spacing, "control_isolation")
    nets = tuple(ch.Net(net, kind) for net, kind in kinds.items())
    return ch.Problem(outline, nets, tuple(ports), tuple(obstacles), reg.max_states)


def _access_findings(
    problem: ch.Problem, route: ch.Route, manufacturing_grid: int
) -> tuple[ch.Finding, ...]:
    """An edge contact alone does not establish arrival at a registered point."""
    findings = []
    for port in problem.ports:
        x, y = port.access
        on_wire = any(
            wire.net == port.net
            and wire.layer == port.layer
            and min(wire.start[0], wire.end[0]) <= x <= max(wire.start[0], wire.end[0])
            and min(wire.start[1], wire.end[1]) <= y <= max(wire.start[1], wire.end[1])
            for wire in route.wires
        )
        if not on_wire and not any(v.net == port.net and v.at == port.access for v in route.vias):
            findings.append(ch.Finding("registered_access_unreached", (port.name,)))
    # Registered widths, cut size and center coordinates already enforce the
    # manufacturing grid. Actual via landings may be larger than the minimum.
    for index, via in enumerate(route.vias):
        for landing in (via.lower, via.upper):
            if landing is None:
                continue
            b = landing.box
            if any(n % manufacturing_grid for n in (b.x0, b.y0, b.x1, b.y1)):
                findings.append(ch.Finding("off_grid_landing", (f"via:{index}",)))
                break
    return tuple(findings)


def _review(
    reg: BlockRegistration, problem: ch.Problem, route: ch.Route, ports: tuple[ch.Port, ...]
) -> ch.Review:
    review = ch.check_reopened(reg.channels, problem, route, observed_ports=ports)
    if not review.ok:
        return review
    issues = _access_findings(problem, route, reg.technology.manufacturing_grid_dbu)
    return ch.Review(issues, review.lengths)


def _plan(reg: BlockRegistration, problem: ch.Problem) -> ch.Plan:
    plan = ch.plan_channels(reg.channels, problem)
    if plan.route is not None:
        issues = _access_findings(problem, plan.route, reg.technology.manufacturing_grid_dbu)
        if issues:
            return ch.Plan(None, "invalid_block_geometry", plan.states, findings=issues)
    return plan


def _conductors(route: ch.Route) -> Counter[ch.Wire | ch.Via]:
    # Compare only after the geometry checks. Preserve segmentation, multiplicity
    # and actual cut and landing geometry even if the connected metal is identical.
    records: Counter[ch.Wire | ch.Via] = Counter()
    for wire in route.wires:
        if wire.end < wire.start:
            wire = replace(wire, start=wire.end, end=wire.start)
        records[wire] += 1
    records.update(route.vias)
    return records


def _target(fixed: hierarchy.CellRef, revision_id: str) -> RevisionBinding:
    parent = fixed.binding
    _require(revision_id not in (parent.revision_id, parent.parent_revision_id), "reused_revision")
    return RevisionBinding(
        workspace_id=parent.workspace_id,
        design_id=parent.design_id,
        revision_id=revision_id,
        parent_revision_id=parent.revision_id,
        parent_revision_sha256=fixed.layout_sha256,
        source_baseline_sha256=parent.source_baseline_sha256,
    )


@dataclass(frozen=True, kw_only=True)
class BlockRoutes:
    """No cached approval. Revalidate both hierarchy pins and the rules at each use."""

    plan: hierarchy.HierarchyPlan
    observed: hierarchy.HierarchyImage
    readback: hierarchy.ReopenRecord
    registration: BlockRegistration
    trusted_plan_sha256: str
    trusted_readback_sha256: str
    trusted_registration_sha256: str

    def _bind(self) -> tuple[BlockRegistration, ch.Problem]:
        # Route in the canonical measured order authenticated by the receipt.
        observed = hierarchy._validated(hierarchy.HierarchyImage, self.observed)
        assembly = hierarchy.compare_reopened(
            self.plan,
            observed,
            self.readback,
            trusted_plan_sha256=self.trusted_plan_sha256,
            trusted_readback_sha256=self.trusted_readback_sha256,
        )
        reg = hierarchy._validated(BlockRegistration, self.registration)
        _require(
            type(self.trusted_registration_sha256) is str
            and reg.sha256 == self.trusted_registration_sha256
            and reg.plan_sha256 == assembly.plan_sha256
            and reg.technology.semantic_sha256 == observed.technology_sha256,
            "untrusted_block_registration",
        )
        return reg, _problem(reg, observed)

    def problem(self) -> ch.Problem:
        return self._bind()[1]

    def plan_channels(self) -> ch.Plan:
        return _plan(*self._bind())

    def check_reopened(
        self, observed: ch.Route, *, observed_ports: tuple[ch.Port, ...]
    ) -> ch.Review:
        """Review electrical geometry and ports only. Use check_approved for plan equality."""
        reg, problem = self._bind()
        return _review(reg, problem, observed, observed_ports)

    def approval_plan(self, *, revision_id: str) -> BlockRoutingPlan:
        """Bind a candidate to a child of the fixed layout. The caller reserves the new ID."""
        reg, problem = self._bind()
        fixed = hierarchy._validated(hierarchy.ReopenRecord, self.readback)
        target = _target(fixed.reopened, revision_id)
        plan = _plan(reg, problem)
        if plan.route is None:
            raise ValueError(plan.reason)
        return BlockRoutingPlan(
            hierarchy_plan_sha256=reg.plan_sha256,
            hierarchy_readback_sha256=fixed.sha256,
            registration_sha256=reg.sha256,
            target=target,
            ports=problem.ports,
            route=plan.route,
        )

    def check_approved(
        self,
        plan: BlockRoutingPlan,
        measured: BlockRoutingImage,
        receipt: BlockRoutingReadback,
        *,
        trusted_routing_plan_sha256: str,
        trusted_routing_image_sha256: str,
        trusted_routing_readback_sha256: str,
    ) -> VerifiedBlockRouting:
        """Match the independent post-route capture without rerunning the planner.

        The caller obtains the three pins from the approval journal, measurement
        and save/reopen evidence independently of these inputs. Never derive the
        trusted pins from an untrusted submission. A mismatch raises ValueError.
        """
        reg, problem = self._bind()
        fixed = hierarchy._validated(hierarchy.ReopenRecord, self.readback)
        assembly = hierarchy._validated(hierarchy.HierarchyImage, self.observed)
        plan = hierarchy._validated(BlockRoutingPlan, plan)
        measured = hierarchy._validated(BlockRoutingImage, measured)
        receipt = hierarchy._validated(BlockRoutingReadback, receipt)
        _require(
            type(trusted_routing_plan_sha256) is str
            and type(trusted_routing_image_sha256) is str
            and type(trusted_routing_readback_sha256) is str
            and plan.sha256 == trusted_routing_plan_sha256
            and measured.sha256 == trusted_routing_image_sha256
            and receipt.sha256 == trusted_routing_readback_sha256,
            "untrusted_routing_evidence",
        )
        _require(
            plan.hierarchy_plan_sha256 == reg.plan_sha256
            and plan.hierarchy_readback_sha256 == fixed.sha256
            and plan.registration_sha256 == reg.sha256
            and plan.target == _target(fixed.reopened, plan.target.revision_id)
            and plan.ports == problem.ports
            and measured.routing_plan_sha256 == trusted_routing_plan_sha256,
            "unbound_routing_plan",
        )
        # All children, the fixed assembly and this new revision retain separate
        # save/reopen identities, including the operation IDs in the hierarchy.
        previous = set(self.plan.child_evidence_sha256s) | set(hierarchy._readback_pins(fixed))
        layouts = {row.placement.child.layout_sha256 for row in assembly.occurrences}
        layouts.add(fixed.reopened.layout_sha256)
        readback = receipt.hierarchy_readback
        _require(
            receipt.save_previous_receipt_sha256 == fixed.reopen_receipt_sha256
            and not previous.intersection(hierarchy._readback_pins(readback))
            and readback.reopened.binding == plan.target
            and readback.reopened.layout_sha256 not in layouts
            and readback.projection_sha256 == measured.assembly.sha256
            and receipt.routing_image_sha256 == trusted_routing_image_sha256,
            "unbound_routing_readback",
        )
        expected_root = assembly.root.model_copy(update={"binding": plan.target})
        _require(
            measured.assembly == assembly.model_copy(update={"root": expected_root}),
            "routed_hierarchy_mismatch",
        )
        _require(_review(reg, problem, plan.route, plan.ports).ok, "invalid_routing_plan")
        _require(
            _review(reg, problem, measured.route, measured.ports).ok,
            "invalid_routing_observation",
        )
        _require(_conductors(plan.route) == _conductors(measured.route), "route_mismatch")
        return VerifiedBlockRouting(
            revision=readback.reopened,
            routing_plan_sha256=trusted_routing_plan_sha256,
            routing_image_sha256=trusted_routing_image_sha256,
            routing_readback_sha256=trusted_routing_readback_sha256,
        )
