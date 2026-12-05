"""Normal generation and independent retained-data verification, without a live license."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from test_m2_inverter import fixture
from test_research_bench import _definition
from test_research_circuit import raw_block_netlist

from cadence_mcp_bridge.research_bench import (
    BenchNetlistConditions,
    plan_research_bench,
    render_research_bench,
    verify_research_bench_netlist,
)
from cadence_mcp_bridge.research_circuit import ResearchCircuit, plan_owned_mos_block
from cadence_mcp_bridge.research_tran_vector import (
    TranVectorPlan,
    measure_vector,
    read_vector,
    render_reader,
)
from cadence_mcp_bridge.research_transient import ResearchTransientQuery
from cadence_mcp_bridge.variable_contracts import canonical_digest


def test_hierarchical_primitives_and_pulsed_bench() -> None:
    base, frame = fixture()
    section = frame.split(b'DEVICE|"analogLib"|"cap"|', 1)[1].split(b"COMPLETE", 1)[0]
    cap = b'DEVICE|"analogLib"|"cap"|' + section
    primitive = frame.replace(
        b"COMPLETE\n",
        b"".join(
            cap.replace(b'"cap"', b'"' + master + b'"')
            .replace(b"capacitor", model)
            .replace(b'"c"|', b'"' + key + b'"|')
            .replace(b"capacitance", unit)
            for master, model, key, unit in [
                (b"res", b"resistor", b"r", b"resistance"),
                (b"idc", b"isource", b"idc", b"current"),
            ]
        )
        + b"COMPLETE\n",
    ).replace(b'"instData"', b'"baseCellData"')
    cdf = sha256(primitive).hexdigest()
    data = _definition().model_dump(mode="json")
    dut = next(c for c in data["circuits"] if c["name"] == data["dut"])
    for n, kind, k, value in (
        ("C1", "capacitor", "capacitance_f", "1e-12"),
        ("R1", "resistor", "resistance_ohm", "1000"),
        ("I1", "current", "dc_a", "-1e-6"),
    ):
        dut["instances"].append(
            {
                "name": n,
                "kind": kind,
                k: value,
                "primitive_cdf_sha256": cdf,
                "placement": {"origin": {"x": str(len(dut["instances"]) * 2), "y": "4"}},
                "links": [{"terminal": "PLUS", "net": "vout"}, {"terminal": "MINUS", "net": "vss"}],
            }
        )
    bench = next(c for c in data["circuits"] if c["name"] == data["bench"])
    pulse = next(i for i in bench["instances"] if i["name"] == "VIN")
    pulse.update(dc_variable=None, dc_v="0")
    data.update(
        analyses=[
            {"kind": "tran", "temperature_c": "27", "stop_s": "200e-9", "max_step_s": "1e-9"}
        ],
        measurements=[],
    )
    definition = ResearchCircuit.model_validate_json(json.dumps(data))
    dutplan = plan_owned_mos_block(
        definition,
        expected_binding=base.binding,
        expected_definition_sha256=canonical_digest(definition),
        output_library="OwnedBlock",
    )
    plan = plan_research_bench(
        definition,
        dutplan,
        expected_definition_sha256=canonical_digest(definition),
        expected_dut_plan_sha256=canonical_digest(dutplan),
        primitive_cdf_sha256=cdf,
    )
    emitted = render_research_bench(
        plan,
        dutplan,
        {base.cdf_frame_sha256: frame, cdf: primitive},
        expected_plan_sha256=canonical_digest(plan),
        owned_library_path="/tmp/OwnedBlock",
    )
    for component in ["I1", "R1", "C1", "VIN"]:
        assert component in emitted.generate and component in emitted.reopen
    assert 'm2BlockEffective(inst "per"' in emitted.reopen
    raw = raw_block_netlist().replace(
        b"ends Dut",
        b"C1 (vout vss) capacitor c=1p\n"
        b"R1 (vout vss) resistor r=1K\n"
        b"I1 (vout vss) isource dc=-1u type=dc\n"
        b"ends Dut",
    )
    ends = (
        b"DUT (vin vout vdd 0) Dut\n"
        b"VDD (vdd 0) vsource type=dc dc=1\n"
        b"VIN (vin 0) vsource type=pulse dc=0 val0=0 val1=1 period=150n delay=10n "
        b"rise=100p fall=100p width=65n\n"
        b"CL (vout 0) capacitor c=1p\n"
        b"tran tran stop=200n maxstep=1n\n"
    )
    conditions = BenchNetlistConditions(
        parameters={},
        includes=(),
        analyses=(("tran", "stop=200n maxstep=1n"),),
        fixed_top_level=("global 0",),
    )

    def verify(full: bytes) -> object:
        return verify_research_bench_netlist(
            plan,
            dutplan,
            full,
            raw,
            expected_plan_sha256=canonical_digest(plan),
            expected_netlist_sha256=sha256(full).hexdigest(),
            expected_dut_netlist_sha256=sha256(raw).hexdigest(),
            conditions=conditions,
            expected_conditions_sha256=canonical_digest(conditions),
        )

    verify(raw + ends)
    for old, new in (
        (b"c=1p\nR1", b"c=2p\nR1"),
        (b"r=1K", b"r=1K m=2"),
        (b"I1 (vout vss)", b"I1 (vss vout)"),
        (b"rise=100p", b"rise=150p"),
    ):
        with pytest.raises(ValueError):
            verify((raw + ends).replace(old, new))


def test_full_rate_artifact_retains_an_excursion_between_display_samples(tmp_path: Path) -> None:
    plan = TranVectorPlan.model_validate_json(
        json.dumps(
            {
                "operation_id": "37d73cf2-9d7f-45d7-b58e-84c510519beb",
                "expected_plan_sha256": "1" * 64,
                "psf_tree_sha256": "2" * 64,
                "executed_input_sha256": "3" * 64,
                "terminal_receipt_sha256": "4" * 64,
                "signals": [{"signal_id": "out", "voltage_node": "/out"}],
            }
        )
    )
    src = render_reader(plan)
    assert "drGetElem" in src and 'openResults("./psf")' in src and "65536" in src
    axis = range(513)
    raw = (
        "PAPER_TRAN_V1|"
        + canonical_digest(plan)
        + "|out\n"
        + "".join(f"{i}\t{i}\t{int(i != 503)}\n" for i in axis)
        + "END|513\n"
    ).encode()
    p = tmp_path / "samples.tsv"
    p.write_bytes(raw)
    query = ResearchTransientQuery.model_validate_json(
        json.dumps(
            {
                "operation_id": plan.operation_id,
                "expected_plan_sha256": plan.expected_plan_sha256,
                "window": {"start_s": 0, "stop_s": 512, "maximum_gap_s": 1},
                "signals": ["out"],
                "maximum_display_points": 2,
                "settling": {
                    "signal": "out",
                    "target_v": 1,
                    "tolerance_v": 0.01,
                    "minimum_hold_s": 2,
                },
            }
        )
    )
    result = measure_vector(plan, query, p, sha256(raw).hexdigest())
    assert result["original_samples"] == 513 and len(result["signals"]["out"]["points"]) == 2
    assert result["measurements"]["settling"]["value"] > 503
    for bad in (
        raw.replace(b"END|513", b"END|512"),
        raw.replace(b"502\t502\t", b"499\t502\t"),
        raw.replace(b"503\t503\t0", b"503\t503\t1e9999"),
    ):
        with pytest.raises(ValueError):
            read_vector(plan, bad, sha256(bad).hexdigest())
