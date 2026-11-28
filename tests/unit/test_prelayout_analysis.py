"""Fixed operator plans, true journal replay, and authenticated finite failure disposition."""

import asyncio
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from test_operator_lifecycle import SyntheticProvider
from test_prelayout_metrics import configured, evidence, make_report, operator, operator_base, seed

from cadence_mcp_bridge.operator_lifecycle import ProviderObservation
from cadence_mcp_bridge.prelayout_analysis import (
    AnalysisSlot,
    CandidateLocalFailure,
    FailedTerminalEvent,
    FailureCause,
    NativeAnalysisTransport,
    ScalarSelector,
    _scalars,
)
from cadence_mcp_bridge.prelayout_campaign import StageRequest
from cadence_mcp_bridge.prelayout_native import PrelayoutStageEnrollment
from cadence_mcp_bridge.prelayout_search import SearchProposal
from cadence_mcp_bridge.variable_contracts import canonical_digest

__all__ = ["configured", "operator", "operator_base"]


def stage(plan, proof, *, phase="dc_op", predecessor="a" * 64):
    rid = str(uuid4())
    request = StageRequest(
        operation_id=rid,
        campaign_id=str(uuid4()),
        definition_sha256="1" * 64,
        conditions_sha256="2" * 64,
        phase=phase,
        predecessors=(predecessor,) if phase == "dc_op" else (predecessor, "b" * 64),
        candidate=SearchProposal(
            candidate_id="point-one",
            values={"width": 1},
            edits=(),
            parent_id="base",
            evidence_sha256="c" * 64,
            reason="fixture",
            expected_effect="fixture",
            risk="fixture",
        ),
    )
    slot = AnalysisSlot(
        request_sha256=canonical_digest(request),
        geometry_receipt_sha256=predecessor,
        plan=plan,
        evidence=proof,
        scalars={"out": ScalarSelector(kind="node_voltage", signal="output")},
    )
    entry = PrelayoutStageEnrollment(
        operation_id=rid,
        campaign_id=request.campaign_id,
        request_sha256=canonical_digest(request),
        phase=request.phase,
        scope_sha256=canonical_digest(slot),
        runner_sha256=plan.runner_sha256,
        plan_sha256=plan.plan_sha256,
    )
    return request, slot, entry


def test_fresh_submit_uses_current_plan_and_cache_hits_never_spend(configured):
    native, initial, raw = seed(configured)
    proof = evidence(make_report(initial, raw))
    request, slot, entry = stage(initial.plan, proof)
    slots = {request.operation_id: (slot, native)}
    transport = NativeAnalysisTransport(Mock(), slots, {})
    provider = SyntheticProvider(native.context)
    native.lifecycle.provider = provider
    provider.phase = "SUCCEEDED"

    async def retained(rid, plan):
        assert rid == request.operation_id
        return provider.jobs[rid], {**raw, "operation_id": rid, "plan_sha256": plan.plan_sha256}

    native.provider.report_result = AsyncMock(side_effect=retained)
    assert transport.lookup(entry, request) is None
    assert not provider.jobs
    assert transport.preflight(entry, request)
    result = transport.submit_once(entry, request)
    assert result.status == "SUCCEEDED" and result.reason == "measured"
    assert result.metrics == {"out": 1.0} and result.source_execution_id == request.operation_id
    assert transport.lookup(entry, request).reason == "same_id"
    assert transport.submit_once(entry, request).reason == "same_id"
    second, other_slot, other_entry = stage(initial.plan, proof)
    slots[second.operation_id] = (other_slot, native)
    reused = transport.lookup(other_entry, second)
    assert reused.status == "SUCCEEDED" and reused.reason == "identical_experiment"
    assert reused.source_execution_id == request.operation_id
    assert reused.artifact_sha256 == result.artifact_sha256
    assert reused.operation_id == second.operation_id and len(provider.calls) == 1
    assert provider.authorizations == 1
    foreign = initial.plan.model_copy(update={"environment_sha256": "a" * 64})
    wrong_request, wrong_slot, wrong_entry = stage(foreign, proof)
    slots[wrong_request.operation_id] = (wrong_slot, native)
    with pytest.raises(ValueError, match="verified input and conditions"):
        transport.lookup(wrong_entry, wrong_request)
    original_nodes = raw["nodes"]
    raw["nodes"] = [{**original_nodes[0], "value": 0.125}]
    with pytest.raises(ValueError, match="recaptured result"):
        transport.lookup(other_entry, second)
    assert len(provider.calls) == 1


def test_wrong_plan_receipt_and_conditions_cannot_authorize_new_work(configured):
    native, record, raw = seed(configured)
    proof = evidence(make_report(record, raw))
    request, slot, entry = stage(record.plan, proof)
    transport = NativeAnalysisTransport(Mock(), {request.operation_id: (slot, native)}, {})
    for modified in (
        request.model_copy(update={"predecessors": ()}),
        request.model_copy(update={"predecessors": ("c" * 64,)}),
        request.model_copy(update={"conditions_sha256": "0" * 64}),
    ):
        with pytest.raises(ValueError, match="does not bind"):
            transport.submit_once(entry, modified)
    with pytest.raises(ValueError, match="does not bind"):
        transport.preflight(entry.model_copy(update={"campaign_id": str(uuid4())}), request)
    changed = record.plan.model_copy(update={"runner_sha256": "9" * 64})
    other, wrong, changed_entry = stage(changed, proof)
    mismatch = NativeAnalysisTransport(Mock(), {other.operation_id: (wrong, native)}, {})
    assert not mismatch.preflight(changed_entry, other)
    native.provider.accept.assert_not_awaited()


@pytest.mark.parametrize("matching", [False, True])
def test_only_authenticated_solver_failure_can_release_next_candidate(configured, matching):
    native, record, raw = seed(configured)
    proof = evidence(make_report(record, raw))
    request, slot, entry = stage(record.plan, proof)
    rid = request.operation_id
    cause = FailureCause(
        failure="solver_nonconvergence",
        execution_input_sha256=proof.effective_input_sha256,
        solver_diagnostic_sha256="5" * 64,
    )
    event = FailedTerminalEvent(
        schema_version=1,
        operation_id=rid,
        plan_sha256=slot.plan.plan_sha256,
        revision=1,
        previous_sha256="6" * 64,
        phase="FAILED",
        evidence_sha256=canonical_digest(cause),
    )
    failure = CandidateLocalFailure(event=event, cause=cause)
    provider = SyntheticProvider(native.context)
    native.lifecycle.provider = provider

    async def failed(operation_id, plan):
        observed = provider.observe(operation_id, plan, phase="FAILED")
        if matching:
            observed = ProviderObservation(
                **{
                    **dict(observed),
                    "progress": observed.progress.model_copy(
                        update={
                            "provider_receipt_sha256": canonical_digest(event),
                        }
                    ),
                }
            )
        provider.jobs[operation_id] = observed
        provider.calls.append(operation_id)
        return observed

    provider.accept = failed
    transport = NativeAnalysisTransport(Mock(), {rid: (slot, native)}, {}, {rid: failure})
    result = transport.submit_once(entry, request)
    assert result.status == ("CANDIDATE_FAILED" if matching else "UNKNOWN")
    assert len(provider.calls) == 1 and transport.lookup(entry, request) == result
    with pytest.raises(ValueError, match="solver diagnostic"):
        CandidateLocalFailure(
            event=event,
            cause=cause.model_copy(
                update={
                    "solver_diagnostic_sha256": "7" * 64,
                }
            ),
        )


def test_ac_scalar_uses_same_verified_frequency_tolerance_as_retained_reader(configured):
    native, record, raw = seed(configured)
    assert asyncio.run(native.plan(record.plan.request)).plan == record.plan
    dc = make_report(record, raw)
    plan = record.plan.model_copy(update={"analysis": "ac"})
    ac = record.model_copy(update={"plan": plan})
    raw.update(analysis="ac", plan_sha256=plan.plan_sha256)
    raw["report_conditions"].update(
        analysis_inputs={
            "analysis": "ac",
            "start_hz": "1",
            "stop_hz": "100",
            "points_per_decade": 8,
        },
        transfer={
            "positive_input": "input",
            "negative_input": None,
            "positive_output": "output",
            "negative_output": None,
            "gain_frequencies_hz": ["10"],
        },
    )
    raw["transfer"] = [
        {
            "frequency_hz": 10.00000000000001,
            "gain_v_per_v": 1.0,
            "gain_db": 0.0,
            "phase_deg": 0.0,
        }
    ]
    report = make_report(ac, raw)
    _, template, _ = stage(record.plan, evidence(dc))
    selected = AnalysisSlot.model_validate(
        {
            **dict(template),
            "plan": plan,
            "scalars": {
                "gain": ScalarSelector(kind="voltage_gain_db", frequency_hz=10.0),
                "absent": ScalarSelector(kind="voltage_gain_db", frequency_hz=11.0),
            },
        }
    )
    assert _scalars(selected, report) == {"gain": 0.0}
