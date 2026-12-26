"""Bind a verified, fixed analog placement to the bounded channel router.

These are local comparisons. The caller authenticates enrollment, both captures,
per-device receipts and the approved route digest independently of the records.
No native observation, DRC, LVS or authorization is performed here.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge import personal_analog as analog
from cadence_mcp_bridge import personal_channels as channels
from cadence_mcp_bridge import personal_fingers as fingers
from cadence_mcp_bridge.layout_models import ZERO_DIGEST, LayoutBBox, LayoutPoint
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)


class RoutesRejected(ValueError):
    """Untrusted evidence or unsupported loss of physical information."""


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise RoutesRejected(reason)


class Signal(VariableModel):
    name: BindingName
    kind: Literal["signal", "sensitive", "clock", "control"]


class Contact(VariableModel):
    """One world-space physical site. Only a top-level terminal has no instance."""

    port_id: LogicalId
    instance: BindingName | None
    access_id: LogicalId | None
    pin: analog.PlacedPin
    layer: BindingName
    access: LayoutPoint
    io: Literal["input", "output", "inputOutput"] | None = None

    @model_validator(mode="after")
    def explicit_access(self) -> Self:
        if (self.instance is None) != (self.io is not None):
            raise ValueError("external direction required only for top-level pins")
        if self.instance is None and self.access_id is not None:
            raise ValueError("external terminal cannot be a finger access")
        x0, y0, x1, y1 = analog._edges(self.pin.geometry.pin)
        if not (x0 <= self.access.x <= x1 and y0 <= self.access.y <= y1):
            raise ValueError("access point outside physical pin")
        return self


class Inventory(VariableModel):
    """Registration order is routing priority. Observations may arrive in any order."""

    signals: Annotated[tuple[Signal, ...], Field(min_length=1, max_length=32)]
    contacts: Annotated[tuple[Contact, ...], Field(min_length=2, max_length=64)]
    obstacles: Annotated[tuple[channels.Obstacle, ...], Field(max_length=128)]

    @model_validator(mode="after")
    def unique(self) -> Self:
        names = {s.name for s in self.signals}
        if len(names) != len(self.signals) or names != {c.pin.net for c in self.contacts}:
            raise ValueError("signal inventory mismatch")
        if any(sum(c.pin.net == n for c in self.contacts) < 2 for n in names):
            raise ValueError("signal has fewer than two physical contacts")
        if not any(c.instance is None for c in self.contacts):
            raise ValueError("missing external terminal")
        keys = {(c.instance, c.pin.geometry.name, c.access_id) for c in self.contacts}
        if len(keys) != len(self.contacts) or len({c.port_id for c in self.contacts}) != len(keys):
            raise ValueError("duplicate port or physical association")
        if len({o.name for o in self.obstacles}) != len(self.obstacles):
            raise ValueError("duplicate obstacle")
        return self


class RoutingSite(VariableModel):
    """Explicit, pinned registration. Obstacles are supplied, never inferred from bodies."""

    cell: BindingName
    fixed_revision: LogicalId
    routed_revision: LogicalId
    registry: analog.Registry
    request: analog.PlacementRequest
    finger_registry: fingers.FingerRegistry | None
    devices: Annotated[tuple[fingers.FingersRequest, ...], Field(max_length=64)]
    rules: channels.Registration
    inventory: Inventory
    max_states: Annotated[int, Field(ge=1, le=50_000)]


class FixedReadback(VariableModel):
    """Projection of the saved and independently reopened fixed placement."""

    cell: BindingName
    site_sha256: Digest
    source_revision: LogicalId
    saved_revision: LogicalId
    reopened_revision: LogicalId
    saved_layout_sha256: Digest
    reopened_layout_sha256: Digest
    save_receipt_sha256: Digest
    reopen_receipt_sha256: Digest
    reopen_previous_receipt_sha256: Digest
    outline: LayoutBBox
    placements: Annotated[tuple[analog.Placement, ...], Field(min_length=1, max_length=128)]
    devices: Annotated[tuple[fingers.FingersReadback, ...], Field(max_length=64)]
    inventory: Inventory

    @model_validator(mode="after")
    def linked(self) -> Self:
        if (
            self.saved_revision != self.reopened_revision
            or self.saved_layout_sha256 != self.reopened_layout_sha256
            or self.save_receipt_sha256 != self.reopen_previous_receipt_sha256
            or self.save_receipt_sha256 == self.reopen_receipt_sha256
            or ZERO_DIGEST
            in (self.saved_layout_sha256, self.save_receipt_sha256, self.reopen_receipt_sha256)
        ):
            raise ValueError("unlinked save and reopen")
        return self


class RoutedReadback(FixedReadback):
    """A separate child revision. Never use a planned channel image as observation."""

    fixed_sha256: Digest
    save_previous_receipt_sha256: Digest
    route: channels.Route


class Trust(VariableModel):
    """Pins sourced from an independent, authenticated journal, never from the capture."""

    site_sha256: Digest
    readback_sha256: Digest
    devices: Annotated[tuple[tuple[BindingName, Digest], ...], Field(max_length=64)]


type _AccessKey = tuple[str, str, str | None]


def _physical(
    site: RoutingSite, record: FixedReadback, trust: Trust
) -> dict[_AccessKey, analog.PlacedPin]:
    report = analog.check_analog(site.registry, site.request, record.placements)
    _require(report.passed, "invalid_analog_placement")
    mos = {v.key for v in site.registry.variants if v.kind == "mos"}
    rows = {row.source.name: row for row in record.placements if row.source.variant in mos}
    pins: dict[_AccessKey, analog.PlacedPin] = {
        (row.source.name, p.geometry.name, None): p
        for row in record.placements
        if row.source.variant not in mos
        for p in row.pins
    }
    inputs = {d.source.name: d for d in site.devices}
    actual = {d.placement.source.name: d for d in record.devices}
    digests = dict(trust.devices)
    _require(
        len(rows) == len(site.devices) == len(record.devices) == len(trust.devices)
        and rows.keys() == inputs.keys() == actual.keys() == digests.keys(),
        "finger_inventory_mismatch",
    )
    if not rows:
        return pins
    registry = site.finger_registry
    if registry is None or registry.grid_dbu != site.registry.grid_dbu:
        raise RoutesRejected("missing_or_incompatible_finger_registry")
    for name, row in rows.items():
        request = inputs[name]
        _require(
            request.source_revision == record.source_revision
            and request.placement_revision == site.fixed_revision
            and request.source == row.source
            and request.pose == row.pose
            and request.outline == record.outline
            and request.expected_boundary == row.boundary
            and request.expected_pins is not None
            and {p.geometry.name: p for p in request.expected_pins}
            == {p.geometry.name: p for p in row.pins},
            "unbound_finger_request",
        )
        observed = actual[name]
        _require(
            observed.saved_revision == record.saved_revision
            and observed.saved_layout_sha256 == record.saved_layout_sha256
            and observed.save_receipt_sha256 == record.save_receipt_sha256
            and observed.reopen_receipt_sha256 == record.reopen_receipt_sha256,
            "mixed_finger_capture",
        )
        target = request.model_copy(update={"placement_revision": record.saved_revision})
        result = fingers.check_fingers(
            registry, target, observed, trusted_readback_sha256=digests[name]
        )
        _require(result.readback_verified, "invalid_finger_placement")
        # Every unit-to-access association was checked above. Emit a shared
        # physical site once, scoped to its owning instance.
        for unit in observed.placement.units:
            for access in unit.accesses:
                key = (name, access.geometry.name, access.access_id)
                pin = analog.PlacedPin(geometry=access.geometry, net=access.net)
                _require(pins.setdefault(key, pin) == pin, "inconsistent_shared_access")
    return pins


def _box(rect: LayoutBBox) -> channels.Box:
    return channels.Box(*analog._edges(rect))


def _problem(
    site: RoutingSite, record: FixedReadback, trust: Trust, *, routed: bool
) -> channels.Problem:
    trust = analog._validated(Trust, trust)
    _require(
        canonical_digest(site) == trust.site_sha256 == record.site_sha256
        and canonical_digest(record) == trust.readback_sha256,
        "untrusted_capture",
    )
    _require(
        site.cell == record.cell
        and site.fixed_revision != site.routed_revision
        and record.saved_revision == (site.routed_revision if routed else site.fixed_revision)
        and record.source_revision == site.request.source_revision
        and record.outline == site.request.outline,
        "routing_identity_mismatch",
    )
    enrolled, seen = site.inventory, record.inventory
    _require(
        {c.port_id: c for c in seen.contacts} == {c.port_id: c for c in enrolled.contacts}
        and {s.name: s.kind for s in seen.signals} == {s.name: s.kind for s in enrolled.signals}
        and {o.name: o for o in seen.obstacles} == {o.name: o for o in enrolled.obstacles},
        "fixed_inventory_changed",
    )
    pins = _physical(site, record, trust)
    observed = {
        (c.instance, c.pin.geometry.name, c.access_id): c.pin
        for c in seen.contacts
        if c.instance is not None
    }
    _require(observed == pins, "physical_contacts_mismatch")
    layers = {layer.name for layer in site.rules.layers}
    grid = site.registry.grid_dbu
    pitch = site.rules.grid
    _require(type(pitch) is int and pitch > 0 and pitch % grid == 0, "incompatible_route_grid")
    outline = _box(record.outline)
    for obstacle in seen.obstacles:
        b = obstacle.box
        _require(
            obstacle.layer in layers
            and b.valid()
            and outline.contains(b)
            and all(v % grid == 0 for v in (b.x0, b.y0, b.x1, b.y1)),
            "invalid_obstacle",
        )
    ports = []
    contacts = {c.port_id: c for c in seen.contacts}
    for item in enrolled.contacts:
        measured = contacts[item.port_id]
        physical = measured.pin.geometry
        at = (measured.access.x, measured.access.y)
        _require(
            measured.layer in layers
            and analog._contains(record.outline, physical.boundary)
            and all(v % pitch == 0 for v in at)
            and all(
                v % grid == 0
                for rect in (physical.pin, physical.boundary)
                for v in analog._edges(rect)
            ),
            "invalid_registered_contact",
        )
        ports.append(
            channels.Port(
                measured.port_id, measured.pin.net, measured.layer, _box(physical.pin), at
            )
        )
    # The router uses "clock" for the isolation rule applying to both kinds
    # of switching control. Retain their distinct enrolled kinds above.
    nets = tuple(
        channels.Net(n.name, "clock" if n.kind == "control" else n.kind) for n in enrolled.signals
    )
    if {"sensitive", "clock"} <= {net.kind for net in nets}:
        spacing = site.rules.sensitive_clock_spacing
        _require(type(spacing) is int and spacing > 0, "missing_control_isolation")
    return channels.Problem(outline, nets, tuple(ports), enrolled.obstacles, site.max_states)


def channel_problem(site: RoutingSite, fixed: FixedReadback, *, trust: Trust) -> channels.Problem:
    """Verify and translate all physical contacts in registered routing order."""
    return _problem(
        analog._validated(RoutingSite, site),
        analog._validated(FixedReadback, fixed),
        trust,
        routed=False,
    )


def _on_grid(route: channels.Route, grid: int) -> bool:
    # A legal centerline grid alone does not place both metal edges or
    # the generated via landing corners on the physical placement grid.
    return all(
        wire.width % (2 * grid) == 0 and all(v % grid == 0 for v in (*wire.start, *wire.end))
        for wire in route.wires
    ) and all(
        v % grid == 0
        for via in route.vias
        for box in (via.cut, *(pad.box for pad in (via.lower, via.upper) if pad is not None))
        for v in (box.x0, box.y0, box.x1, box.y1)
    )


def plan_analog_routes(site: RoutingSite, fixed: FixedReadback, *, trust: Trust) -> channels.Plan:
    """Plan from the fixed readback only. An unroutable problem returns no partial route."""
    plan = channels.plan_channels(site.rules, channel_problem(site, fixed, trust=trust))
    if plan.route is not None and not _on_grid(plan.route, site.registry.grid_dbu):
        return channels.Plan(None, "physical_grid", plan.states)
    return plan


def route_sha256(route: channels.Route) -> str:
    """Ignore enumeration and wire traversal order, retaining every physical record."""
    if (
        type(route) is not channels.Route
        or type(route.wires) is not tuple
        or type(route.vias) is not tuple
        or len(route.wires) + len(route.vias) > 1024
        or any(type(w) is not channels.Wire for w in route.wires)
        or any(type(v) is not channels.Via for v in route.vias)
    ):
        raise RoutesRejected("invalid_route")
    wires = []
    for wire in route.wires:
        if any(
            type(point) is not tuple or len(point) != 2 or any(type(n) is not int for n in point)
            for point in (wire.start, wire.end)
        ):
            raise RoutesRejected("invalid_route")
        if wire.end < wire.start:
            wire = replace(wire, start=wire.end, end=wire.start)
        wires.append(json.dumps(asdict(wire), sort_keys=True, allow_nan=False))
    rows = [
        sorted(wires),
        sorted(json.dumps(asdict(v), sort_keys=True, allow_nan=False) for v in route.vias),
    ]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode("ascii")).hexdigest()


def check_analog_routes(
    site: RoutingSite,
    fixed: FixedReadback,
    reopened: RoutedReadback,
    *,
    fixed_trust: Trust,
    reopened_trust: Trust,
    planned_route_sha256: str,
) -> channels.Review:
    """Check the child capture without calling the planner or substituting expected ports."""
    site = analog._validated(RoutingSite, site)
    fixed = analog._validated(FixedReadback, fixed)
    reopened = analog._validated(RoutedReadback, reopened)
    expected = _problem(site, fixed, fixed_trust, routed=False)
    actual = _problem(site, reopened, reopened_trust, routed=True)
    _require(
        reopened.fixed_sha256 == fixed_trust.readback_sha256
        and reopened.save_previous_receipt_sha256 == fixed.reopen_receipt_sha256
        and not {fixed.save_receipt_sha256, fixed.reopen_receipt_sha256}
        & {reopened.save_receipt_sha256, reopened.reopen_receipt_sha256}
        and fixed.saved_layout_sha256 != reopened.saved_layout_sha256,
        "unlinked_routing_revision",
    )
    review = channels.check_reopened(
        site.rules, expected, reopened.route, observed_ports=actual.ports
    )
    findings = list(review.findings)
    if review.ok and not _on_grid(reopened.route, site.registry.grid_dbu):
        findings.append(channels.Finding("physical_grid", ()))
    if (
        type(planned_route_sha256) is not str
        or route_sha256(reopened.route) != planned_route_sha256
    ):
        findings.append(channels.Finding("route_mismatch", ()))
    return channels.Review(tuple(findings), review.lengths)
