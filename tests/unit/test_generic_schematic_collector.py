"""Pin the native collection transport and scoped no-replay interface without launching EDA."""

import base64
import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid5

import pytest

from cadence_mcp_bridge.generic_schematic_collector import (
    CollectorBinding,
    ExtractionFailure,
    collector_artifacts,
    collector_program,
)
from cadence_mcp_bridge.generic_schematic_collector_site import CollectorEnrollment
from cadence_mcp_bridge.generic_schematic_psf import GenericSolveBinding, build_reader
from cadence_mcp_bridge.generic_schematic_recovery import DcExtractionRecovery, verify_recovery
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase, digest
from cadence_mcp_bridge.prelayout_retained import ReportLeaf


def test_stock_collection_custody_and_terminal_do_not_transfer_to_another_operation(tmp_path):
    sample = (
        Path(__file__).resolve().parents[2]
        / "docs/examples/generic-schematic/common-source-r2.json"
    )
    case = GenericSchematicCase.model_validate_json(sample.read_bytes())
    jobs = "/opt/fixture/jobs"
    raw = b"fixture-only staged input"
    b = GenericSolveBinding(
        case_sha256=case.acquisition_sha256,
        stage_operation_id=str(uuid5(UUID(case.operation_id), "solve_dc")),
        native_operation_id="c996aa78-df14-49e9-851b-36173349f37f",
        analysis="dc",
        input_sha256=hashlib.sha256(raw).hexdigest(),
        psf_tree_sha256="7" * 64,
        plan_sha256="6" * 64,
    )
    a = CollectorBinding(
        runtime_sha256="1" * 64,
        provider_sha256="2" * 64,
        active_route_count=47,
        terminal_sha256="3" * 64,
        source_cell_sha256="4" * 64,
        state_sha256="5" * 64,
        analysis_id="fixture-dc",
    )
    reader = build_reader(case, b, jobs_root=jobs)
    wire = collector_program(
        case, b, a, jobs_root=jobs, runtime_loader=b"fixture_loader", lookup_only=True
    )
    assert b'sha(canonical(ev[-1]))==a["terminal_sha256"]' in wire
    assert b'rt.gate.storage.tree(io,fd,"psf",[0])[2]' in wire
    assert b'if p["lookup"]:return' in wire
    assert b'["spectre"]' not in wire
    picks = sorted({s for r in case.rules if r.analysis == "dc" for s in r.signals})
    frame = (
        "GS_PSF_V1|"
        + digest([b.model_dump(mode="json"), picks])
        + "\nS|/XCORE/MAMP:id|A\nS|/vout|V\nR|0|.00004|.6\nEND|1\n"
    ).encode()
    receipt = dict(
        status="succeeded",
        solution=b.model_dump(mode="json"),
        authority=a.model_dump(mode="json"),
        terminal_sha256=a.terminal_sha256,
        reader_sha256=hashlib.sha256(reader).hexdigest(),
        frame=base64.b64encode(frame).decode(),
        input=base64.b64encode(raw).decode(),
    )

    def collect(r):
        return collector_artifacts(
            case, b, a, jobs_root=jobs, original_receipt=json.dumps(r).encode()
        )

    out = collect(receipt)
    assert out["raw_frame"] == frame and out["input"] == raw
    assert json.loads(out["psf"])["psf_tree_sha256"] == b.psf_tree_sha256
    for changed in (
        dict(terminal_sha256="9" * 64),
        dict(reader_sha256="9" * 64),
        dict(input=base64.b64encode(b"other").decode()),
        dict(status="absent"),
    ):
        with pytest.raises(ValueError):
            collect(receipt | changed)

    def leaf(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        return ReportLeaf(path=path, sha256=hashlib.sha256(data).hexdigest())

    log = leaf(
        "spectre.log",
        b"Convergence achieved\ndcOpInfo: writing operating point\n"
        b"spectre completes with 0 errors, 0 warnings\n",
    )
    orig_reader = leaf("stock.ocn", b"stock")
    orig_frame = leaf("stock.frame", b"incomplete")
    failure = ExtractionFailure(
        native_phase="EXTRACTION_FAILED",
        terminal_sha256=a.terminal_sha256,
        extracting_sha256="8" * 64,
        spectre_log_sha256=log.sha256,
        stock_reader_sha256=orig_reader.sha256,
        stock_frame_sha256=orig_frame.sha256,
    )
    recovery = receipt | {
        "recovery": failure.model_dump(),
        "read_id": str(uuid5(UUID(b.native_operation_id), "recover-dc-extraction")),
    }
    intent = {
        "operation_id": b.native_operation_id,
        "binding": {"plan_sha256": b.plan_sha256, "runner_sha256": a.runtime_sha256},
    }
    row = {
        "op": b.native_operation_id,
        "job": True,
        "records": [[intent, {"operation_id": b.native_operation_id}]],
        "events": [
            [s, "8" * 64 if s == "EXTRACTING" else a.terminal_sha256, None]
            for s in ("RESERVED", "DISPATCHED", "RUNNING", "EXTRACTING", "EXTRACTION_FAILED")
        ],
        "leaves": {
            "psf": b.psf_tree_sha256,
            "input.scs": b.input_sha256,
            "spectre.log": log.sha256,
        },
    }

    def witness(**over):
        raw = json.dumps({"rows": [row | over]}).encode()
        return leaf("witness-" + hashlib.sha256(raw).hexdigest()[:12], raw)

    rec = DcExtractionRecovery(
        paid_custody=witness(),
        independent_receipt=leaf("recovery.json", json.dumps(recovery).encode()),
        spectre_log=log,
        stock_reader=orig_reader,
        stock_frame=orig_frame,
    )
    en = CollectorEnrollment.model_validate(
        dict(
            schema_version=1,
            context={
                "settings": tmp_path / "settings",
                "context_id": "fixture",
                "context_sha256": "1" * 64,
            },
            runtime_loader=orig_reader,
            native_operation_id=b.native_operation_id,
            case_sha256=b.case_sha256,
            plan_sha256=b.plan_sha256,
            jobs_root=jobs,
            **a.model_dump(exclude={"terminal_sha256"}),
        )
    )
    request = dict(
        stage="solve_dc",
        operation_id=b.stage_operation_id,
        case_sha256=b.case_sha256,
        site_sha256="a" * 64,
        predecessor_sha256=None,
    )
    assert (
        verify_recovery(rec, en, case, request, tmp_path)["detail"]
        == "independent_dc_psf_read_after_EXTRACTION_FAILED"
    )
    for fields, pattern in [
        (
            {"independent_receipt": leaf("wrong.json", json.dumps(receipt).encode())},
            "independent read",
        ),
        ({"paid_custody": witness(events=row["events"][:-1])}, "extraction history"),
        ({"paid_custody": witness(leaves=row["leaves"] | {"psf": "9" * 64})}, "scope or terminal"),
    ]:
        with pytest.raises(ValueError, match=pattern):
            verify_recovery(rec.model_copy(update=fields), en, case, request, tmp_path)
