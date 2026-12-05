"""Adaptive coordinate search and finite measured-family geometry contracts."""

import json
from pathlib import Path

import pytest

from cadence_mcp_bridge.prelayout_search import (
    SearchDefinition,
    SearchObservation,
    candidate_id,
    dc_screen,
    propose_round,
)

EXAMPLES = Path(__file__).resolve().parents[2] / "docs/examples/prelayout"


def example(name):
    definition = SearchDefinition.model_validate_json(
        (EXAMPLES / f"{name}-search.json").read_bytes()
    )
    rows = json.loads((EXAMPLES / f"{name}-seeds.json").read_bytes())
    return definition, [SearchObservation.model_validate_json(json.dumps(row)) for row in rows]


def row(definition, sample, values, *, round_index=1, status="COMPLETE", **metrics):
    return SearchObservation(
        candidate_id=candidate_id(definition, values),
        conditions_sha256=definition.conditions_sha256,
        values=values,
        round_index=round_index,
        status=status,
        artifact_sha256=sample.artifact_sha256,
        metrics={**sample.metrics, **metrics},
        op=sample.op,
    )


def test_tied_devices_keep_geometry_terminals_and_groups_in_each_proposal():
    inverter, seeds = example("inverter")
    raw = inverter.model_dump(mode="json")
    sibling = {**raw["devices"]["MN"], "group": "second-stage"}
    raw["devices"]["MN2"] = sibling
    raw["variables"][0]["targets"].append({"device": "MN2"})
    definition = SearchDefinition.model_validate_json(json.dumps(raw))
    seed = row(definition, seeds[0], definition.baseline, round_index=0)
    plan = propose_round(definition, [seed])
    point = next(p for p in plan.proposals if {e.device for e in p.edits} == {"MN", "MN2"})
    assert not plan.execution_authorized
    assert point.parent_id == seed.candidate_id and point.evidence_sha256 == seed.artifact_sha256
    assert {definition.devices[e.device].group for e in point.edits} == {
        "pull-down",
        "second-stage",
    }
    for edit in point.edits:
        device = definition.devices[edit.device]
        assert edit.before == device.before and edit.terminals == device.terminals
        assert edit.after == device.before.model_copy(update={"w_nm": 1100, "fw_nm": 1100})


def test_changed_measurement_changes_next_round_and_joint_direction():
    definition, seed = example("inverter")
    single = propose_round(definition, seed).proposals
    assert len(single) == 2 and all(len(p.edits) == 1 for p in single)

    def next_points(boost_idx):
        measurements = [
            row(
                definition,
                seed[0],
                p.values,
                **{
                    "bandwidth-hz": seed[0].metrics["bandwidth-hz"]
                    + (12000 if i == boost_idx else -12000)
                },
            )
            for i, p in enumerate(single)
        ]
        return propose_round(definition, [*seed, *measurements])

    left, right = next_points(0), next_points(1)
    assert left.proposals[0].parent_id == single[0].candidate_id
    assert right.proposals[0].parent_id == single[1].candidate_id
    assert left.proposals[0].values != right.proposals[0].values
    assert len(left.proposals[0].edits) == 2
    assert "bandwidth-hz local difference" in left.proposals[0].reason
    assert left.proposals[0].expected_effect and left.proposals[0].risk


def test_operating_point_changes_initial_direction_and_missing_op_blocks_ac():
    definition, seed = example("inverter")
    first = propose_round(definition, seed).proposals[0]
    alternate = seed[0].model_copy(update={"op": {**seed[0].op, "mn-id": 3e-5}})
    other = propose_round(definition, [alternate]).proposals[0]
    assert (first.values["pull-down-w"], other.values["pull-down-w"]) == (1100, 900)
    assert dc_screen(definition, {**seed[0].metrics, "vout-v": 0.99}, seed[0].op) == (
        "limit:vout-v",
    )
    assert dc_screen(definition, seed[0].metrics, {"mn-id": 1e-5}) == ("missing-op:mp-id",)
    assert not dc_screen(definition, {"vout-v": 0.5, "power-w": 1e-5}, seed[0].op)
    with pytest.raises(ValueError, match="invalid measurement"):
        dc_screen(definition, {"power-w": float("nan")}, seed[0].op)


def test_hard_limits_missing_ac_and_unknown_never_join_frontier_or_repeat():
    definition, seeds = example("inverter")
    seed = seeds[0]
    proposed = propose_round(definition, seeds).proposals
    rejected = row(definition, seed, proposed[0].values, **{"vout-v": 0.95, "gain-db": 500})
    partial = row(definition, seed, proposed[1].values)
    partial = partial.model_copy(
        update={"metrics": {k: v for k, v in partial.metrics.items() if k != "bandwidth-hz"}}
    )
    reviewed = propose_round(definition, [seed, rejected, partial])
    assert reviewed.frontier == (seed.candidate_id,)
    assert all(
        p.parent_id == seed.candidate_id
        and p.candidate_id not in {rejected.candidate_id, partial.candidate_id}
        for p in reviewed.proposals
    )
    uncertain = propose_round(definition, [seed, rejected.model_copy(update={"status": "UNKNOWN"})])
    assert not uncertain.proposals and uncertain.stop_reason == "unreconciled-operation"
    for status in ("DC_REJECTED", "CANDIDATE_FAILED"):
        next_round = propose_round(
            definition, [seed, rejected.model_copy(update={"status": status})]
        )
        assert next_round.proposals and rejected.candidate_id not in next_round.frontier


def test_constraints_only_and_unit_checked_default_pareto_axes():
    definition, seeds = example("inverter")
    only = definition.model_dump(mode="json")
    only["metrics"] = [m for m in only["metrics"] if m["name"] == "vout-v"]
    limits = SearchDefinition.model_validate_json(json.dumps(only))
    as_base = row(limits, seeds[0], limits.baseline, round_index=0)
    assert propose_round(limits, [as_base]).frontier == (as_base.candidate_id,)
    implicit = definition.model_dump(mode="json")
    for m in implicit["metrics"]:
        if m["name"] != "vout-v":
            m.pop("goal")
    resolved = SearchDefinition.model_validate_json(json.dumps(implicit))
    assert resolved.metrics == definition.metrics
    implicit["metrics"][0]["unit"] = "V"
    with pytest.raises(ValueError):
        SearchDefinition.model_validate_json(json.dumps(implicit))


def test_qualification_bounds_grid_ratio_and_multiaxis_combinations():
    inv, seeds = example("inverter")
    spec = inv.model_dump(mode="json")
    spec["variables"][0]["levels"] = [800, 850, 1000]
    with pytest.raises(ValueError, match="grid"):
        SearchDefinition.model_validate_json(json.dumps(spec))
    spec = inv.model_dump(mode="json")
    del spec["families"]["n"]["w_bounds"]["maximum"]
    with pytest.raises(ValueError, match="unknown family limits"):
        SearchDefinition.model_validate_json(json.dumps(spec))
    spec = inv.model_dump(mode="json")
    spec["variables"] = spec["variables"][:1]
    spec["variables"][0]["levels"] = [800, 1000, 1200]
    spec["variables"][0]["targets"].append({"device": "MP", "numerator": 3, "denominator": 2})
    spec["relations"] = [dict(left="MP", right="MN", axis="w_nm", numerator=3, denominator=2)]
    ratio = SearchDefinition.model_validate_json(json.dumps(spec))
    anchor = row(ratio, seeds[0], ratio.baseline, round_index=0)
    for proposal in propose_round(ratio, [anchor]).proposals:
        n, p = proposal.edits
        assert p.after.w_nm * 2 == n.after.w_nm * 3
    spec["variables"][0]["targets"].pop()
    with pytest.raises(ValueError, match="declared sizing relation"):
        SearchDefinition.model_validate_json(json.dumps(spec))
    spec = inv.model_dump(mode="json")
    family = spec["families"]["n"]
    family["observed"] = [spec["devices"]["MN"]["before"]]
    for key in ("w_bounds", "l_bounds", "multipliers", "fingers"):
        family.pop(key)
    with pytest.raises(ValueError, match="observed family tuples"):
        SearchDefinition.model_validate_json(json.dumps(spec))


def test_budget_noise_stagnation_and_condition_identity():
    definition, seeds = example("inverter")
    tiny = definition.model_copy(update={"max_candidates": 1})
    base = row(tiny, seeds[0], tiny.baseline, round_index=0)
    one = propose_round(tiny, [base]).proposals
    assert len(one) == 1
    assert (
        propose_round(tiny, [base, row(tiny, base, one[0].values)]).stop_reason
        == "candidate-budget"
    )
    for field, val in [("conditions_sha256", "a" * 64), ("candidate_id", "point-altered")]:
        with pytest.raises(ValueError):
            propose_round(tiny, [base.model_copy(update={field: val})])
    with pytest.raises(ValueError, match="duplicate"):
        propose_round(tiny, [base, base])
    rows = list(seeds)
    for idx in (1, 2):
        proposals = propose_round(definition, rows).proposals
        rows.extend(
            row(definition, seeds[0], p.values, round_index=idx, **{"gain-db": 20 + idx * 0.00001})
            for p in proposals
        )
    last = propose_round(definition, rows)
    assert last.stop_reason == "pareto-stagnation" and not last.proposals
