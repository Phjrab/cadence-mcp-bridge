"""Bounded CLI for an enrolled workflow or replay of its immutable original materials."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from datetime import UTC, datetime
from importlib.metadata import distribution
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING

from cadence_mcp_bridge.errors import BridgeError
from cadence_mcp_bridge.prelayout_metrics import CostMeter, response_size
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.prelayout_timing import FixedCallTrace, trace_fixed_calls, workflow_stage
from cadence_mcp_bridge.prelayout_workflow import (
    Phase,
    PhaseReceipt,
    StageDriver,
    WorkflowJournal,
    WorkflowManifest,
    evaluate,
)

if TYPE_CHECKING:
    from cadence_mcp_bridge.prelayout_workflow_evidence import WorkflowVerifier


class ArchivedDriver:
    def __init__(self, manifest: WorkflowManifest):
        self.manifest = manifest

    def lookup(self, phase: Phase, prior: tuple[PhaseReceipt, ...]) -> PhaseReceipt | None:
        leaf = self.manifest.archive.get(phase)
        if leaf is None:
            return None
        return PhaseReceipt(
            phase=phase,
            operation_id=self.manifest.operation_ids[phase],
            parents=tuple(r.evidence.sha256 for r in prior if r.evidence),
            status="SUCCEEDED",
            evidence=leaf,
        )

    def execute_once(self, phase: Phase, prior: tuple[PhaseReceipt, ...]) -> PhaseReceipt:
        raise ValueError("read-only workflow does not execute stages")


def installed_driver(manifest: WorkflowManifest, verifier: WorkflowVerifier) -> StageDriver:
    """Dispatch only to the preinstalled, explicitly pinned site operator distribution."""
    if not manifest.provider_record_sha256 or manifest.enrollment is None:
        raise ValueError("no fresh workflow provider is enrolled")
    owner = distribution("cadence-prelayout-operator")
    record = owner.read_text("RECORD")
    if not record or hashlib.sha256(record.encode()).hexdigest() != manifest.provider_record_sha256:
        raise ValueError("installed operator provider differs from enrollment")
    import base64

    # Check installed code itself as well as its wheel metadata before importing.
    entry_file = None
    for item in owner.files or ():
        if item.suffix == ".py" or item.name == "entry_points.txt":
            expected = item.hash
            path = Path(str(owner.locate_file(item)))
            if str(item).replace("\\", "/") == "cadence_prelayout_operator/__init__.py":
                entry_file = path
            if (
                path.is_symlink()
                or expected is None
                or expected.mode != "sha256"
                or base64.urlsafe_b64encode(hashlib.sha256(path.read_bytes()).digest())
                .decode()
                .rstrip("=")
                != expected.value
            ):
                raise ValueError("installed workflow provider content changed")
    matches = [
        ep
        for ep in owner.entry_points
        if ep.group == "cadence_mcp_bridge.prelayout"
        and ep.name == "native"
        and ep.value == "cadence_prelayout_operator:open_driver"
    ]
    spec = find_spec("cadence_prelayout_operator")
    if (
        len(matches) != 1
        or entry_file is None
        or spec is None
        or spec.origin is None
        or not entry_file.samefile(spec.origin)
    ):
        raise ValueError("dedicated installed operator provider unavailable")
    driver: StageDriver = matches[0].load()(manifest, leaf_bytes(manifest.enrollment), verifier)
    return driver


def run_cli(args: argparse.Namespace) -> int:
    meter = CostMeter()
    with trace_fixed_calls(meter) as trace:
        return _run_cli(args, meter, trace)


def _run_cli(args: argparse.Namespace, meter: CostMeter, trace: FixedCallTrace) -> int:
    started_utc = datetime.now(UTC).isoformat()
    journal = None
    mode = "enrolled" if args.execute else "archive"

    def sample(status: str) -> dict[str, object]:
        return {
            "start_utc": started_utc,
            "end_utc": datetime.now(UTC).isoformat(),
            "mode": mode,
            "status": status,
            **meter.snapshot(),
            **trace.snapshot(),
            "actual_input_tokens": None,
            "actual_cached_tokens": None,
            "actual_output_tokens": None,
        }

    try:
        with workflow_stage("manifest_and_checkpoint"):
            manifest = WorkflowManifest.model_validate_json(
                leaf_bytes(ReportLeaf(path=args.manifest.absolute(), sha256=args.sha256))
            )
            journal = WorkflowJournal(args.journal.absolute(), manifest)
            cached = journal.result()
        trace.cache_lookup(cached is not None)
        if cached:
            mode = "cached"
            output = (
                {
                    "status": "UNCHANGED",
                    "snapshot_sha256": cached["snapshot_sha256"],
                    "cache_hit": True,
                }
                if args.if_snapshot == cached["snapshot_sha256"]
                else {**cached, "cache_hit": True}
            )
        else:
            from cadence_mcp_bridge.prelayout_workflow_evidence import Measures, WorkflowVerifier

            verifier = WorkflowVerifier(
                manifest, Measures.model_validate_json(leaf_bytes(manifest.measurement_profile))
            )
            if args.execute:
                verifier.require_native_hypothesis()
                driver: StageDriver = installed_driver(manifest, verifier)
            else:
                driver = ArchivedDriver(manifest)
            output = evaluate(
                manifest,
                journal,
                driver,
                verifier,
                execute=args.execute,
                if_snapshot=args.if_snapshot,
            )
        timing = sample(output["status"])
        if not cached:
            journal.record_timing(timing)
        print(
            json.dumps(
                {
                    **output,
                    "payload_size": response_size(output),
                    **({"timing": timing} if args.timing else {}),
                },
                ensure_ascii=True,
                allow_nan=False,
                separators=(",", ":"),
            )
        )
        return 0 if output["status"] in ("COMPLETE", "DC_REJECTED", "UNCHANGED") else 2
    except (OSError, ValueError, LookupError, ImportError, BridgeError) as error:
        failed = {**sample("ERROR"), "error_type": type(error).__name__}
        if journal is not None:
            try:
                journal.record_timing(failed)
            except (OSError, sqlite3.Error, BridgeError, ValueError) as write_error:
                failed["timing_storage_error"] = type(write_error).__name__
        if args.timing:
            print(json.dumps({"timing": failed}, separators=(",", ":")), file=sys.stderr)
        print(str(error), file=sys.stderr)
        return 2
