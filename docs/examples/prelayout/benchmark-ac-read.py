"""Compare two read paths against one previously completed AC operation."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
from time import perf_counter_ns

from cadence_mcp_bridge.domain_provisioning import _canonical
from cadence_mcp_bridge.generic_analog import _capture_retained_transfer
from cadence_mcp_bridge.native_service import NativeOperationService
from cadence_mcp_bridge.prelayout_metrics import CostMeter, result_digest
from cadence_mcp_bridge.prelayout_timing import trace_fixed_calls
from cadence_mcp_bridge.research_measurements import (
    AcGainDefinition,
    capture_ac_gain,
    sampled_ac_gain,
)
from cadence_mcp_bridge.result_reports import capture
from cadence_mcp_bridge.runtime_context import load_runtime


async def benchmark(args):
    (context,) = (
        ctx for ctx in load_runtime(args.settings) if ctx.binding.context_id == args.context
    )
    service = NativeOperationService(context)
    identity = (service, args.operation_id, args.plan_sha256)
    definition = AcGainDefinition(reference_frequency_hz=args.reference_hz, bandwidth_drop_db=3)
    runs = {}
    receipts = []
    for name in ("two_fetches", "one_fetch"):
        meter = CostMeter()
        with trace_fixed_calls(meter) as trace:
            start = perf_counter_ns()
            if name == "two_fetches":
                report = await capture(*identity)
                gain = await capture_ac_gain(*identity, definition)
                measurement, spectrum_hash = gain["measurement"], gain["spectrum_sha256"]
            else:
                report, spectrum = await _capture_retained_transfer(*identity)
                measurement = sampled_ac_gain(spectrum, definition)
                spectrum_hash = hashlib.sha256(_canonical(spectrum)).hexdigest()
            wall = perf_counter_ns() - start
        receipts.append((result_digest(report), spectrum_hash, measurement))
        runs[name] = {"wall_ns": wall, **trace.snapshot()}
    if receipts[0] != receipts[1]:
        raise ValueError("the two reads produced different measurements or terminal evidence")
    return {
        "kind": "same_completed_native_ac_read",
        "operation_id": args.operation_id,
        "plan_sha256": args.plan_sha256,
        "verified_report_sha256": receipts[0][0],
        "verified_spectrum_sha256": receipts[0][1],
        "runs": runs,
        "new_simulations": 0,
        "new_reservations": 0,
        "model_tokens": None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--context", required=True)
    parser.add_argument("--operation-id", required=True)
    parser.add_argument("--plan-sha256", required=True)
    parser.add_argument("--reference-hz", type=float, default=1)
    print(json.dumps(asyncio.run(benchmark(parser.parse_args())), indent=2))
