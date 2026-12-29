"""Local checks for one registered drop from a passive plate to the channel.

All coordinates are explicit world DBU. The channel's second layer is directly
below the extra metal. Channel planning and review retain the out-of-plane
metal for isolation checks. No native action or signoff is performed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations
from typing import Annotated

from pydantic import Field

from cadence_mcp_bridge import personal_channels as ch
from cadence_mcp_bridge.layout_models import ZERO_DIGEST, PositiveDBU
from cadence_mcp_bridge.personal_hierarchy import ReopenRecord, _validated
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    VariableModel,
    canonical_digest,
)


class Escape(VariableModel):
    """Plate and pad share a qualified terminal name. Their access points bound the stub."""

    plate: ch.Port
    stub: ch.Wire
    cut_layer: BindingName
    cuts: Annotated[tuple[ch.Box, ...], Field(min_length=1, max_length=16)]
    pad: ch.Port


class Inventory(VariableModel):
    escapes: Annotated[tuple[Escape, ...], Field(min_length=1, max_length=32)]
    obstacles: Annotated[tuple[ch.Obstacle, ...], Field(max_length=64)]

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


class Registration(VariableModel):
    binding: RevisionBinding
    rule_pack_sha256: Digest
    outline: ch.Box
    grid: PositiveDBU
    channels: ch.Registration
    nets: Annotated[tuple[ch.Net, ...], Field(min_length=1, max_length=32)]
    upper: ch.Metal
    cut_layer: BindingName
    via: ch.ViaRule
    max_length: PositiveDBU
    wide_width: PositiveDBU
    wide_count: Annotated[int, Field(ge=2, le=16)]
    wide_spacing: PositiveDBU
    inventory: Inventory

    @property
    def sha256(self) -> str:
        return canonical_digest(self)


@dataclass(frozen=True)
class Contacts:
    """Use the bound channel operations to retain upper-metal isolation.

    The channel engine has no net-selective obstacles. Reject a conflicting
    candidate in full without excluding unrelated nets from both layers.
    """

    _site: Registration
    _pads: tuple[ch.Port, ...]
    obstacles: tuple[ch.Obstacle, ...]
    _upper: tuple[tuple[str, ch.Box], ...]

    @property
    def ports(self) -> tuple[ch.Port, ...]:
        signal = {n.name for n in self._site.nets if n.kind == "signal"}
        _require(all(p.net in signal for p in self._pads), "guarded_channels_required")
        return self._pads

    def _problem(
        self, other_ports: tuple[ch.Port, ...], obstacles: tuple[ch.Obstacle, ...], limit: int
    ) -> ch.Problem:
        nets = tuple(
            ch.Net(n.name, "clock" if n.kind == "control" else n.kind) for n in self._site.nets
        )
        return ch.Problem(
            self._site.outline, nets, self._pads + other_ports, self.obstacles + obstacles, limit
        )

    def _conflict(self, problem: ch.Problem, route: ch.Route) -> tuple[ch.Finding, ...]:
        kinds = {n.name: n.kind for n in problem.nets}
        nets = {p.name: p.net for p in self._pads}
        upper = [("upper/" + name, nets[name], box) for name, box in self._upper]
        shapes = [(p.name, p.net, p.box) for p in problem.ports]
        for i, wire in enumerate(route.wires):
            x, y = wire.start
            u, v = wire.end
            box = ch.Box(min(x, u), min(y, v), max(x, u), max(y, v)).expand(wire.width // 2)
            shapes.append((f"wire:{i}", wire.net, box))
        for i, via in enumerate(route.vias):
            for landing in (via.lower, via.upper):
                if landing is not None:
                    shapes.append((f"via:{i}", landing.net, landing.box))
        spacing = self._site.channels.sensitive_clock_spacing
        for name, net, box in upper:
            for other, other_net, shape in shapes:
                if {kinds[net], kinds[other_net]} == {"sensitive", "clock"} and max(
                    box.gaps(shape)
                ) < spacing:
                    return (ch.Finding("sensitive_clock_spacing", (name, other)),)
            shapes.append((name, net, box))
        return ()

    def plan_channels(
        self,
        other_ports: tuple[ch.Port, ...],
        *,
        obstacles: tuple[ch.Obstacle, ...] = (),
        max_states: int = 5000,
    ) -> ch.Plan:
        problem = self._problem(other_ports, obstacles, max_states)
        result = ch.plan_channels(self._site.channels, problem)
        if result.route is not None:
            conflict = self._conflict(problem, result.route)
            if conflict:
                return ch.Plan(None, "sensitive_clock_spacing", result.states, findings=conflict)
        return result

    def check_channels(
        self,
        observed_route: ch.Route,
        other_ports: tuple[ch.Port, ...],
        *,
        observed_ports: tuple[ch.Port, ...],
        obstacles: tuple[ch.Obstacle, ...] = (),
    ) -> ch.Review:
        problem = self._problem(other_ports, obstacles, 5000)
        result = ch.check_reopened(
            self._site.channels, problem, observed_route, observed_ports=observed_ports
        )
        if not result.ok:
            return result
        return ch.Review(self._conflict(problem, observed_route), result.lengths)


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _name(value: str) -> bool:
    return type(value) is str and bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.#-]{0,95}", value))


def _aligned(grid: int, *values: int) -> bool:
    return all(type(n) is int and n % grid == 0 for n in values)


def _dimensions(box: ch.Box) -> tuple[int, int]:
    return box.x1 - box.x0, box.y1 - box.y0


def _check_box(reg: Registration, box: ch.Box, metal: ch.Metal | None = None) -> None:
    _require(
        type(box) is ch.Box
        and box.valid()
        and reg.outline.contains(box)
        and _aligned(reg.grid, box.x0, box.y0, box.x1, box.y1),
        "invalid_escape_box",
    )
    w, h = _dimensions(box)
    if metal:
        _require(min(w, h) >= metal.width and w * h >= metal.min_area, "escape_width_or_area")


def _clear(a: ch.Box, b: ch.Box, spacing: int) -> bool:
    return max(a.gaps(b)) >= max(1, spacing)


def _registration(site: Registration, pin: str) -> Registration:
    reg = _validated(Registration, site)
    _require(
        type(pin) is str
        and reg.sha256 == pin
        and reg.binding.parent_revision_id is not None
        and ZERO_DIGEST
        not in (
            reg.rule_pack_sha256,
            reg.binding.source_baseline_sha256,
            reg.binding.parent_revision_sha256,
        ),
        "untrusted_escape_registration",
    )
    _check_box(reg, reg.outline)
    channels = reg.channels
    _require(
        type(channels) is ch.Registration
        and type(channels.layers) is tuple
        and len(channels.layers) == 2
        and _aligned(reg.grid, channels.grid)
        and channels.grid > 0,
        "invalid_escape_grid",
    )
    _require(
        all(
            type(n) is ch.Net
            and _name(n.name)
            and n.kind in ("signal", "sensitive", "control", "clock")
            for n in reg.nets
        )
        and len({n.name for n in reg.nets}) == len(reg.nets)
        and type(channels.sensitive_clock_spacing) is int
        and channels.sensitive_clock_spacing >= 0,
        "invalid_escape_net_classes",
    )
    roles = {n.kind for n in reg.nets}
    if "sensitive" in roles and roles.intersection(("control", "clock")):
        _require(channels.sensitive_clock_spacing > 0, "missing_escape_isolation")
    metals = (*channels.layers, reg.upper)
    for m in metals:
        _require(
            type(m) is ch.Metal
            and _name(m.name)
            and m.direction in ("H", "V")
            and _aligned(2 * reg.grid, m.width)
            and m.width > 0
            and all(type(n) is int and n >= 0 for n in (m.min_area, m.spacing, m.obstacle_spacing))
            and m.min_area > 0,
            "invalid_escape_metal",
        )
    _require(
        len({m.name for m in metals} | {reg.cut_layer}) == 4
        and channels.layers[0].direction != channels.layers[1].direction,
        "invalid_escape_layers",
    )
    v = reg.via
    _require(
        type(v) is ch.ViaRule
        and _aligned(2 * reg.grid, v.cut_size)
        and v.cut_size > 0
        and all(
            type(n) is int and n >= 0 for n in (v.spacing, v.lower_enclosure, v.upper_enclosure)
        )
        and reg.wide_spacing >= v.spacing,
        "invalid_escape_via",
    )
    return reg


def _geometry(reg: Registration, e: Escape) -> tuple[ch.Box, int]:
    p, w, q = e.plate, e.stub, e.pad
    lower = reg.channels.layers[1]
    _require(
        type(p) is type(q) is ch.Port
        and type(w) is ch.Wire
        and _name(p.name)
        and p.name == q.name
        and _name(p.net)
        and p.net == w.net == q.net
        and p.layer == w.layer == reg.upper.name
        and q.layer == lower.name
        and e.cut_layer == reg.cut_layer,
        "escape_terminal_or_layer",
    )
    _check_box(reg, p.box, reg.upper)
    _check_box(reg, q.box, lower)
    for point in (p.access, w.start, w.end, q.access):
        _require(
            type(point) is tuple and len(point) == 2 and _aligned(reg.grid, *point),
            "invalid_escape_point",
        )
    _require(
        p.access == w.start
        and q.access == w.end
        and _aligned(reg.channels.grid, *q.access)
        and _aligned(2 * reg.grid, w.width)
        and w.width >= reg.upper.width,
        "escape_access_mismatch",
    )
    x, y = w.start
    u, v = w.end
    _require(
        0 < abs(x - u) + abs(y - v) <= reg.max_length
        and (y == v if reg.upper.direction == "H" else x == u),
        "invalid_escape_stub",
    )
    half = w.width // 2
    stub = ch.Box(min(x, u), min(y, v), max(x, u), max(y, v)).expand(half)
    _check_box(reg, stub, reg.upper)
    _require(
        p.box.contains(ch.Box(x, y, x, y).expand(half))
        and q.box.contains(ch.Box(u, v, u, v).expand(lower.width // 2)),
        "disconnected_escape",
    )
    # The wider conductor at the cut field selects the inclusive count and
    # edge-to-edge spacing threshold. No cuts are synthesized to meet it.
    wide = max(w.width, min(_dimensions(q.box))) >= reg.wide_width
    _require(not wide or len(e.cuts) >= reg.wide_count, "insufficient_escape_cuts")
    via = reg.via
    for cut in e.cuts:
        _check_box(reg, cut)
        _require(
            _dimensions(cut) == (via.cut_size, via.cut_size)
            and stub.contains(cut.expand(via.upper_enclosure))
            and q.box.contains(cut.expand(via.lower_enclosure)),
            "escape_cut_or_enclosure",
        )
    return stub, reg.wide_spacing if wide else via.spacing


def _project(reg: Registration, inventory: Inventory) -> Contacts:
    upper, lower = reg.upper, reg.channels.layers[1]
    upper_shapes: list[tuple[str, ch.Box]] = []
    cuts: list[tuple[ch.Box, int]] = []
    ports = []
    obstacles = []
    for obstacle in inventory.obstacles:
        _require(
            type(obstacle) is ch.Obstacle
            and _name(obstacle.name)
            and obstacle.layer
            in (upper.name, lower.name, reg.channels.layers[0].name, reg.cut_layer),
            "invalid_escape_obstacle",
        )
        _check_box(reg, obstacle.box)
        if obstacle.layer == reg.cut_layer:
            # Preserve a cut keepout in the two-layer channel's vocabulary.
            obstacles.append(ch.Obstacle(obstacle.name, lower.name, obstacle.box))
        elif obstacle.layer != upper.name:
            obstacles.append(obstacle)
    for e in inventory.escapes:
        stub, spacing = _geometry(reg, e)
        upper_shapes.extend(((e.plate.name, e.plate.box), (e.plate.name, stub)))
        cuts.extend((box, spacing) for box in e.cuts)
        ports.append(e.pad)
        # Even without an explicit opposite plate, prevent lower routing
        # and landings underneath the registered upper plate.
        if not any(o.layer == lower.name and o.box.contains(e.plate.box) for o in obstacles):
            obstacles.append(ch.Obstacle("plate/" + e.plate.name, lower.name, e.plate.box))
    _require(
        len({p.name for p in ports}) == len(ports)
        and len({o.name for o in inventory.obstacles}) == len(inventory.obstacles),
        "duplicate_escape_identity",
    )
    _require({p.net for p in ports} <= {n.name for n in reg.nets}, "unregistered_escape_net")
    for (a, first), (b, second) in combinations(upper_shapes, 2):
        _require(a == b or _clear(first, second, upper.spacing), "upper_escape_short_or_spacing")
    for _, shape in upper_shapes:
        _require(
            all(
                _clear(shape, o.box, upper.obstacle_spacing)
                for o in inventory.obstacles
                if o.layer == upper.name
            ),
            "upper_escape_obstacle",
        )
    for a_pad, b_pad in combinations(ports, 2):
        _require(_clear(a_pad.box, b_pad.box, lower.spacing), "lower_escape_short_or_spacing")
    for pad in ports:
        _require(
            all(_clear(pad.box, o.box, lower.obstacle_spacing) for o in obstacles),
            "blocked_escape_landing",
        )
    for (a_cut, sa), (b_cut, sb) in combinations(cuts, 2):
        _require(_clear(a_cut, b_cut, max(sa, sb)), "escape_cut_spacing")
    for obstacle in inventory.obstacles:
        if obstacle.layer == reg.cut_layer:
            _require(
                all(_clear(cut, obstacle.box, gap) for cut, gap in cuts), "escape_cut_obstacle"
            )
    return Contacts(
        reg,
        tuple(sorted(ports, key=lambda p: p.name)),
        tuple(sorted(obstacles, key=lambda o: o.name)),
        tuple(sorted(upper_shapes, key=lambda x: x[0])),
    )


def plan_escape(reg: Registration, *, trusted_registration_sha256: str) -> Contacts:
    """Validate an explicit placement and return the channel inputs."""
    reg = _registration(reg, trusted_registration_sha256)
    return _project(reg, reg.inventory)


def _members(data: Inventory) -> tuple[set[Escape], set[ch.Obstacle]]:
    # Duplicate names and overlapping cuts have already been rejected.
    return (
        {
            e.model_copy(update={"cuts": tuple(sorted(e.cuts, key=lambda b: (b.x0, b.y0)))})
            for e in data.escapes
        },
        set(data.obstacles),
    )


def check_reopened(
    reg: Registration,
    observed: Inventory,
    record: ReopenRecord,
    *,
    trusted_registration_sha256: str,
    trusted_readback_sha256: str,
) -> Contacts:
    """Verify the measured projection, then compare complete inventories by identity."""
    reg = _registration(reg, trusted_registration_sha256)
    record = _validated(ReopenRecord, record)
    observed = _validated(Inventory, observed)
    _require(
        type(trusted_readback_sha256) is str
        and trusted_readback_sha256 == record.sha256
        and record.reopened.binding == reg.binding
        and record.projection_sha256 == observed.sha256,
        "unbound_escape_readback",
    )
    _project(reg, reg.inventory)
    result = _project(reg, observed)
    _require(_members(reg.inventory) == _members(observed), "escape_inventory_changed")
    return result
