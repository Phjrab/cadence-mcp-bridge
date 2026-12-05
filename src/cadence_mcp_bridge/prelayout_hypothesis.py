"""Record the decision evidence available when a discrete analog sizing point is selected."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import partial
from typing import Literal

from cadence_mcp_bridge.candidate_selection import CandidateGoal
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.prelayout_search import (
    Axis,
    Finite,
    Geometry,
    SearchDefinition,
    SearchObservation,
    SearchProposal,
    SizingRelation,
    _expand,
    _oriented,
    candidate_id,
    comparable_anchors,
    dc_screen,
    direction_evidence,
    round_objective,
)
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest

OP_UNITS = {"id": "A", "gm": "S", "gds": "S", "vgs": "V", "vds": "V", "vdsat": "V", "region": "1"}


class MeasurementSource(VariableModel):
    candidate_id: LogicalId
    artifact_sha256: Digest
    execution_ids: tuple[OperationId, ...]


class Criterion(VariableModel):
    goal: CandidateGoal
    parent_value: Finite
    material_change: Finite
    phase: Literal["dc", "ac", "op"]


class TargetChange(VariableModel):
    device: str
    group: str
    parent: int
    proposed: int
    constraints_sha256: Digest
    parent_geometry: Geometry
    proposed_geometry: Geometry
    qualification: Literal["observed_tuples", "reviewed_bounded_grid"]


class AxisHypothesis(VariableModel):
    variable: LogicalId
    axis: Axis
    unit: str
    parent: int
    proposed: int
    step: int
    step_ratio: Finite
    step_rule: Literal["next_registered_level"] = "next_registered_level"
    prior_off_baseline_trials: int
    admitted_levels: tuple[int, ...]
    targets: tuple[TargetChange, ...]
    allowed_lower_neighbor: int | None
    allowed_upper_neighbor: int | None
    operating_point: str
    op_value: Finite
    op_unit: str
    op_pivot: Finite | None
    selection_basis: Literal[
        "measured_single_axis_difference", "operating_point_pivot", "configured_probe_direction"
    ]
    preferred_direction: Literal[-1, 1]
    direction_reason: str
    comparison: MeasurementSource | None
    comparison_metric_value: Finite | None
    expected_effect: str
    risk: str


class CandidateHypothesis(VariableModel):
    campaign_id: OperationId
    candidate_id: LogicalId
    proposal_sha256: Digest
    conditions_sha256: Digest
    definition_sha256: Digest
    source_revision_sha256: Digest
    round_index: int
    recorded_at_unix: Finite
    evidence_mode: Literal["host_fixture", "plan_only", "registered_native"]
    parent: MeasurementSource
    objective: str | None
    objective_rule: Literal["round_robin_pareto", "feasibility_probe"]
    purpose: Literal["joint_interaction", "single_axis_probe"]
    objective_order: tuple[str, ...]
    question: str
    uncertainty: Literal["quantitative_effect_unestimated"] = "quantitative_effect_unestimated"
    alternative: str
    alternative_parent: MeasurementSource | None
    alternative_metrics: dict[str, Finite]
    parent_vector: dict[str, int]
    proposed_vector: dict[str, int]
    changes: tuple[AxisHypothesis, ...]
    matching_constraints: tuple[SizingRelation, ...]
    criteria: tuple[Criterion, ...]


class MetricOutcome(VariableModel):
    name: str
    unit: str
    parent_value: Finite
    observed_value: Finite | None
    delta: Finite | None
    trend: Literal["improved", "worsened", "within_threshold", "observed", "missing"]


class VerifiedSizingEvidence(VariableModel):
    physical_revision_sha256: Digest
    original_save_sha256: Digest
    independent_reopen_sha256: Digest
    observed_device_values_sha256: Digest
    diagnostic_dc_input_sha256: Digest
    diagnostic_ac_input_sha256: Digest


class OutcomeAssessment(VariableModel):
    hypothesis_sha256: Digest
    candidate: MeasurementSource
    metric_outcomes: tuple[MetricOutcome, ...]
    objective_verdict: Literal["supported", "refuted", "inconclusive"]
    geometry_evidence_sha256: Digest | None
    verified_geometry: VerifiedSizingEvidence | None
    operating_points: tuple[MetricOutcome, ...]
    evidence_mode: Literal["host_fixture", "plan_only", "registered_native"]


def assess_outcome(
    card: CandidateHypothesis,
    child: SearchObservation,
    geometry_receipt: str | None,
    verified_geometry: VerifiedSizingEvidence | None = None,
) -> OutcomeAssessment:
    """Evaluate the predeclared objective against the measured parent; retain missing data."""
    if (
        child.candidate_id != card.candidate_id
        or child.values != card.proposed_vector
        or child.conditions_sha256 != card.conditions_sha256
    ):
        raise ValueError("measurement differs from the pre-execution candidate or conditions")
    rows = []
    verdict: Literal["supported", "refuted", "inconclusive"] = "inconclusive"
    for criterion in card.criteria:
        goal = criterion.goal
        obs = (child.op if criterion.phase == "op" else child.metrics).get(goal.metric_id)
        delta = None if obs is None else obs - criterion.parent_value
        trend: Literal["improved", "worsened", "within_threshold", "observed", "missing"]
        if delta is None:
            trend = "missing"
        elif not goal.objective:
            trend = "observed"
        elif abs(delta) <= criterion.material_change:
            trend = "within_threshold"
        else:
            trend = "improved" if (goal.objective == "maximize") == (delta > 0) else "worsened"
        if goal.metric_id == card.objective and child.status == "COMPLETE":
            if trend == "improved":
                verdict = "supported"
            elif trend == "worsened":
                verdict = "refuted"
        rows.append(
            MetricOutcome(
                name=goal.metric_id,
                unit=goal.unit,
                parent_value=criterion.parent_value,
                observed_value=obs,
                delta=delta,
                trend=trend,
            )
        )
    return OutcomeAssessment(
        hypothesis_sha256=canonical_digest(card),
        candidate=_source(child),
        metric_outcomes=tuple(rows),
        objective_verdict=verdict,
        geometry_evidence_sha256=geometry_receipt,
        verified_geometry=verified_geometry,
        operating_points=tuple(
            MetricOutcome(
                name=key,
                unit=axis.op_unit,
                parent_value=axis.op_value,
                observed_value=child.op.get(key),
                delta=child.op[key] - axis.op_value if key in child.op else None,
                trend="observed" if key in child.op else "missing",
            )
            for key, axis in {a.operating_point: a for a in card.changes}.items()
        ),
        evidence_mode=card.evidence_mode,
    )


def verify_hypothesis(
    card: CandidateHypothesis,
    campaign_id: str,
    definition: SearchDefinition,
    proposal: SearchProposal,
    parent: SearchObservation,
) -> None:
    """Check the sealed card against the actual handoff immediately before a new edit."""
    if (
        card.campaign_id != campaign_id
        or card.candidate_id != proposal.candidate_id
        or card.source_revision_sha256 != definition.source_sha256
        or card.definition_sha256 != canonical_digest(definition)
        or card.conditions_sha256 != definition.conditions_sha256
        or parent.conditions_sha256 != card.conditions_sha256
        or parent.status != "COMPLETE"
        or dc_screen(definition, parent.metrics, parent.op)
        or card.parent != _source(parent)
        or proposal.evidence_sha256 != parent.artifact_sha256
        or proposal.parent_id != parent.candidate_id
        or card.parent_vector != parent.values
        or card.proposed_vector != proposal.values
        or card.proposal_sha256 != canonical_digest(proposal)
        or proposal.edits != _expand(definition, proposal.values)
        or candidate_id(definition, parent.values) != parent.candidate_id
        or candidate_id(definition, proposal.values) != proposal.candidate_id
    ):
        raise ValueError(
            "sealed hypothesis differs from the source, measured parent or full edit vector"
        )
    physical = {e.device: e.after for e in proposal.edits}
    old_physical = {e.device: e.after for e in _expand(definition, parent.values)}
    changed_vars = [
        v for v in definition.variables if parent.values[v.name] != proposal.values[v.name]
    ]
    objective = round_objective(definition, card.round_index)
    if (
        card.round_index < 1
        or card.objective != (objective.name if objective else None)
        or card.objective_order != tuple(m.name for m in definition.metrics if m.goal.objective)
        or card.criteria
        != tuple(
            Criterion(
                goal=m.goal,
                phase=m.phase,
                parent_value=(parent.op if m.phase == "op" else parent.metrics)[m.name],
                material_change=m.meaningful_change,
            )
            for m in definition.metrics
        )
    ):
        raise ValueError("criteria or objective differ from the registered round and parent")
    if [axis.variable for axis in card.changes] != [
        v.name for v in changed_vars
    ] or not changed_vars:
        raise ValueError("sealed hypothesis omits or duplicates a changed variable")
    for axis, var in zip(card.changes, changed_vars, strict=True):
        old, new = parent.values[var.name], proposal.values[var.name]
        if (
            axis.axis != var.axis
            or axis.parent != old
            or axis.proposed != new
            or axis.step != new - old
            or axis.step_ratio != new / old
            or abs(var.levels.index(old) - var.levels.index(new)) != 1
            or axis.admitted_levels != var.levels
            or axis.op_value != parent.op[var.op_key]
            or axis.operating_point != var.op_key
            or axis.unit != ("1" if var.axis == "m" else "nm")
            or axis.op_unit != OP_UNITS.get(var.op_key.rsplit("-", 1)[-1], axis.op_unit)
            or axis.expected_effect != var.expected_effect
            or axis.risk != var.risk
            or not all(
                _specific(s)
                for s in (
                    axis.expected_effect,
                    axis.risk,
                    axis.direction_reason,
                    card.question,
                    card.alternative,
                    axis.op_unit,
                )
            )
            or [row.device for row in axis.targets] != [t.device for t in var.targets]
        ):
            raise ValueError("hypothesis axis differs from registered levels or original OP")
        for t, row in zip(var.targets, axis.targets, strict=True):
            d = definition.devices[t.device]
            if (
                row.parent_geometry != old_physical.get(t.device, d.before)
                or row.proposed_geometry != physical.get(t.device, d.before)
                or row.group != d.group
                or row.parent != t.dimension(old)
                or row.proposed != t.dimension(new)
                or row.constraints_sha256 != definition.families[d.family].constraints_sha256
            ):
                raise ValueError("hypothesis device geometry differs from edit plan")
    if card.evidence_mode == "registered_native" and not card.parent.execution_ids:
        raise ValueError("native hypothesis requires original parent measurement operations")


def _specific(text: str) -> bool:
    return text.strip().lower() not in {
        "",
        "-",
        "?",
        "...",
        "todo",
        "tbd",
        "n/a",
        "placeholder",
        "미정",
    }


def _source(row: SearchObservation) -> MeasurementSource:
    return MeasurementSource(
        candidate_id=row.candidate_id,
        artifact_sha256=row.artifact_sha256,
        execution_ids=row.execution_ids,
    )


def make_hypothesis(
    campaign_id: str,
    definition: SearchDefinition,
    observations: Sequence[SearchObservation],
    proposal: SearchProposal,
    round_index: int,
    recorded_at: float,
    mode: Literal["host_fixture", "plan_only", "registered_native"],
    op_units: Mapping[str, str],
) -> CandidateHypothesis:
    usable = comparable_anchors(definition, observations)
    parent = next((row for row in usable if row.candidate_id == proposal.parent_id), None)
    if parent is None:
        raise ValueError("no complete comparable parent for hypothesis")
    if (
        parent.artifact_sha256 != proposal.evidence_sha256
        or parent.conditions_sha256 != definition.conditions_sha256
        or proposal.candidate_id != candidate_id(definition, proposal.values)
    ):
        raise ValueError("candidate hypothesis differs from the measured parent or geometry")
    if mode == "registered_native" and not parent.execution_ids:
        raise ValueError("native hypothesis needs original parent measurement operation IDs")
    objective = round_objective(definition, round_index)
    prior = {e.device: e.after for e in _expand(definition, parent.values)}
    edited = {e.device: e.after for e in proposal.edits}
    changes = []
    affected = set()
    for var in definition.variables:
        old, new = parent.values[var.name], proposal.values[var.name]
        if old == new:
            continue
        if not all(_specific(text) for text in (var.expected_effect, var.risk)):
            raise ValueError("supply a specific expected electrical effect and tradeoff")
        i = var.levels.index(old)
        if abs(var.levels.index(new) - i) != 1:
            raise ValueError("proposed dimension is not an adjacent registered level")
        sign, reason, neighbor = direction_evidence(var, parent, usable, objective)
        if neighbor and mode == "registered_native" and not neighbor.execution_ids:
            raise ValueError("native comparison needs original neighbor measurement operation IDs")
        unit = op_units.get(var.op_key) or OP_UNITS.get(var.op_key.rsplit("-", 1)[-1])
        if not unit:
            raise ValueError(f"declare the operating-point unit for {var.op_key}")
        targets = []
        for t in var.targets:
            device = definition.devices[t.device]
            affected.add(t.device)
            targets.append(
                TargetChange(
                    device=t.device,
                    group=device.group,
                    parent=t.dimension(old),
                    proposed=t.dimension(new),
                    parent_geometry=prior.get(t.device, device.before),
                    proposed_geometry=edited.get(t.device, device.before),
                    qualification="observed_tuples"
                    if definition.families[device.family].observed
                    else "reviewed_bounded_grid",
                    constraints_sha256=definition.families[device.family].constraints_sha256,
                )
            )
        comparison_value = None
        if neighbor and objective:
            source_values = neighbor.op if objective.phase == "op" else neighbor.metrics
            comparison_value = source_values[objective.name]
        changes.append(
            AxisHypothesis(
                variable=var.name,
                axis=var.axis,
                unit="1" if var.axis == "m" else "nm",
                parent=old,
                proposed=new,
                step=new - old,
                step_ratio=new / old,
                prior_off_baseline_trials=sum(r.values[var.name] != var.baseline for r in usable),
                admitted_levels=var.levels,
                targets=tuple(targets),
                allowed_lower_neighbor=var.levels[i - 1] if i else None,
                allowed_upper_neighbor=var.levels[i + 1] if i + 1 < len(var.levels) else None,
                operating_point=var.op_key,
                op_value=parent.op[var.op_key],
                op_unit=unit,
                op_pivot=var.op_pivot,
                preferred_direction=1 if sign > 0 else -1,
                selection_basis=(
                    "measured_single_axis_difference"
                    if neighbor
                    else "operating_point_pivot"
                    if var.op_pivot is not None
                    else "configured_probe_direction"
                ),
                direction_reason=reason,
                comparison=_source(neighbor) if neighbor else None,
                comparison_metric_value=comparison_value,
                expected_effect=var.expected_effect,
                risk=var.risk,
            )
        )
    if not changes:
        raise ValueError("hypothesis requires a change relative to its measured parent")
    criteria = tuple(
        Criterion(
            goal=m.goal,
            phase=m.phase,
            parent_value=(parent.op if m.phase == "op" else parent.metrics)[m.name],
            material_change=m.meaningful_change,
        )
        for m in definition.metrics
    )
    # Show the strongest competing parent on another configured objective.
    competitor = None
    for metric in definition.metrics:
        if metric == objective or not metric.goal.objective:
            continue

        best = max(usable, key=partial(_oriented, metric=metric))
        if _oriented(best, metric) > _oriented(parent, metric):
            competitor = best
            break
    card = CandidateHypothesis(
        campaign_id=campaign_id,
        candidate_id=proposal.candidate_id,
        round_index=round_index,
        proposal_sha256=canonical_digest(proposal),
        definition_sha256=canonical_digest(definition),
        conditions_sha256=definition.conditions_sha256,
        source_revision_sha256=definition.source_sha256,
        recorded_at_unix=recorded_at,
        evidence_mode=mode,
        parent=_source(parent),
        parent_vector=parent.values,
        proposed_vector=proposal.values,
        objective_rule="round_robin_pareto" if objective else "feasibility_probe",
        objective_order=tuple(m.name for m in definition.metrics if m.goal.objective),
        purpose="joint_interaction" if len(changes) > 1 else "single_axis_probe",
        question=(
            f"Does changing {', '.join(a.variable for a in changes)} improve "
            f"{objective.name if objective else 'feasibility'} at the same conditions?"
        ),
        alternative=(
            "Keep the measured parent as the control. Separate the axes to isolate contributions."
            if len(changes) > 1
            else "Hold this axis at its parent value as the measured control."
        ),
        alternative_parent=_source(competitor) if competitor else None,
        alternative_metrics=(
            {
                m.name: (competitor.op if m.phase == "op" else competitor.metrics)[m.name]
                for m in definition.metrics
            }
            if competitor
            else {}
        ),
        objective=objective.name if objective else None,
        changes=tuple(changes),
        matching_constraints=tuple(r for r in definition.relations if {r.left, r.right} & affected),
        criteria=criteria,
    )
    verify_hypothesis(card, campaign_id, definition, proposal, parent)
    return card
