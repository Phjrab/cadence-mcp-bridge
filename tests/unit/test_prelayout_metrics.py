"""Host reporting and cross-operation reuse must never cause another native admission."""

import hashlib
import json
from uuid import uuid4

import pytest
from test_result_reports import configured, make_report, operator, operator_base, seed

from cadence_mcp_bridge.operator_operations import OperationRejected
from cadence_mcp_bridge.prelayout_metrics import (
    CostMeter,
    ExperimentCache,
    ExperimentEvidence,
    compact_report,
    response_size,
)
from cadence_mcp_bridge.prelayout_retained import RetainedSnapshot
from cadence_mcp_bridge.result_reports import conditions_digest

__all__ = ["configured", "operator", "operator_base"]


def evidence(report):
    pins = {k: "1" * 64 for k in ExperimentEvidence.model_fields if k.endswith("_sha256")}
    pins.update(
        effective_input_sha256=report.execution_input_sha256,
        report_conditions_sha256=conditions_digest(report),
        resource_domain_sha256=report.plan.resource_domain_sha256,
    )
    return ExperimentEvidence(**pins, ledger_ref=report.plan.ledger_ref)


def test_meter_distinguishes_measured_and_estimated_tokens():
    meter = CostMeter()
    with pytest.raises(ValueError), meter.phase("source"):
        meter.charge(hashed_bytes=-1)
    meter.charge(remote_calls=2, hashed_bytes=100, retry_reason="lost_response")
    actual = meter.snapshot()
    assert actual["counts"]["remote_calls"] == 2
    assert actual["retry_reasons"] == {"lost_response": 1}
    assert actual["phase_ns"]["source"] >= 0 and "simulate" not in actual["phase_ns"]
    proxy = response_size({"결과": "측정"})
    assert proxy["response_utf8_bytes"] > proxy["response_characters"]
    assert proxy["actual_output_tokens"] is None
    assert response_size("abcdef", actual_output_tokens=3)["actual_output_tokens"] == 3


async def test_reuse_requires_same_electrical_experiment_and_preserves_identity(configured):
    native, record, raw = seed(configured)
    report = make_report(record, raw)
    proof = evidence(report)
    cache = ExperimentCache(native.lifecycle.store)
    plan, original = record.plan.plan_sha256, record.operation_id
    assert cache.lookup(original, proof, expected_plan_sha256=plan) is None
    await cache.capture_result(native, original, plan, proof)
    await cache.capture_result(native, original, plan, proof)
    native.provider.report_result.assert_awaited()
    native.provider.report_result.reset_mock()
    before = cache.store.path.read_bytes()
    same = cache.lookup(original, proof, expected_plan_sha256=plan)
    assert same["reuse"] == "same_id" and same["execution_id"] == original
    assert same["new_simulations"] == same["new_reservations"] == 0
    next_id = str(uuid4())
    # A new display revision has its own independently verified readback and actual netlist.
    new = proof.model_copy(update={
        "saved_dut_sha256": "2" * 64, "reopened_dut_sha256": "2" * 64,
        "netlisted_dut_sha256": "2" * 64, "save_receipt_sha256": "3" * 64,
        "reopen_receipt_sha256": "4" * 64, "netlist_receipt_sha256": "5" * 64,
    })
    equivalent = cache.lookup(next_id, new, expected_plan_sha256="2" * 64)
    assert equivalent["reuse"] == "identical_experiment"
    assert equivalent["original_evidence_sha256"] != equivalent["requested_evidence_sha256"]
    assert equivalent["execution_id"] == original
    for key in ("effective_input_sha256", "electrical_topology_sha256",
                "applied_device_values_sha256", "model_closure_corner_sha256",
                "simulator_version_sha256", "solver_options_sha256",
                "metric_definitions_sha256", "report_conditions_sha256", "resource_domain_sha256"):
        mismatch = new.model_copy(update={key: "9" * 64})
        assert cache.lookup(next_id, mismatch, expected_plan_sha256=plan) is None
    with pytest.raises(OperationRejected, match=".*"):
        cache.lookup(original, new, expected_plan_sha256=plan)
    with pytest.raises(OperationRejected):
        cache.lookup(original, proof, expected_plan_sha256="7" * 64)
    with pytest.raises(ValueError):
        ExperimentEvidence.model_validate({**proof.model_dump(), "reopened_dut_sha256": "a" * 64})
    assert cache.store.path.read_bytes() == before
    native.provider.report_result.assert_not_awaited()
    native.provider.accept.assert_not_awaited()
    # An existing pending ID shadows cached equivalent work, including after restart.
    cache.store.admit_operation(next_id, record.plan, dispatch_intent=True)
    reopened = ExperimentCache(native.lifecycle.store)
    assert reopened.lookup(next_id, proof, expected_plan_sha256=plan) is None


def test_pinned_snapshot_reads_and_poll_keep_exact_values(configured, tmp_path):
    _, record, source = seed(configured)
    dc = make_report(record, source)
    plan = record.plan.model_copy(update={"analysis": "ac"})
    ac_id = str(uuid4())
    ac_record = record.model_copy(update={"operation_id": ac_id, "plan": plan})
    source.update(operation_id=ac_id, plan_sha256=plan.plan_sha256, analysis="ac")
    source["report_conditions"].update(
        analysis_inputs={"analysis": "ac", "start_hz": "100", "stop_hz": "10000",
                         "points_per_decade": 1},
        transfer={"positive_input": "input", "negative_input": None,
                  "positive_output": "output", "negative_output": None,
                  "gain_frequencies_hz": ["1000"]},
    )
    source["transfer"] = [{
        "frequency_hz": 1000.0, "gain_v_per_v": 2.0, "gain_db": 6.0206, "phase_deg": -90.0,
    }]
    ac = make_report(ac_record, source)
    catalog = {"schema_version": 1, "focus_paths": ["/dut/m1"]}
    op_data = {
        "operation_id": dc.operation_id, "plan_sha256": dc.plan.plan_sha256,
        "execution_input_sha256": dc.execution_input_sha256, "registration_sha256": "a" * 64,
        "op_frame_sha256": "b" * 64, "verification_at_read": "LOCAL_OP_PAYLOAD_IDENTITY_ONLY",
        "measurements": [
            {"instance_path": "/dut/m1", "field": "gm", "unit": "S", "value": 0.0,
             "reason": None, "interpretation_reason": None},
            {"instance_path": "/dut/m2", "field": "gm", "unit": "S", "value": None,
             "reason": "field_not_retained", "interpretation_reason": None},
        ],
    }
    def write_leaf(name, raw):
        path = tmp_path / name
        path.write_bytes(raw)
        return {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}

    for name, data in (("dc", dc.model_dump_json()), ("ac", ac.model_dump_json()),
                       ("op", json.dumps(op_data))):
        catalog[name] = write_leaf(name, data.encode())
    pin = write_leaf("catalog", json.dumps(catalog).encode())["sha256"]
    loaded = RetainedSnapshot(tmp_path / "catalog", pin)
    out = loaded.read()
    assert out["focus_op"][0]["value"] == 0 and len(out["focus_op"]) == 1
    assert out["dc"]["metrics"] == compact_report(dc)["metrics"]
    assert loaded.read(if_snapshot=out["snapshot_sha256"])["status"] == "UNCHANGED"
    assert loaded.read(if_snapshot=out["snapshot_sha256"], detail="full")["op"] == op_data
    # In-memory snapshot remains original; no reread of replaced data, next process refuses it.
    (tmp_path / "dc").write_bytes(b"{}")
    assert loaded.read()["dc"] == out["dc"]
    with pytest.raises(OperationRejected):
        RetainedSnapshot(tmp_path / "catalog", pin)
    with pytest.raises(OperationRejected):
        compact_report(ac, baseline=dc)
