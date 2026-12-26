"""Offline wiring of a registered unit array to explicit external contacts.

Both registrations use the same coordinate system. Only declared obstacles block
routing. The caller supplies independently trusted hashes and measured records.
This module neither opens a design nor establishes the origin of those records.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, replace
from typing import Literal

from cadence_mcp_bridge import personal_array as array
from cadence_mcp_bridge import personal_channels as channel


def _sha(data: object) -> str:
    raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _pins(*values: str) -> None:
    for value in values:
        if type(value) is not str or value == "0" * 64 or not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError("missing_or_invalid_fingerprint")


@dataclass(frozen=True)
class _Pinned:
    @property
    def sha256(self) -> str:
        return _sha(asdict(self))


@dataclass(frozen=True)
class Contact:
    unit: str
    terminal: str
    polarity: Literal["positive", "negative"]
    port: channel.Port


@dataclass(frozen=True)
class Signal:
    """Control nets require the same sensitive-net clearance as clocks."""

    name: str
    role: Literal["signal", "sensitive", "control", "clock"]


@dataclass(frozen=True)
class Registration(_Pinned):
    source_sha256: str
    rule_pack_sha256: str
    array_rules: array.Registration
    request: array.ArrayRequest
    channel_rules: channel.Registration
    outline: channel.Box
    positive_terminal: str
    negative_terminal: str
    contacts: tuple[Contact, ...]
    external_ports: tuple[channel.Port, ...]
    signals: tuple[Signal, ...]
    obstacles: tuple[channel.Obstacle, ...]
    max_states: int


@dataclass(frozen=True)
class Plan(_Pinned):
    registration_sha256: str
    units: tuple[array.Unit, ...]
    route: channel.Route
    states: int


@dataclass(frozen=True)
class Readback(_Pinned):
    plan_sha256: str
    saved_layout_sha256: str
    reopened_layout_sha256: str
    save_receipt_sha256: str
    reopen_receipt_sha256: str
    units: tuple[array.Unit, ...]
    contacts: tuple[Contact, ...]
    external_ports: tuple[channel.Port, ...]
    signals: tuple[Signal, ...]
    obstacles: tuple[channel.Obstacle, ...]
    route: channel.Route


@dataclass(frozen=True)
class Review:
    array_review: array.Review
    channel_review: channel.Review
    bindings_match: bool
    route_matches: bool

    @property
    def ok(self) -> bool:
        return (
            self.array_review.passed
            and self.channel_review.ok
            and self.bindings_match
            and self.route_matches
        )


def _ports(data: Registration | Readback) -> tuple[channel.Port, ...]:
    if (
        any(
            type(rows) is not tuple
            for rows in (data.contacts, data.external_ports, data.signals, data.obstacles)
        )
        or len(data.contacts) + len(data.external_ports) > 64
        or len(data.signals) > 32
        or len(data.obstacles) > 128
        or any(type(c) is not Contact or type(c.port) is not channel.Port for c in data.contacts)
        or any(type(p) is not channel.Port for p in data.external_ports)
        or any(type(s) is not Signal for s in data.signals)
        or any(type(b) is not channel.Obstacle for b in data.obstacles)
    ):
        raise ValueError("unsupported_inventory")
    ports = tuple(c.port for c in data.contacts) + data.external_ports
    if (
        any(type(c.unit) is not str or type(c.terminal) is not str for c in data.contacts)
        or any(type(s.name) is not str for s in data.signals)
        or any(
            type(p.box) is not channel.Box
            or not p.box.valid()
            or type(p.layer) is not str
            or type(p.net) is not str
            or type(p.access) is not tuple
            or len(p.access) != 2
            or any(type(x) is not int for x in p.access)
            for p in ports
        )
    ):
        raise ValueError("invalid_physical_contact")
    return ports


def _problem(reg: Registration, units: tuple[array.Unit, ...]) -> channel.Problem:
    ports = _ports(reg)
    if type(reg.positive_terminal) is not str or type(reg.negative_terminal) is not str:
        raise ValueError("plate_polarity_required")
    polarity = {reg.positive_terminal: "positive", reg.negative_terminal: "negative"}
    if set(polarity) != {t.name for t in reg.array_rules.terminals}:
        raise ValueError("plate_polarity_required")
    expected = {(u.name, t.name): (u, t) for u in units for t in u.terminals}
    for c in reg.contacts:
        match = expected.pop((c.unit, c.terminal), None)
        if match is None:
            raise ValueError("unknown_or_duplicate_contact")
        unit, terminal = match
        if (
            c.polarity != polarity[c.terminal]
            or c.port.net != terminal.net
            or c.port.access != terminal.point
            or not channel.Box(*unit.box.edges).contains(c.port.box)
        ):
            raise ValueError("contact_mismatch")
    if expected:
        raise ValueError("missing_contact")
    footprint = channel.Box(
        units[0].box.left, units[0].box.bottom, units[-1].box.right, units[-1].box.top
    )
    if (
        type(reg.outline) is not channel.Box
        or not reg.outline.valid()
        or not reg.outline.contains(footprint)
        or any(max(footprint.gaps(p.box)) <= 0 for p in reg.external_ports)
    ):
        raise ValueError("external_contact_boundary")
    nets = {c.port.net for c in reg.contacts}
    if (
        {p.net for p in reg.external_ports} != nets
        or {s.name for s in reg.signals} != nets
        or any(s.role not in ("signal", "sensitive", "control", "clock") for s in reg.signals)
        or len({(p.layer, p.access) for p in ports}) != len(ports)
    ):
        raise ValueError("incomplete_or_aliased_connections")
    routing = tuple(
        channel.Net(s.name, "clock" if s.role == "control" else s.role) for s in reg.signals
    )
    if {"sensitive", "clock"} <= {net.kind for net in routing}:
        spacing = reg.channel_rules.sensitive_clock_spacing
        if type(spacing) is not int or spacing <= 0:
            raise ValueError("missing_control_isolation")
    return channel.Problem(reg.outline, routing, ports, reg.obstacles, reg.max_states)


def plan_array_routes(reg: Registration, *, trusted_registration_sha256: str) -> Plan:
    """Use declared net order and expose no partial routing on failure."""
    _pins(reg.source_sha256, reg.rule_pack_sha256, trusted_registration_sha256)
    if reg.sha256 != trusted_registration_sha256:
        raise ValueError("registration_changed")
    units = array.plan_array(reg.array_rules, reg.request)
    result = channel.plan_channels(reg.channel_rules, _problem(reg, units))
    if result.route is None:
        raise ValueError(result.reason)
    return Plan(reg.sha256, units, result.route, result.states)


type _Row = Signal | Contact | channel.Port | channel.Obstacle | channel.Wire | channel.Via


def _members(rows: tuple[_Row, ...]) -> list[str]:
    # Enumeration order and wire traversal direction can change on reopen.
    # Retain multiplicity, plate identity and the full geometry of each landing.
    values = []
    for row in rows:
        if isinstance(row, channel.Wire) and row.end < row.start:
            row = replace(row, start=row.end, end=row.start)
        values.append(_sha(asdict(row)))
    return sorted(values)


def check_reopened(
    reg: Registration,
    plan: Plan,
    observed: Readback,
    *,
    trusted_plan_sha256: str,
    trusted_saved_layout_sha256: str,
    trusted_readback_sha256: str,
) -> Review:
    """Compare measured inventories with the pinned plan and review their connectivity."""
    _pins(
        reg.source_sha256,
        reg.rule_pack_sha256,
        trusted_plan_sha256,
        trusted_saved_layout_sha256,
        trusted_readback_sha256,
        observed.saved_layout_sha256,
        observed.reopened_layout_sha256,
        observed.save_receipt_sha256,
        observed.reopen_receipt_sha256,
    )
    if (
        reg.sha256 != plan.registration_sha256
        or plan.sha256 != trusted_plan_sha256
        or observed.plan_sha256 != trusted_plan_sha256
        or observed.sha256 != trusted_readback_sha256
        or observed.saved_layout_sha256 != trusted_saved_layout_sha256
        or observed.saved_layout_sha256 != observed.reopened_layout_sha256
        or observed.save_receipt_sha256 == observed.reopen_receipt_sha256
    ):
        raise ValueError("unbound_array_readback")
    units = array.plan_array(reg.array_rules, reg.request)
    if units != plan.units:
        raise ValueError("array_plan_changed")
    problem = _problem(reg, units)
    placement = array.check_reopened(reg.array_rules, reg.request, observed.units)
    wiring = channel.check_reopened(
        reg.channel_rules, problem, observed.route, observed_ports=_ports(observed)
    )
    bindings = (
        _members(reg.contacts) == _members(observed.contacts)
        and _members(reg.external_ports) == _members(observed.external_ports)
        and _members(reg.signals) == _members(observed.signals)
        and _members(reg.obstacles) == _members(observed.obstacles)
    )
    matches = (
        wiring.ok
        and _members(plan.route.wires) == _members(observed.route.wires)
        and _members(plan.route.vias) == _members(observed.route.vias)
    )
    return Review(placement, wiring, bindings, matches)
