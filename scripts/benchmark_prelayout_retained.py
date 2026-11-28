"""Compare complete retained reads and compact snapshot reads on identical pinned OTA records."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from cadence_mcp_bridge.domain_provisioning import _closed_document
from cadence_mcp_bridge.prelayout_metrics import _wire, response_size
from cadence_mcp_bridge.prelayout_retained import RetainedCatalog, RetainedSnapshot
from cadence_mcp_bridge.research_adapters import DeviceOpMeasurement
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.result_reports import REPORT_LIMIT, ResultReport, report_view


def legacy(catalog: RetainedCatalog) -> dict[str, Any]:
    rows = []
    for leaf in (catalog.dc, catalog.ac, catalog.op):
        raw = _read_op_artifact(leaf.path, leaf.sha256, limit=REPORT_LIMIT)
        _closed_document(raw)
        rows.append(raw)
    return {
        "dc": report_view(ResultReport.model_validate_json(rows[0])),
        "ac": report_view(ResultReport.model_validate_json(rows[1])),
        "op": DeviceOpMeasurement.model_validate_json(rows[2]).model_dump(mode="json"),
    }


def run(
    root: Path, complete_digests: tuple[str, str], op_sha256: str, catalog_path: Path,
    repeats: int, focus: str,
) -> dict[str, Any]:
    if not 1 <= repeats <= 1000:
        raise ValueError("repeats must be 1..1000")
    paths: dict[str, Any] = {}
    historical = {}
    for mode, digest in zip(("dc", "ac"), complete_digests, strict=True):
        folder = root / mode / "actual"
        raw = _read_op_artifact(folder / "complete.private.json", digest, limit=REPORT_LIMIT)
        receipt = json.loads(raw)
        if receipt["read_only"] is not False:
            raise ValueError("initial execution receipt required")
        report_path = folder / "report.private.json"
        report = ResultReport.model_validate_json(
            _read_op_artifact(report_path, receipt["report_sha256"], limit=REPORT_LIMIT)
        )
        if (report.operation_id, report.plan.plan_sha256, report.execution_input_sha256) != (
            receipt["operation_id"], receipt["plan_sha256"], receipt["execution_input_sha256"],
        ):
            raise ValueError("original record identity differs")
        paths[mode] = {"path": str(report_path), "sha256": receipt["report_sha256"]}
        tools = Counter(json.loads(p.read_bytes())["tool"] for p in folder.glob("mcp-*.json"))
        lookups = Counter(json.loads(p.read_bytes())["tool"]
                          for p in (folder / "lookup").glob("mcp-*.json"))
        historical[mode] = {
            "execution_id": report.operation_id,
            "retained_mcp_calls": dict(tools), "retained_same_id_lookup_calls": dict(lookups),
            "solver_wall_ns": None,
        }
    op_path = root / "op-verified-private" / "op-projected.private.json"
    paths["op"] = {"path": str(op_path), "sha256": op_sha256}
    data = _wire({"schema_version": 1, **paths, "focus_paths": [focus]})
    digest = hashlib.sha256(data).hexdigest()
    if catalog_path.exists():
        if catalog_path.read_bytes() != data:
            raise ValueError("catalog exists with different content")
    else:
        with catalog_path.open("xb") as stream:
            stream.write(data)
    catalog = RetainedCatalog.model_validate_json(data)
    snapshot = RetainedSnapshot(catalog_path, digest)
    startup = snapshot.meter.snapshot()
    sampled: dict[str, list[int]] = {k: [] for k in ("separate_full", "snapshot_compact",
                                                     "snapshot_full", "unchanged")}
    sizes = {}
    select = {
        "separate_full": lambda: legacy(catalog),
        "snapshot_compact": snapshot.read,
        "snapshot_full": lambda: snapshot.read(detail="full"),
        "unchanged": lambda: snapshot.read(if_snapshot=snapshot.snapshot_id),
    }
    # Interleave the paths and reverse each alternate iteration to reduce warm-up bias.
    for i in range(repeats):
        for variant in (list(select) if i % 2 == 0 else list(reversed(select))):
            start = perf_counter_ns()
            payload = select[variant]()
            rendered = _wire(payload)
            sampled[variant].append(perf_counter_ns() - start)
            sizes[variant] = response_size(json.loads(rendered))
    old = legacy(catalog)
    full = snapshot.read(detail="full")
    assert {key: full[key] for key in old} == old
    compact = snapshot.read()
    for mode in ("dc", "ac"):
        assert compact[mode]["execution_id"] == old[mode]["report"]["operation_id"]
        assert compact[mode]["metrics"] == [
            {k: v for k, v in row.items() if v is not None}
            for row in old[mode]["report"]["metrics"]
        ]
    assert compact["focus_op"] == [
        {k: v for k, v in row.items() if v is not None}
        for row in old["op"]["measurements"] if row["instance_path"] == focus
    ]
    leaf_bytes = sum(p.path.stat().st_size for p in (catalog.dc, catalog.ac, catalog.op))
    return {
        "catalog_sha256": digest, "historical": historical, "repeats": repeats,
        "new_spectre_starts": 0, "new_ocean_starts": 0, "new_reservations": 0,
        "remote_calls": 0, "snapshot_startup": startup,
        "measurements": {
            k: {"median_host_wall_ns": statistics.median(times),
                "hashed_content_bytes_per_read": leaf_bytes if k == "separate_full" else 0,
                **sizes[k]} for k, times in sampled.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="retained case directory containing dc/ac actual")
    parser.add_argument("--dc-complete", required=True)
    parser.add_argument("--ac-complete", required=True)
    parser.add_argument("--op-sha256", required=True)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--focus", required=True)
    parser.add_argument("--repeats", type=int, default=51)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = run(args.root.resolve(), (args.dc_complete, args.ac_complete), args.op_sha256,
                     args.catalog or Path(tmp) / "catalog.json", args.repeats, args.focus)
        print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
