import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid5

import pytest

from cadence_mcp_bridge.generic_schematic_evidence import GenericTraceFrame, measure_frame
from cadence_mcp_bridge.generic_schematic_psf import (
    GenericSolveBinding,
    build_reader,
    export_results,
)
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase, digest


def fixture(kind):
    examples = Path(__file__).resolve().parents[2] / "docs/examples/generic-schematic"
    spec = GenericSchematicCase.model_validate_json(
        (examples / "common-source-r2.json").read_bytes()
    )
    original = b"test-only-used-input"
    bind = GenericSolveBinding(
        case_sha256=spec.acquisition_sha256,
        stage_operation_id=str(uuid5(UUID(spec.operation_id), "solve_" + kind)),
        native_operation_id="f62123ff-ddec-4f3b-b081-1bcb0b068f07",
        analysis=kind,
        input_sha256=hashlib.sha256(original).hexdigest(),
        psf_tree_sha256="7" * 64,
        plan_sha256="6" * 64,
    )
    return spec, bind, original


@pytest.mark.parametrize("kind", ["dc", "ac"])
def test_fixed_reader_and_bound_export(kind):
    case, binding, deck = fixture(kind)
    root = "/opt/site/jobs"
    script = build_reader(case, binding, jobs_root=root)
    assert f"{root}/{binding.native_operation_id}/work/psf".encode() in script
    pins = sorted({s for r in case.rules if r.analysis == kind for s in r.signals})
    header = "GS_PSF_V1|" + digest([binding.model_dump(mode="json"), pins])
    if kind == "dc":
        assert b'"XCORE.MAMP:id"' in script and b'"dcOpInfo-info"' in script
        body = "S|/XCORE/MAMP:id|A\nS|/vout|V\nR|0|0.00002|0.6\nEND|1\n"
    else:
        assert b"imag(sample)" in script and b"drGetElem(x k)==t0" in script
        body = "S|/vin|V\nS|/vout|V\nR|1000|1|0|-2|0\nR|1e6|1|0|-.1|.2\nEND|2\n"
    raw = (header + "\n" + body).encode("ascii")
    args = dict(
        jobs_root=root, reader_sha256=hashlib.sha256(script).hexdigest(), executed_input=deck
    )
    output = export_results(case, binding, raw_frame=raw, **args)
    custody = json.loads(output["psf"])
    assert custody["frame_sha256"] == hashlib.sha256(raw).hexdigest()
    assert custody["trace_sha256"] == hashlib.sha256(output["trace"]).hexdigest()
    assert all(
        m.passed
        for m in measure_frame(GenericTraceFrame.model_validate_json(output["trace"]), case.rules)
    )
    for wrong in (
        raw[:-1],
        raw.replace(b"END", b"END|2"),
        raw.replace(b"/vout", b"/vin"),
        raw.replace(header.encode(), b"x"),
    ):
        with pytest.raises(ValueError):
            export_results(case, binding, raw_frame=wrong, **args)
    with pytest.raises(ValueError):
        export_results(case, binding, raw_frame=raw, **{**args, "executed_input": b"wrong"})
    for bad in ("/tmp/../../opt", '/tmp/ocean")'):
        with pytest.raises(ValueError):
            build_reader(case, binding, jobs_root=bad)
