"""Bind a separately collected DC frame to the original terminal extraction failure."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

from cadence_mcp_bridge.generic_schematic_collector import (
    CollectorBinding,
    ExtractionFailure,
    collector_artifacts,
)
from cadence_mcp_bridge.generic_schematic_collector_site import (
    CollectorEnrollment,
    persist_collection,
)
from cadence_mcp_bridge.generic_schematic_psf import GenericSolveBinding
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.variable_contracts import VariableModel


class DcExtractionRecovery(VariableModel):
    paid_custody: ReportLeaf
    independent_receipt: ReportLeaf
    spectre_log: ReportLeaf
    stock_reader: ReportLeaf
    stock_frame: ReportLeaf


def verify_recovery(
    packet: DcExtractionRecovery,
    enrollment: CollectorEnrollment,
    case: GenericSchematicCase,
    request: dict[str, Any],
    root: Path,
) -> dict[str, Any]:
    op = enrollment.native_operation_id
    paid = leaf_bytes(packet.paid_custody)
    (row,) = (r for r in json.loads(paid)["rows"] if r["op"] == op)
    events = row["events"]
    (reservation,) = row["records"]
    intent, committed = reservation
    if (
        request["stage"] != "solve_dc"
        or not row["job"]
        or [event[0] for event in events]
        != ["RESERVED", "DISPATCHED", "RUNNING", "EXTRACTING", "EXTRACTION_FAILED"]
        or committed["operation_id"] != op
        or intent["operation_id"] != op
        or intent["binding"]["plan_sha256"] != enrollment.plan_sha256
        or intent["binding"]["runner_sha256"] != enrollment.runtime_sha256
        or row["leaves"]["spectre.log"] != packet.spectre_log.sha256
    ):
        raise ValueError("original DC reservation, extraction history or solver custody mismatch")
    log = leaf_bytes(packet.spectre_log)
    if (
        b"Convergence achieved" not in log
        or b"dcOpInfo: writing operating point" not in log
        or not re.search(rb"(?m)^spectre completes with 0 errors?,", log)
    ):
        raise ValueError("original Spectre DC analysis did not complete successfully")
    failure = ExtractionFailure(
        native_phase="EXTRACTION_FAILED",
        terminal_sha256=events[-1][1],
        extracting_sha256=events[-2][1],
        spectre_log_sha256=packet.spectre_log.sha256,
        stock_frame_sha256=packet.stock_frame.sha256,
        stock_reader_sha256=packet.stock_reader.sha256,
    )
    original = leaf_bytes(packet.independent_receipt)
    receipt = json.loads(original)
    if receipt.get("recovery") != failure.model_dump(mode="json") or receipt.get("read_id") != str(
        uuid5(UUID(op), "recover-dc-extraction")
    ):
        raise ValueError("missing independent read of the original failed extraction")
    binding = GenericSolveBinding(
        case_sha256=case.acquisition_sha256,
        stage_operation_id=request["operation_id"],
        native_operation_id=op,
        analysis="dc",
        input_sha256=row["leaves"]["input.scs"],
        psf_tree_sha256=row["leaves"]["psf"],
        plan_sha256=enrollment.plan_sha256,
    )
    authority = CollectorBinding(
        **enrollment.model_dump(include=set(CollectorBinding.model_fields)),
        terminal_sha256=failure.terminal_sha256,
    )
    evidence = collector_artifacts(
        case, binding, authority, jobs_root=enrollment.jobs_root, original_receipt=original
    )
    evidence.update(
        paid_custody=paid,
        spectre_log=log,
        stock_reader=leaf_bytes(packet.stock_reader),
        stock_frame=leaf_bytes(packet.stock_frame),
    )
    answer = {
        k: request[k]
        for k in ("stage", "operation_id", "site_sha256", "case_sha256", "predecessor_sha256")
    }
    return persist_collection(
        root,
        dict(answer, artifacts={}, detail="independent_dc_psf_read_after_EXTRACTION_FAILED"),
        evidence,
    )
