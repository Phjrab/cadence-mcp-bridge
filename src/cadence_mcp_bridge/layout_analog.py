"""Physical design intent in DBU. Independent from foundry DRC and circuit comparison."""

from __future__ import annotations

import hashlib
import math
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_documents import bounded_bytes, strict_document
from cadence_mcp_bridge.layout_models import ZERO_DIGEST, Orientation, PositiveDBU
from cadence_mcp_bridge.layout_owned import (
    Box,
    Catalog,
    Device,
    Label,
    Layout,
    Point,
    Rect,
    Via,
    bounds,
    segments,
)
from cadence_mcp_bridge.layout_owned import (
    Path as Wire,
)
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, LogicalId, VariableModel

Count = Annotated[int, Field(ge=0, le=2147483647)]
IDs = Annotated[tuple[LogicalId, ...], Field(max_length=512)]
Names = Annotated[tuple[BindingName, ...], Field(max_length=128)]
Axis = Literal["horizontal", "vertical"]
Block = Literal["inverter", "transmission_gate", "comparator", "ota", "capacitor_array"]


class Metal(VariableModel):
    layer: BindingName
    direction: Axis
    nanoamps_per_dbu: PositiveDBU | Literal["UNVERIFIED"]
    minimum_width: PositiveDBU


class Cut(VariableModel):
    variant: LogicalId
    nanoamps_per_via: PositiveDBU | Literal["UNVERIFIED"]
    minimum_vias: PositiveDBU


class Limits(VariableModel):
    """Private companion to a pinned v1 rule pack. Integral current in nA."""

    provenance: Literal["synthetic_placeholder", "operator_transcribed"]
    rule_pack_sha256: Digest
    metals: Annotated[tuple[Metal, ...], Field(min_length=1, max_length=32)]
    cuts: Annotated[tuple[Cut, ...], Field(max_length=128)]
    symmetry_dbu: Count | None
    centroid_dbu: Count | None
    sensitive_length_dbu: PositiveDBU | None
    clock_clearance_dbu: PositiveDBU | None
    tap_distance_dbu: PositiveDBU
    guard_required: bool

    @model_validator(mode="after")
    def unique(self) -> Self:
        if (
            len({m.layer for m in self.metals}) != len(self.metals)
            or len({c.variant for c in self.cuts}) != len(self.cuts)
            or self.rule_pack_sha256 == ZERO_DIGEST
        ):
            raise ValueError("ambiguous_analog_limits")
        return self


class Route(VariableModel):
    object_id: LogicalId
    net: BindingName
    current_na: Count | Literal["UNVERIFIED"]
    via_variant: LogicalId | None
    vias: IDs

    @model_validator(mode="after")
    def transition(self) -> Self:
        if (self.vias and self.via_variant is None) or len(self.vias) != len(set(self.vias)):
            raise ValueError("analog_via_transition_required")
        return self


class Pair(VariableModel):
    group: LogicalId
    left: IDs
    right: IDs
    axis_x: int
    orientation: Orientation
    dummies: IDs
    common_centroid: bool

    # Each half lists corresponding units, in mirror order.
    @model_validator(mode="after")
    def members(self) -> Self:
        all_ids = self.left + self.right + self.dummies
        if (
            not self.left
            or len(self.left) != len(self.right)
            or not self.dummies
            or len(set(all_ids)) != len(all_ids)
        ):
            raise ValueError("analog_pair_members_required")
        return self


class Port(VariableModel):
    name: BindingName
    layer: BindingName
    at: Point
    role: Literal["input", "output", "other"]


class Body(VariableModel):
    device: LogicalId
    well: LogicalId | None
    tap: LogicalId
    reference: BindingName
    guard: LogicalId | None


class AnalogFloorplan(VariableModel):
    """Mandatory collections. An explicitly empty collection means reviewed as absent."""

    block: Block
    current_policy: Literal["required", "inverter_geometry_only"] = "required"
    power: LogicalId
    ground: LogicalId
    signal_flow: Literal["left_to_right", "right_to_left"]
    routes: Annotated[tuple[Route, ...], Field(min_length=1, max_length=512)]
    matching: Annotated[tuple[Pair, ...], Field(max_length=64)]
    sensitive_nets: Names
    clock_nets: Names
    pins: Annotated[tuple[Port, ...], Field(min_length=1, max_length=128)]
    bodies: Annotated[tuple[Body, ...], Field(max_length=128)]

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.current_policy == "inverter_geometry_only":
            if (
                self.block != "inverter"
                or self.sensitive_nets
                or self.clock_nets
                or any(r.current_na != "UNVERIFIED" for r in self.routes)
            ):
                raise ValueError("analog_geometry_only_scope")
        elif any(r.current_na == "UNVERIFIED" for r in self.routes):
            raise ValueError("analog_current_required")
        nets = {r.net for r in self.routes}
        routes = {r.object_id: r.net for r in self.routes}
        vias = [v for r in self.routes for v in r.vias]
        if (
            len(routes) != len(self.routes)
            or len(set(vias)) != len(vias)
            or len({b.device for b in self.bodies}) != len(self.bodies)
            or len({p.name for p in self.pins}) != len(self.pins)
            or not {p.name for p in self.pins} <= nets
            or self.power not in routes
            or self.ground not in routes
            or routes[self.power] == routes[self.ground]
            or any(
                b.reference not in (routes[self.power], routes[self.ground]) for b in self.bodies
            )
            or not set(self.sensitive_nets + self.clock_nets) <= nets
            or set(self.sensitive_nets) & set(self.clock_nets)
            or len({p.group for p in self.matching}) != len(self.matching)
            or bool(self.matching) != (self.block in ("comparator", "ota", "capacitor_array"))
            or self.block == "capacitor_array"
            and not all(p.common_centroid for p in self.matching)
        ):
            raise ValueError("analog_intent_incomplete")
        return self


class Metric(VariableModel):
    rule: str
    subject: str
    required: bool
    value: float
    relation: Literal["<=", ">=", "="]
    limit: float
    unit: str

    @property
    def passed(self) -> bool:
        if self.relation == "<=":
            return self.value <= self.limit
        if self.relation == ">=":
            return self.value >= self.limit
        return self.value == self.limit


class Audit(VariableModel):
    current_capacity: Literal["UNVERIFIED", "LIMITS_EVALUATED"]
    metrics: tuple[Metric, ...]
    mandatory_failures: tuple[str, ...]
    recommendations: tuple[str, ...]


def _gap(a: Box, b: Box) -> float:
    return math.hypot(max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0))


def _covers(a: Box, b: Box) -> bool:
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]


def _center(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def _centroid(boxes: list[Box]) -> tuple[float, float]:
    return (
        sum(_center(b)[0] for b in boxes) / len(boxes),
        sum(_center(b)[1] for b in boxes) / len(boxes),
    )


def audit(
    layout: Layout,
    catalog: Catalog,
    plan: AnalogFloorplan,
    limits: Limits,
    *,
    orientations: dict[str, Orientation] | None = None,
) -> Audit:
    """Measure occupied segments; the active native writer admits only its fixed R0 frame."""
    rows: list[Metric] = []

    def record(
        rule: str,
        subject: str,
        value: float,
        limit: float = 0,
        relation: Literal["<=", ">=", "="] = "<=",
        unit: str = "count",
        *,
        required: bool = True,
    ) -> None:
        rows.append(
            Metric(
                rule=rule,
                subject=subject,
                value=value,
                relation=relation,
                limit=limit,
                unit=unit,
                required=required,
            )
        )

    objects = {o.object_id: o for o in layout.objects}
    boxes = {o.object_id: bounds(o, catalog) for o in layout.objects}
    devices = {o.object_id for o in layout.objects if isinstance(o, Device)}
    wires = {o.object_id: o for o in layout.objects if isinstance(o, Rect | Wire)}
    metals = {m.layer: m for m in limits.metals}
    cuts = {c.variant: c for c in limits.cuts}
    routes = {r.object_id: r for r in plan.routes}
    wells = {b.well for b in plan.bodies if b.well}
    record("unassigned_geometry", "layout", len(set(wires) - routes.keys() - wells))
    record("well_is_metal", "layout", len(routes.keys() & wells))
    record("unreviewed_pins", "layout", len(set(catalog.pins) ^ {p.name for p in plan.pins}))
    if plan.block == "capacitor_array":
        array = {n for g in plan.matching for n in g.left + g.right + g.dummies}
        record("unassigned_unit", "layout", len(devices - array))
    for net in sorted({r.net for r in plan.routes}):
        layers = {
            wires[r.object_id].layer for r in plan.routes if r.net == net and r.object_id in wires
        }
        if len(layers) > 1:
            joined = {min(layers)}
            for _ in range(len(layers)):
                for r in plan.routes:
                    if r.net == net and r.via_variant:
                        spec = catalog.via(r.via_variant)
                        pair = {spec.lower, spec.upper}
                        if joined & pair:
                            joined.update(pair)
            record("missing_transition", net, len(layers - joined))
    record(
        "unassigned_vias",
        "layout",
        len(
            {o.object_id for o in layout.objects if isinstance(o, Via)}
            - {v for r in plan.routes for v in r.vias}
        ),
    )
    power = boxes.get(plan.power)
    ground = boxes.get(plan.ground)
    record(
        "rail_order",
        "supply",
        int(
            not (
                power
                and ground
                and power[1] > ground[3]
                and all(ground[3] <= boxes[d][1] and boxes[d][3] <= power[1] for d in devices)
            )
        ),
    )
    by_net: dict[str, list[Box]] = {}
    lengths: dict[str, int] = {}
    for route in plan.routes:
        key = route.object_id
        wire = wires.get(key)
        if wire is None or wire.layer not in metals:
            record("route_or_local_limit_missing", key, 1)
            continue
        metal = metals[wire.layer]
        parts = segments(wire)
        by_net.setdefault(route.net, []).extend(parts)
        x, y, u, v = boxes[key]
        widths = wire.width if isinstance(wire, Wire) else min(u - x, v - y)
        if isinstance(wire, Wire):
            lines = [(abs(p[0] - q[0]), abs(p[1] - q[1])) for p, q in pairwise(wire.points)]
        else:
            lines = [(u - x, 0) if u - x >= v - y else (0, v - y)]
        lengths[route.net] = lengths.get(route.net, 0) + sum(a + b for a, b in lines)
        wrong = sum(int((a > 0) != (metal.direction == "horizontal")) for a, b in lines)
        record("off_direction", key, wrong, required=False)
        if key in (plan.power, plan.ground):
            record("rail_direction", key, sum(int(b > 0) for a, b in lines))
        minimum = max(metal.minimum_width, catalog.layer(wire.layer).minimum_width)
        if plan.current_policy == "required":
            if not isinstance(route.current_na, int) or not isinstance(metal.nanoamps_per_dbu, int):
                raise ValueError("analog_current_limit_required")
            minimum = max(
                minimum, (route.current_na + metal.nanoamps_per_dbu - 1) // metal.nanoamps_per_dbu
            )
        record("width", key, widths, minimum, ">=", "DBU")
        if route.via_variant is not None:
            cut = cuts.get(route.via_variant)
            if not cut:
                record("missing_via_limit", key, 1)
                continue
            usable: set[Point] = set()
            for via_id in route.vias:
                via = objects.get(via_id)
                if not isinstance(via, Via) or via.variant != cut.variant:
                    continue
                spec = catalog.via(via.variant)
                pair = {spec.lower, spec.upper}
                touch = {
                    other.layer
                    for oid, other in wires.items()
                    if oid in routes
                    and routes[oid].net == route.net
                    and any(_gap(boxes[via_id], s) == 0 for s in segments(other))
                }
                if (
                    wire.layer in pair
                    and pair <= touch
                    and any(_gap(boxes[via_id], s) == 0 for s in parts)
                ):
                    usable.add(via.at)
            minimum_cuts = cut.minimum_vias
            if plan.current_policy == "required":
                if not isinstance(route.current_na, int) or not isinstance(
                    cut.nanoamps_per_via, int
                ):
                    raise ValueError("analog_via_current_limit_required")
                minimum_cuts = max(
                    minimum_cuts,
                    (route.current_na + cut.nanoamps_per_via - 1) // cut.nanoamps_per_via,
                )
            record("vias", key, len(usable), minimum_cuts, ">=")
    for net in plan.sensitive_nets:
        if limits.sensitive_length_dbu is None:
            raise ValueError("analog_length_limit_required")
        record(
            "sensitive_length", net, lengths.get(net, 0), limits.sensitive_length_dbu, "<=", "DBU"
        )
        for clk in plan.clock_nets:
            if limits.clock_clearance_dbu is None:
                raise ValueError("analog_clearance_limit_required")
            space = min(
                (_gap(a, b) for a in by_net.get(net, []) for b in by_net.get(clk, [])), default=0.0
            )
            record(
                "clock_clearance", net + "/" + clk, space, limits.clock_clearance_dbu, ">=", "DBU"
            )
    labels = {o.name: o for o in layout.objects if isinstance(o, Label)}
    record("pin_inventory", "layout", len(set(labels) ^ {p.name for p in plan.pins}))
    for port in plan.pins:
        label = labels.get(port.name)
        point = (*port.at, *port.at)
        on_net = any(
            w.layer == port.layer
            and routes[k].net == port.name
            and any(_covers(part, point) for part in segments(w))
            for k, w in wires.items()
            if k in routes
        )
        record(
            "pin_label",
            port.name,
            int(not (label and label.at == port.at and label.layer == port.layer and on_net)),
        )
    sign = 1 if plan.signal_flow == "left_to_right" else -1
    for inp in (p for p in plan.pins if p.role == "input"):
        for out in (p for p in plan.pins if p.role == "output"):
            record(
                "signal_flow",
                inp.name + "/" + out.name,
                sign * (out.at[0] - inp.at[0]),
                1,
                ">=",
                "DBU",
                required=False,
            )
    if plan.block != "capacitor_array":
        record("body_inventory", "devices", len(devices ^ {b.device for b in plan.bodies}))
    for body in plan.bodies:
        key = body.device
        if key not in devices:
            record("missing_device", key, 1)
            continue
        box = boxes[key]
        if body.well:
            record(
                "well_enclosure",
                key,
                int(
                    not isinstance(objects.get(body.well), Rect)
                    or not _covers(boxes[body.well], box)
                    or body.tap not in boxes
                    or not _covers(boxes[body.well], boxes[body.tap])
                ),
            )
        tap = boxes.get(body.tap)
        record(
            "body_tap",
            key,
            int(not (tap and body.tap in routes and routes[body.tap].net == body.reference)),
        )
        if tap:
            record("tap_distance", key, _gap(box, tap), limits.tap_distance_dbu, "<=", "DBU")
            rail = plan.power if routes[plan.power].net == body.reference else plan.ground
            linked = {rail}
            candidates = {
                k: w for k, w in wires.items() if k in routes and routes[k].net == body.reference
            }
            while True:
                next_ids = {
                    k
                    for k, w in candidates.items()
                    if k not in linked
                    and any(
                        w.layer == candidates[m].layer
                        and any(
                            _gap(x, y) == 0 for x in segments(w) for y in segments(candidates[m])
                        )
                        for m in linked
                        if m in candidates
                    )
                }
                if not next_ids:
                    break
                linked.update(next_ids)
            record("tap_to_supply", key, int(body.tap not in linked))
        guard = wires.get(body.guard or "")
        ok = (
            isinstance(guard, Wire)
            and guard.points[0] == guard.points[-1]
            and len(guard.points) == 5
            and _covers(boxes[guard.object_id], box)
            and all(_gap(part, box) > 0 for part in segments(guard))
            and guard.object_id in routes
            and tap is not None
            and any(_gap(part, tap) == 0 for part in segments(guard))
            and routes[guard.object_id].net == body.reference
        )
        record("guard_ring", key, int(not ok), required=limits.guard_required)
    for group in plan.matching:
        if limits.symmetry_dbu is None or limits.centroid_dbu is None:
            raise ValueError("analog_matching_limits_required")
        name = group.group
        record("missing_dummies", name, len(set(group.dummies) - devices))
        unit_ids = group.left + group.right
        absent = set(unit_ids) - devices
        record("missing_units", name, len(absent))
        if absent:
            continue
        left = [boxes[x] for x in group.left]
        right = [boxes[x] for x in group.right]
        record(
            "orientation_mismatch",
            name,
            sum((orientations or {}).get(x, "R0") != group.orientation for x in unit_ids),
        )
        dimensions = {(b[2] - b[0], b[3] - b[1]) for b in left + right}
        record("unequal_units", name, len(dimensions) - 1)
        error = max(
            math.hypot(
                _center(a)[0] + _center(b)[0] - 2 * group.axis_x, _center(a)[1] - _center(b)[1]
            )
            for a, b in zip(left, right, strict=True)
        )
        record("mirror_error", name, error, limits.symmetry_dbu, "<=", "DBU")
        delta = math.dist(_centroid(left), _centroid(right))
        record(
            "centroid_delta",
            name,
            delta,
            limits.centroid_dbu,
            "<=",
            "DBU",
            required=group.common_centroid,
        )
        if plan.block == "capacitor_array":
            points = {_center(b) for b in left + right}
            xs = sorted({p[0] for p in points})
            ys = sorted({p[1] for p in points})
            record(
                "unit_lattice",
                name,
                int(
                    len(points) != len(unit_ids)
                    or len(xs) * len(ys) != len(points)
                    or any(len({v - u for u, v in pairwise(axis)}) > 1 for axis in (xs, ys))
                ),
            )

    def failures(required: bool) -> tuple[str, ...]:
        return tuple(
            f"{m.rule}/{m.subject}" for m in rows if m.required == required and not m.passed
        )

    return Audit(
        current_capacity="UNVERIFIED"
        if plan.current_policy == "inverter_geometry_only"
        else "LIMITS_EVALUATED",
        metrics=tuple(rows),
        mandatory_failures=failures(True),
        recommendations=failures(False),
    )


def read_limits(path: Path, sha256: str, pack_sha256: str) -> Limits:
    raw = bounded_bytes(path, 1 << 20)
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("analog_limits_hash_mismatch")
    limits = strict_document(Limits, raw)
    if limits.provenance != "operator_transcribed" or limits.rule_pack_sha256 != pack_sha256:
        raise ValueError("analog_pack_binding")
    return limits
