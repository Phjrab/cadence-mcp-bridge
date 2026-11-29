"""Read one fixed, operator-pinned DC/AC/OP snapshot via CLI or isolated MCP stdio."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter

from cadence_mcp_bridge.domain_provisioning import _closed_document
from cadence_mcp_bridge.operator_operations import OperationRejected
from cadence_mcp_bridge.prelayout_metrics import CostMeter, _wire, compact_report
from cadence_mcp_bridge.research_adapters import DeviceOpMeasurement
from cadence_mcp_bridge.research_measurements import DevicePath, _read_op_artifact
from cadence_mcp_bridge.result_reports import REPORT_LIMIT, ResultReport, report_view
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel

_DIGEST = TypeAdapter(Digest)


class ReportLeaf(VariableModel):
    path: Path
    sha256: Digest


def leaf_bytes(leaf: ReportLeaf) -> bytes:
    return _read_op_artifact(leaf.path, leaf.sha256, limit=1 << 20)


class RetainedCatalog(VariableModel):
    schema_version: Literal[1]
    dc: ReportLeaf
    ac: ReportLeaf
    op: ReportLeaf
    focus_paths: Annotated[tuple[DevicePath, ...], Field(min_length=1, max_length=8)]


def _same_circuit(report: ResultReport) -> tuple[object, ...]:
    plan, conditions = report.plan, report.analysis_conditions
    return (
        plan.request.design_id, plan.request.values, plan.resource_domain_sha256, plan.ledger_ref,
        plan.pdk_sha256, plan.design_sha256, plan.runner_sha256, plan.environment_sha256,
        conditions.source_tree_sha256, conditions.ade_state_tree_sha256,
        conditions.model_file_sha256,
    )


class RetainedSnapshot:
    """The process holds the verified immutable bytes, never follows a later replacement."""

    def __init__(self, path: Path, sha256: str):
        self.meter = CostMeter()
        self.meter.charge()  # This read-only process has observed zero native effects.
        _DIGEST.validate_python(sha256)
        with self.meter.phase("source"):
            catalog = RetainedCatalog.model_validate_json(
                self._read(path.absolute(), sha256, 16384)
            )
            raw = [
                self._read(leaf.path, leaf.sha256, REPORT_LIMIT)
                for leaf in (catalog.dc, catalog.ac, catalog.op)
            ]
        with self.meter.phase("extract"):
            dc, ac = (ResultReport.model_validate_json(r) for r in raw[:2])
            op = DeviceOpMeasurement.model_validate_json(raw[2])
            if (dc.plan.analysis, ac.plan.analysis) != ("dc", "ac") or (
                _same_circuit(dc) != _same_circuit(ac) or dc.operation_id == ac.operation_id
            ):
                raise OperationRejected("retained_pair_circuit_mismatch")
            if (dc.operation_id, dc.plan.plan_sha256, dc.execution_input_sha256) != (
                op.operation_id, op.plan_sha256, op.execution_input_sha256,
            ):
                raise OperationRejected("retained_op_dc_mismatch")
            identities = {(r.instance_path, r.field) for r in op.measurements}
            if len(identities) != len(op.measurements) or (
                len(set(catalog.focus_paths)) != len(catalog.focus_paths)
                or not set(catalog.focus_paths).issubset({r.instance_path for r in op.measurements})
            ):
                raise OperationRejected("retained_op_focus_mismatch")
            focus = [r.model_dump(mode="json", exclude_none=True) for r in op.measurements
                     if r.instance_path in catalog.focus_paths]
        with self.meter.phase("report"):
            self.full = _wire({
                "dc": report_view(dc), "ac": report_view(ac), "op": op.model_dump(mode="json"),
            })
            self.compact = _wire({
                "status": "SUCCEEDED", "dc": compact_report(dc), "ac": compact_report(ac),
                "focus_op": focus, "total_op_rows": len(op.measurements),
                "artifacts": {name: getattr(catalog, name).sha256 for name in ("dc", "ac", "op")},
                "verification": "operator_pinned_retained_records",
                "new_simulations": 0, "new_reservations": 0, "new_extractions": 0,
            })
            self.snapshot_id = hashlib.sha256(self.compact).hexdigest()
            self.full_id = hashlib.sha256(self.full).hexdigest()
            self.meter.charge(hashed_bytes=len(self.compact) + len(self.full), cache_misses=1)

    def _read(self, path: Path, digest: str, limit: int) -> bytes:
        raw = _read_op_artifact(path, digest, limit=limit)
        self.meter.charge(hashed_bytes=len(raw))
        _closed_document(raw, max_bytes=limit)
        return raw

    def read(
        self, *, detail: Literal["compact", "full"] = "compact",
        if_snapshot: str | None = None,
    ) -> dict[str, Any]:
        meter = CostMeter()
        meter.charge(cache_hits=1)
        if if_snapshot is not None:
            _DIGEST.validate_python(if_snapshot)
        if detail not in ("compact", "full"):
            raise OperationRejected("retained_detail_invalid")
        selected = self.snapshot_id if detail == "compact" else self.full_id
        with meter.phase("report"):
            if if_snapshot == selected:
                reply = {"status": "UNCHANGED"}
            else:
                reply = json.loads(self.compact if detail == "compact" else self.full)
        return {"snapshot_sha256": selected, **reply, "cost": meter.snapshot()}


def serve(snapshot: RetainedSnapshot) -> None:
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer("cadence-prelayout-retained")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
    def cadence_prelayout_retained_measurements(
        detail: Literal["compact", "full"] = "compact", if_snapshot: Digest | None = None,
    ) -> dict[str, Any]:
        """Read the pinned DC, AC and transistor measurements; pass last digest to poll."""
        return snapshot.read(detail=detail, if_snapshot=if_snapshot)

    server.run(transport="stdio")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--stdio", action="store_true")
    parser.add_argument("--detail", choices=["full", "compact"], default="compact")
    parser.add_argument("--if-snapshot")
    args = parser.parse_args()
    snapshot = RetainedSnapshot(args.catalog, args.sha256)
    if args.stdio:
        serve(snapshot)
    else:
        print(json.dumps(snapshot.read(detail=args.detail, if_snapshot=args.if_snapshot),
                         ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    main()
