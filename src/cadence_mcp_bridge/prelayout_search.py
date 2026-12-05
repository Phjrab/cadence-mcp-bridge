"""Bounded, deterministic search over one circuit's measured MOS hierarchy.

This module proposes edits and assesses comparable results. Admission, measured
identity, checkpointing and resource accounting belong to the campaign runner.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from decimal import Decimal
from itertools import combinations
from math import isfinite
from typing import Annotated, Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from cadence_mcp_bridge.candidate_selection import (
    CandidateGoal,
    CandidateLimit,
    MeasurementUnit,
    assess_candidate_values,
)
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.registered_mos_sizing import MosSizingBounds, MosSizingLength
from cadence_mcp_bridge.specifications import compare_numeric_target
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)

Positive = Annotated[int, Field(gt=0, le=1_000_000_000)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Text = Annotated[str, Field(min_length=1, max_length=512)]
Axis = Literal["w_nm", "l_nm", "m"]


class Geometry(VariableModel):
    w_nm: Positive
    fw_nm: Positive
    l_nm: Positive
    m: Positive
    fingers: Positive

    @model_validator(mode="after")
    def total_width(self) -> Self:
        if self.w_nm != self.fw_nm * self.fingers:
            raise ValueError("unsupported total/finger width relation")
        return self


class DeviceFamily(VariableModel):
    """Discrete observed tuples or a reviewed full range, fixed finger count."""

    model: BindingName
    lifecycle_sha256: Digest
    constraints_sha256: Digest
    observed: Annotated[tuple[Geometry, ...], Field(max_length=256)] = ()
    w_bounds: MosSizingBounds | None = None
    l_bounds: MosSizingBounds | None = None
    multipliers: tuple[Positive, ...] = ()
    fingers: tuple[Positive, ...] = ()

    @model_validator(mode="after")
    def qualified(self) -> Self:
        if self.observed:
            if self.w_bounds or self.l_bounds or self.multipliers or self.fingers:
                raise ValueError("select discrete tuples or fully reviewed family bounds")
        else:
            for bound in (self.w_bounds, self.l_bounds):
                if not bound or not (bound.minimum and bound.maximum and bound.grid_step):
                    raise ValueError("unknown family limits/grid cannot authorize dimensions")
            if not self.multipliers or not self.fingers:
                raise ValueError("reviewed family requires multiplier and finger support")
        return self

    def check(self, geometry: Geometry) -> None:
        if self.observed:
            if geometry not in self.observed:
                raise ValueError("geometry outside observed family tuples")
            return
        assert self.w_bounds and self.l_bounds
        self.w_bounds.check(MosSizingLength(value=str(geometry.w_nm), unit="nm"))
        self.l_bounds.check(MosSizingLength(value=str(geometry.l_nm), unit="nm"))
        if geometry.m not in self.multipliers or geometry.fingers not in self.fingers:
            raise ValueError("unsupported family multiplier or finger count")


class Device(VariableModel):
    family: LogicalId
    group: LogicalId
    # Registered ordered D, G, S, B.
    terminals: tuple[Text, Text, Text, Text]
    before: Geometry


class SizingRelation(VariableModel):
    """Preserved left:right physical sizing ratio, independent of the knobs proposed."""

    left: BindingName
    right: BindingName
    axis: Axis
    numerator: Positive = 1
    denominator: Positive = 1


class Target(VariableModel):
    device: BindingName
    numerator: Positive = 1
    denominator: Positive = 1

    def dimension(self, value: int) -> int:
        scaled, remainder = divmod(value * self.numerator, self.denominator)
        if remainder:
            raise ValueError("nonintegral target dimension")
        return scaled


class SearchVariable(VariableModel):
    name: LogicalId
    axis: Axis
    # A bounded shortlist can come from a reviewed family grid or discrete observations.
    levels: Annotated[tuple[Positive, ...], Field(min_length=2, max_length=256)]
    baseline: Positive
    targets: Annotated[tuple[Target, ...], Field(min_length=1, max_length=64)]
    initial_direction: Literal[-1, 1]
    op_key: LogicalId
    op_pivot: Finite | None = None
    expected_effect: Text
    risk: Text

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.levels != tuple(sorted(set(self.levels))) or self.baseline not in self.levels:
            raise ValueError("variable needs ordered distinct levels including its baseline")
        return self


class SearchMetric(VariableModel):
    name: LogicalId
    phase: Literal["dc", "ac", "op"]
    unit: MeasurementUnit
    goal: CandidateGoal
    meaningful_change: Annotated[float, Field(ge=0, allow_inf_nan=False)]

    @model_validator(mode="after")
    def same_quantity(self) -> Self:
        if self.goal.metric_id != self.name or self.unit != self.goal.unit:
            raise ValueError("metric name/unit and goal differ")
        return self


class SearchDefinition(VariableModel):
    circuit_id: LogicalId
    source_sha256: Digest
    conditions_sha256: Digest
    measurement_profile_sha256: Digest | None = None
    families: Annotated[dict[LogicalId, DeviceFamily], Field(min_length=1, max_length=64)]
    devices: Annotated[dict[BindingName, Device], Field(min_length=1, max_length=256)]
    relations: Annotated[tuple[SizingRelation, ...], Field(max_length=256)] = ()
    variables: Annotated[tuple[SearchVariable, ...], Field(min_length=1, max_length=32)]
    metrics: Annotated[tuple[SearchMetric, ...], Field(min_length=1, max_length=32)]
    round_size: Annotated[int, Field(ge=1, le=16)] = 4
    max_candidates: Annotated[int, Field(ge=1, le=16)] = 16
    max_stagnant_rounds: Annotated[int, Field(ge=1, le=16)] = 2

    @field_validator("metrics", mode="before")
    @classmethod
    def default_objectives(cls, raw: Any) -> Any:
        """Use unweighted gain, speed and power axes when none was explicitly selected."""
        if not isinstance(raw, (list, tuple)):
            return raw
        rows = [m.model_dump() if isinstance(m, SearchMetric) else m for m in raw]
        if not all(isinstance(m, dict) for m in rows):
            return raw
        if any(isinstance(m.get("goal"), dict) and m["goal"].get("objective") for m in rows):
            return tuple(rows)
        axes = {
            ("ac", "gain-db", "dB"): "maximize",
            ("ac", "bandwidth-hz", "Hz"): "maximize",
            ("ac", "unity-hz", "Hz"): "maximize",
            ("dc", "power-w", "W"): "minimize",
        }
        normalized = []
        for row in rows:
            objective = axes.get((row.get("phase", ""), row.get("name", ""), row.get("unit", "")))
            if objective and isinstance(row.get("goal", {}), dict):
                row = {
                    **row,
                    "goal": {
                        "metric_id": row["name"],
                        "unit": row["unit"],
                        **row.get("goal", {}),
                        "objective": objective,
                    },
                }
            normalized.append(row)
        return tuple(normalized)

    @property
    def baseline(self) -> dict[str, int]:
        return {v.name: v.baseline for v in self.variables}

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if len(self.baseline) != len(self.variables):
            raise ValueError("duplicate independent variable")
        if len({m.name for m in self.metrics}) != len(self.metrics):
            raise ValueError("duplicate measurement")
        for device in self.devices.values():
            if device.family not in self.families:
                raise ValueError("unknown device family")
            self.families[device.family].check(device.before)
        for relation in self.relations:
            if (
                relation.left == relation.right
                or not {relation.left, relation.right} <= self.devices.keys()
            ):
                raise ValueError("invalid sizing relation endpoint")
        axes: set[tuple[str, Axis]] = set()
        for var in self.variables:
            for target in var.targets:
                if target.device not in self.devices or (target.device, var.axis) in axes:
                    raise ValueError("missing target or overlapping independent variables")
                axes.add((target.device, var.axis))
                before = self.devices[target.device].before
                if getattr(before, var.axis) != target.dimension(var.baseline):
                    raise ValueError("declared symmetry/ratio differs from source geometry")
            for level in var.levels:
                _expand(self, {**self.baseline, var.name: level})
        return self


class DeviceEdit(VariableModel):
    device: BindingName
    model: BindingName
    terminals: tuple[Text, Text, Text, Text]
    before: Geometry
    after: Geometry


def _expand(definition: SearchDefinition, values: Mapping[str, int]) -> tuple[DeviceEdit, ...]:
    if set(values) != set(definition.baseline):
        raise ValueError("missing or extra independent variable")
    changed: dict[str, dict[str, int]] = {}
    for var in definition.variables:
        value = values[var.name]
        if type(value) is not int or value not in var.levels:
            raise ValueError("value outside search levels")
        if value == var.baseline:
            continue
        for target in var.targets:
            fields = changed.setdefault(target.device, {})
            physical_value = target.dimension(value)
            fields[var.axis] = physical_value
            if var.axis == "w_nm":
                fw, remainder = divmod(
                    physical_value, definition.devices[target.device].before.fingers
                )
                if remainder:
                    raise ValueError("derived finger width off integer-nm grid")
                fields["fw_nm"] = fw
    result = []
    geometries = {name: device.before for name, device in definition.devices.items()}
    for name, fields in sorted(changed.items()):
        device = definition.devices[name]
        family = definition.families[device.family]
        after = Geometry.model_validate({**device.before.model_dump(), **fields})
        family.check(after)
        geometries[name] = after
        result.append(
            DeviceEdit(
                device=name,
                model=family.model,
                terminals=device.terminals,
                before=device.before,
                after=after,
            )
        )
    for relation in definition.relations:
        left = getattr(geometries[relation.left], relation.axis)
        right = getattr(geometries[relation.right], relation.axis)
        if left * relation.denominator != right * relation.numerator:
            raise ValueError("candidate breaks a declared sizing relation")
    return tuple(result)


class _PointKey(VariableModel):
    definition_sha256: Digest
    values: dict[str, int]


def candidate_id(definition: SearchDefinition, values: Mapping[str, int]) -> str:
    _expand(definition, values)
    return _point_id(canonical_digest(definition), values)


def _point_id(definition_sha256: str, values: Mapping[str, int]) -> str:
    return (
        "point-"
        + canonical_digest(_PointKey(definition_sha256=definition_sha256, values=dict(values)))[:48]
    )


class SearchObservation(VariableModel):
    candidate_id: LogicalId
    round_index: Annotated[int, Field(ge=0, le=16)]
    values: dict[LogicalId, Positive]
    conditions_sha256: Digest
    status: Literal["COMPLETE", "DC_REJECTED", "CANDIDATE_FAILED", "UNKNOWN"]
    metrics: Annotated[dict[LogicalId, Finite], Field(max_length=64)]
    op: Annotated[dict[LogicalId, Finite], Field(max_length=448)]
    artifact_sha256: Digest
    execution_ids: Annotated[tuple[OperationId, ...], Field(max_length=16)] = ()


def _passes(limit: CandidateLimit, value: float) -> bool:
    return (
        compare_numeric_target(
            limit.comparison, Decimal(str(value)), limit.target, limit.upper_target
        )
        == "PASS"
    )


def dc_screen(
    definition: SearchDefinition, metrics: Mapping[str, float], op: Mapping[str, float]
) -> tuple[str, ...]:
    """A DC or OP limit failure/missing evidence must not advance to AC."""
    if any(
        type(v) not in (float, int) or not isfinite(v) for v in (*metrics.values(), *op.values())
    ):
        raise ValueError("invalid measurement in DC/OP screen")
    missing_op = sorted({v.op_key for v in definition.variables} - op.keys())
    reasons = [f"missing-op:{key}" for key in missing_op]
    for metric in definition.metrics:
        if metric.phase == "ac":
            continue
        value = (op if metric.phase == "op" else metrics).get(metric.name)
        if value is None:
            reasons.append(f"missing-{metric.phase}:{metric.name}")
        elif metric.goal.required and not _passes(metric.goal.required, value):
            reasons.append(f"limit:{metric.name}")
    return tuple(reasons)


class SearchProposal(VariableModel):
    candidate_id: LogicalId
    values: dict[LogicalId, Positive]
    edits: tuple[DeviceEdit, ...]
    parent_id: LogicalId
    evidence_sha256: Digest
    reason: str
    expected_effect: str
    risk: str


class SearchRound(VariableModel):
    round_index: int
    frontier: tuple[LogicalId, ...]
    proposals: tuple[SearchProposal, ...]
    stop_reason: str | None
    execution_authorized: Literal[False] = False


def _metric_value(observation: SearchObservation, metric: SearchMetric) -> float | None:
    return (observation.op if metric.phase == "op" else observation.metrics).get(metric.name)


def comparable_anchors(
    definition: SearchDefinition, observations: Sequence[SearchObservation]
) -> list[SearchObservation]:
    return [
        row
        for row in observations
        if row.status == "COMPLETE"
        and not dc_screen(definition, row.metrics, row.op)
        and all(_metric_value(row, metric) is not None for metric in definition.metrics)
    ]


def round_objective(definition: SearchDefinition, round_index: int) -> SearchMetric | None:
    objectives = [m for m in definition.metrics if m.goal.objective]
    return objectives[(round_index - 1) % len(objectives)] if objectives else None


def _frontier(
    definition: SearchDefinition, observations: Sequence[SearchObservation]
) -> list[SearchObservation]:
    measured = [
        o
        for o in observations
        if o.status == "COMPLETE" and not dc_screen(definition, o.metrics, o.op)
    ]
    measurements = {
        o.candidate_id: {m.name: (_metric_value(o, m), None) for m in definition.metrics}
        for o in measured
    }
    _, rows = assess_candidate_values(measurements, tuple(m.goal for m in definition.metrics))
    eligible = {row.candidate_id for row in rows if row.status in ("ON_FRONTIER", "SELECTED")}
    return [o for o in measured if o.candidate_id in eligible]


def _oriented(observation: SearchObservation, metric: SearchMetric) -> float:
    val = _metric_value(observation, metric)
    assert val is not None
    return -val if metric.goal.objective == "minimize" else val


def _progress(
    definition: SearchDefinition,
    previous: Sequence[SearchObservation],
    latest: Sequence[SearchObservation],
) -> bool:
    """A new frontier point must outperform every prior point on some axis beyond its noise band."""
    old = _frontier(definition, previous)
    now = _frontier(definition, (*previous, *latest))
    return any(
        o in latest
        and all(
            any(
                _oriented(o, m) > _oriented(other, m) + m.meaningful_change
                for m in definition.metrics
                if m.goal.objective
            )
            for other in old
        )
        for o in now
    )


def direction_evidence(
    var: SearchVariable,
    anchor: SearchObservation,
    observed: Sequence[SearchObservation],
    metric: SearchMetric | None,
) -> tuple[int, str, SearchObservation | None]:
    # Estimate a signed local difference only from points that hold other knobs equal.
    neighbors = [
        o
        for o in observed
        if metric is not None
        and o.status == "COMPLETE"
        and _metric_value(o, metric) is not None
        and o.values[var.name] != anchor.values[var.name]
        and all(o.values[k] == v for k, v in anchor.values.items() if k != var.name)
    ]
    neighbors.sort(
        key=lambda o: (abs(o.values[var.name] - anchor.values[var.name]), o.candidate_id)
    )
    for neighbor in neighbors:
        assert metric is not None
        delta = _oriented(anchor, metric) - _oriented(neighbor, metric)
        if abs(delta) <= metric.meaningful_change:
            continue
        increasing = anchor.values[var.name] > neighbor.values[var.name]
        sign = 1 if increasing == (delta > 0) else -1
        return (
            sign,
            f"{metric.name} local difference {delta:+.6g} (oriented) vs {neighbor.candidate_id}",
            neighbor,
        )
    observed_op = anchor.op[var.op_key]
    direction = var.initial_direction
    if var.op_pivot is not None and observed_op > var.op_pivot:
        direction = -direction
    return direction, f"{var.op_key}={observed_op:.6g}; {var.expected_effect}", None


def _neighbor(var: SearchVariable, current: int, direction: int) -> int | None:
    i = var.levels.index(current) + direction
    return var.levels[i] if 0 <= i < len(var.levels) else None


def _mutations(
    definition: SearchDefinition,
    anchor: SearchObservation,
    observed: Sequence[SearchObservation],
    objective: SearchMetric | None,
    explore_joint: bool,
) -> Iterator[tuple[dict[str, int], list[tuple[SearchVariable, str]]]]:
    # Visit local neighbors only and prioritize unprobed groups.
    def explored(var: SearchVariable) -> int:
        return sum(o.values[var.name] != var.baseline for o in observed)

    ranked = sorted(definition.variables, key=explored)
    moves: list[tuple[SearchVariable, int, str]] = []
    inverse: list[tuple[SearchVariable, int, str]] = []
    for var in ranked:
        sign, reason, _ = direction_evidence(var, anchor, observed, objective)
        level = _neighbor(var, anchor.values[var.name], sign)
        other = _neighbor(var, anchor.values[var.name], -sign)
        if level is not None:
            moves.append((var, level, reason))
        if other is not None:
            (inverse if level is not None else moves).append(
                (var, other, "opposite-direction probe; " + reason)
            )
    if explore_joint:
        for (left, a, why_a), (right, b, why_b) in combinations(moves, 2):
            groups_left = {definition.devices[t.device].group for t in left.targets}
            groups_right = {definition.devices[t.device].group for t in right.targets}
            if groups_left.isdisjoint(groups_right):
                yield (
                    {**anchor.values, left.name: a, right.name: b},
                    [(left, why_a), (right, why_b)],
                )
    for var, level, why in [*moves, *inverse]:
        yield {**anchor.values, var.name: level}, [(var, why)]


def propose_round(
    definition: SearchDefinition, observations: Sequence[SearchObservation]
) -> SearchRound:
    """Propose a repeatable round. Round zero contains retained evidence."""
    if not observations:
        raise ValueError("baseline observation required")
    if len(observations) > 32 + definition.max_candidates:
        raise ValueError("observation count exceeds campaign capacity")
    digest = canonical_digest(definition)
    seen: set[str] = set()
    for o in observations:
        _expand(definition, o.values)
        if o.candidate_id != _point_id(digest, o.values) or o.candidate_id in seen:
            raise ValueError("observation point identity mismatch or duplicate")
        if o.conditions_sha256 != definition.conditions_sha256:
            raise ValueError("measurement conditions differ")
        seen.add(o.candidate_id)
    if not any(
        o.round_index == 0 and o.values == definition.baseline and o.status == "COMPLETE"
        for o in observations
    ):
        raise ValueError("retain the circuit's actual baseline observation")
    counted = [o for o in observations if o.round_index]
    if len(counted) > definition.max_candidates:
        raise ValueError("candidate budget exceeded")
    last = max(o.round_index for o in observations)
    rounds = {o.round_index for o in observations}
    if rounds != set(range(last + 1)) or any(
        sum(o.round_index == i for o in counted) > definition.round_size for i in range(1, last + 1)
    ):
        raise ValueError("noncontiguous or oversized prior round")
    front = _frontier(definition, observations)
    frontier = tuple(sorted(o.candidate_id for o in front))

    def stopped(reason: str) -> SearchRound:
        return SearchRound(
            round_index=last + 1, frontier=frontier, proposals=(), stop_reason=reason
        )

    if any(o.status == "UNKNOWN" for o in observations):
        return stopped("unreconciled-operation")
    if len(counted) >= definition.max_candidates:
        return stopped("candidate-budget")
    # If no design meets all limits, use a complete comparable anchor for feasibility probes.
    usable = comparable_anchors(definition, observations)
    if not usable:
        return stopped("missing-comparable-anchor")
    if last >= definition.max_stagnant_rounds and not any(
        _progress(
            definition,
            [o for o in observations if o.round_index < i],
            [o for o in observations if o.round_index == i],
        )
        for i in range(last - definition.max_stagnant_rounds + 1, last + 1)
    ):
        return stopped("pareto-stagnation")
    objective = round_objective(definition, last + 1)
    anchors = sorted(
        front or usable,
        key=lambda o: (-_oriented(o, objective) if objective is not None else 0.0, o.candidate_id),
    )
    proposals: list[SearchProposal] = []
    for anchor in anchors:
        for values, reasons in _mutations(definition, anchor, usable, objective, bool(last)):
            ident = _point_id(digest, values)
            if ident in seen:
                continue
            seen.add(ident)
            try:
                edits = _expand(definition, values)
            except ValueError:
                # Individually admitted axes can form an unobserved tuple at one device.
                continue
            proposals.append(
                SearchProposal(
                    candidate_id=ident,
                    values=values,
                    edits=edits,
                    parent_id=anchor.candidate_id,
                    evidence_sha256=anchor.artifact_sha256,
                    reason="; ".join(reason for _, reason in reasons),
                    expected_effect="; ".join(var.expected_effect for var, _ in reasons),
                    risk="; ".join(var.risk for var, _ in reasons),
                )
            )
            if len(proposals) == min(
                definition.round_size, definition.max_candidates - len(counted)
            ):
                break
        else:
            continue
        break
    return SearchRound(
        round_index=last + 1,
        frontier=frontier,
        proposals=tuple(proposals),
        stop_reason=None if proposals else "local-neighborhood-exhausted",
    )
