import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_generic_measurements import operator, operator_base, reader_for

from cadence_mcp_bridge import generic_measurements
from cadence_mcp_bridge.domain_provisioning import _canonical
from cadence_mcp_bridge.native_runtime import source_assets
from cadence_mcp_bridge.paper_clock_bits import (
    ClockBitPlan,
    project_clock_brackets,
    read_clock_bits,
    render_clock_reader,
)

__all__ = ["operator", "operator_base"]


def clock_plan(count):
    return ClockBitPlan(
        operation_id=str(uuid4()),
        expected_plan_sha256="1" * 64,
        executed_input_sha256="2" * 64,
        psf_tree_sha256="3" * 64,
        terminal_receipt_sha256="4" * 64,
        signals=tuple({"signal_id": s, "voltage_node": "/" + s} for s in ("phi", "bit", "vin")),
        expected_edges=count,
        first_edge_s=3.5e-9,
        period_s=10e-9,
        edge_tolerance_s=1e-10,
        sample_delay_s=1.2e-9,
        maximum_bracket_s=1.1e-9,
        stop_s=count * 10e-9,
        clock_threshold_v=0.5,
        bit_low_max_v=0.2,
        bit_high_min_v=0.8,
    )


def trace(count):
    for index in range(count * 10 + 1):
        cycle, phase = divmod(index, 10)
        yield (index * 1e-9, float(4 <= phase <= 7), float(cycle % 2), cycle / count)


@pytest.mark.parametrize("count", (64, 128))
def test_clocked_capture_reads_original_brackets(count):
    plan = clock_plan(count)
    data = project_clock_brackets(plan, trace(count))
    result = read_clock_bits(plan, data, hashlib.sha256(data).hexdigest())
    assert len(data) < 262144 and result["original_samples"] == count * 10 + 1
    assert [s["bit"] for s in result["samples"]] == [i % 2 for i in range(count)]
    assert result["samples"][-1]["input_v"] == pytest.approx((count - 1) / count)
    assert "drGetElem" in render_clock_reader(plan)


@pytest.mark.parametrize("fault", ("missing", "indeterminate", "extra", "mismatched_time"))
def test_bit_reader_refuses_uncertain_electrical_decisions(fault):
    plan = clock_plan(4)
    rows = list(trace(4))
    if fault == "missing":
        rows = [r for r in rows if not 13e-9 < r[0] < 18e-9]
    if fault == "indeterminate":
        rows[5] = (*rows[5][:2], 0.5, rows[5][3])
    if fault == "extra":
        rows[1] = (rows[1][0], 1, 0, 0)
    if fault == "mismatched_time":
        rows[4] = (2e-9, *rows[4][1:])
    with pytest.raises(ValueError):
        project_clock_brackets(plan, rows)


def test_optional_native_summary_uses_same_registration_as_host(operator):
    ctx, plan, ade, old, op, execution = reader_for(operator, "tran")
    reader = old.model_copy(update={"schema_version": 4, "maximum_samples": 65536})
    old_assets, assets = source_assets(), source_assets(tran_summary=True)
    assert {k for k in old_assets if old_assets[k] != assets[k]} == {"rendering.py", "worker.py"}
    rendering, worker = {}, {}
    exec(compile(assets["rendering.py"], "rendering.py", "exec"), rendering)
    exec(compile(assets["worker.py"], "worker.py", "exec"), worker)
    registration = reader.model_dump(mode="json")
    header = generic_measurements._header(op, plan, reader, execution)
    def hash_bytes(b):
        return hashlib.sha256(b).hexdigest()
    native_reader = rendering["reader"](
        ctx.contracts.environment.paths.job_root,
        "tran",
        registration,
        op,
        plan.plan_sha256,
        execution,
        hash_bytes(_canonical(registration)),
    )
    assert native_reader == generic_measurements.render_reader(
        ctx, plan, ade, reader, op, execution
    )
    frame = (
        header
        + "\n"
        + "".join(
            f"S|{n.logical_id}|20001|0|{ade.inputs.stop_s}|2e-7|2e-7|0|1|0|1|0.5\n"
            for n in reader.nodes
        )
        + "END\n"
    ).encode()
    native = worker["EdaWorker"](
        None,
        SimpleNamespace(digest=hash_bytes, canonical=_canonical),
        SimpleNamespace(**rendering),
        None,
        None,
    )
    native.operation_id = op
    route = {"ade": ade.model_dump(mode="json"), "reader": registration}
    native.frame(frame, plan.model_dump(mode="json"), route, execution)
    result = generic_measurements.project_frame(ctx, plan, ade, reader, op, execution, frame)
    assert result["saved_tran_summary_only"] and "tran_waveforms" not in result
    assert result["transient"][0]["sample_count"] == 20001
    with pytest.raises(ValueError):
        native.frame(
            frame.replace(b"|0.5\n", b"|1.2\n"), plan.model_dump(mode="json"), route, execution
        )
