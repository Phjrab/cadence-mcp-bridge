"""Fixed operator plans, true journal replay, and authenticated finite failure disposition."""

import asyncio
import hashlib
import json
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
from cadence_mcp_bridge.prelayout_input_join import ExecutedInputJoin
from cadence_mcp_bridge.prelayout_metrics import ExperimentCache, result_digest
from cadence_mcp_bridge.prelayout_native import PrelayoutStageEnrollment
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_search import SearchProposal
from cadence_mcp_bridge.research_measurements import AcGainDefinition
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


def test_fresh_solver_timestamp_joins_diagnostic_after_terminal_without_resubmit(
    configured, tmp_path
):
    native, initial, raw = seed(configured)
    normalized = b"// Generated on: old\nparameters BIAS=0.32\n"
    executed = normalized.replace(b"old", b"new")

    def digest(data):
        return hashlib.sha256(data).hexdigest()

    raw["execution_input_sha256"] = digest(executed)
    projected = make_report(initial, raw).model_copy(
        update={"execution_input_sha256": digest(normalized)}
    )
    proof = evidence(projected)

    def leaf(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        return ReportLeaf(path=path, sha256=digest(data))

    custody = leaf(
        "model.json",
        json.dumps(
            {
                "source_views": {"dut": proof.saved_dut_sha256},
                "validated_modes": {
                    "dc": {
                        "raw_sha256": "c" * 64,
                        "normalized_model_only_sha256": digest(normalized),
                    }
                },
            }
        ).encode(),
    )
    join = ExecutedInputJoin(
        diagnostic_sha256="c" * 64,
        normalized=leaf("normalized.scs", normalized),
        model_custody=custody,
        executed_path=tmp_path / "used.scs",
    )
    request, slot, entry = stage(initial.plan, proof)
    slot = AnalysisSlot.model_validate({**dict(slot), "input_join": join})
    entry = entry.model_copy(update={"scope_sha256": canonical_digest(slot)})
    provider = SyntheticProvider(native.context)
    native.lifecycle.provider = provider
    provider.phase = "SUCCEEDED"

    async def retained(rid, plan):
        return provider.jobs[rid], {**raw, "operation_id": rid, "plan_sha256": plan.plan_sha256}

    native.provider.report_result = AsyncMock(side_effect=retained)
    transport = NativeAnalysisTransport(Mock(), {request.operation_id: (slot, native)}, {})
    assert transport.submit_once(entry, request).status == "EXTRACTION_FAILED"
    join.executed_path.write_bytes(executed)
    assert transport.lookup(entry, request).status == "SUCCEEDED"
    assert provider.authorizations == 1 and len(provider.calls) == 1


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


def ac_source(record, raw, frequency):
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
            "gain_frequencies_hz": [str(frequency)],
        },
    )
    return ac


def test_ac_scalar_uses_same_verified_frequency_tolerance_as_retained_reader(configured):
    native, record, raw = seed(configured)
    assert asyncio.run(native.plan(record.plan.request)).plan == record.plan
    dc = make_report(record, raw)
    ac = ac_source(record, raw, 10)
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
            "plan": ac.plan,
            "scalars": {
                "gain": ScalarSelector(kind="voltage_gain_db", frequency_hz=10.0),
                "absent": ScalarSelector(kind="voltage_gain_db", frequency_hz=11.0),
            },
        }
    )
    assert _scalars(selected, report) == {"gain": 0.0}


def test_terminal_ac_projects_scalars_and_crossings_from_one_read(configured, monkeypatch):
    from test_research_measurements import sample

    native, record, raw = seed(configured)
    dc = make_report(record, raw)
    request, template, _ = stage(record.plan, evidence(dc), phase="ac")
    ac = ac_source(record, raw, 1)
    plan = ac.plan
    raw["operation_id"] = request.operation_id
    rows = [sample(1, 2), sample(100, 0.5)]
    raw["transfer"] = [rows[0]]
    report = make_report(
        record.model_copy(update={"plan": plan, "operation_id": request.operation_id}), raw
    )
    slot = AnalysisSlot.model_validate(
        {
            **dict(template),
            "plan": plan,
            "evidence": evidence(report),
            "ac": AcGainDefinition(reference_frequency_hz=1, bandwidth_drop_db=3),
            "scalars": {"gain": ScalarSelector(kind="voltage_gain_db", frequency_hz=1)},
            "crossings": {"unity": "unity_gain_frequency", "bw": "bandwidth"},
        }
    )
    cached = {
        "execution_id": request.operation_id,
        "plan_sha256": plan.plan_sha256,
        "result_content_sha256": result_digest(report),
        "reuse": "same_id",
    }
    monkeypatch.setattr(ExperimentCache, "lookup", lambda *args, **kwargs: cached)
    combined = AsyncMock(return_value=(report, rows))
    monkeypatch.setattr(
        "cadence_mcp_bridge.prelayout_analysis._capture_retained_transfer", combined
    )
    transport = NativeAnalysisTransport(Mock(), {}, {})
    result = asyncio.run(transport._observe(slot, native, request, submit=False))
    assert result.status == "SUCCEEDED" and result.metrics["unity"] == pytest.approx(10)
    assert result.metrics["gain"] == pytest.approx(6.0206) and 1 < result.metrics["bw"] < 10
    combined.assert_awaited_once_with(native, request.operation_id, plan.plan_sha256)
    native.provider.report_result.assert_not_awaited()
