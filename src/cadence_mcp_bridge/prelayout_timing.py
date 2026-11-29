"""Opt-in operation-scoped timing for the fixed subprocess transport."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import PureWindowsPath
from threading import Lock
from time import perf_counter_ns
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cadence_mcp_bridge.prelayout_metrics import CostMeter


class FixedCallTrace:
    """Aggregate successful launches only. No command line or payload is retained."""

    def __init__(self, meter: CostMeter) -> None:
        self._meter = meter
        self._lock = Lock()
        self._calls: Counter[str] = Counter()
        self._outcomes: Counter[str] = Counter()
        self._timing: Counter[str] = Counter()
        self._bytes: Counter[str] = Counter()
        self._guest: dict[str, tuple[str, dict[str, Any]]] = {}
        self._workflow_stages: dict[str, dict[str, Any]] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Account for a sequential workflow phase, including subprocesses nested in it."""
        start_utc = datetime.now(UTC).isoformat()
        start = perf_counter_ns()
        with self._lock:
            calls = self._calls["ssh"]
            sizes = self._bytes.copy()
        try:
            yield
        finally:
            wall = perf_counter_ns() - start
            with self._lock:
                row = self._workflow_stages.setdefault(
                    name,
                    {
                        "first_utc": start_utc,
                        "visits": 0,
                        "wall_ns": 0,
                        "ssh_calls": 0,
                        "request_bytes": 0,
                        "response_bytes": 0,
                    },
                )
                row["last_utc"] = datetime.now(UTC).isoformat()
                row["visits"] += 1
                row["wall_ns"] += wall
                row["ssh_calls"] += self._calls["ssh"] - calls
                delta = self._bytes - sizes
                row["request_bytes"] += delta["ssh_request"]
                row["response_bytes"] += delta["ssh_stdout"] + delta["ssh_stderr"]

    def cache_lookup(self, hit: bool) -> None:
        with self._lock:
            self._meter.counts["cache_hits" if hit else "cache_misses"] += 1

    def finished(
        self,
        argv: list[str],
        started_ns: int,
        request_bytes: int,
        *,
        result: tuple[int, bytes, bytes] | None = None,
        error: str | None = None,
    ) -> None:
        elapsed = perf_counter_ns() - started_ns
        ssh = PureWindowsPath(argv[0]).name.lower() in ("ssh", "ssh.exe")
        kind = "ssh" if ssh else "local"
        with self._lock:
            self._calls[kind] += 1
            self._timing[kind] += elapsed
            self._bytes[kind + "_request"] += request_bytes
            self._meter.elapsed_ns["fixed_" + kind] += elapsed
            if ssh:
                self._meter.counts["remote_calls"] += 1
            if result is None:
                outcome = error or "unknown"
            else:
                code, stdout, stderr = result
                self._bytes[kind + "_stdout"] += len(stdout)
                self._bytes[kind + "_stderr"] += len(stderr)
                outcome = "exit_0" if code == 0 else "exit_nonzero"
            self._outcomes[kind + "_" + outcome] += 1

    def include_guest_timing(
        self, raw: bytes, *, expected_sha256: str, operation_id: str, plan_sha256: str
    ) -> None:
        """Join optional original timing bytes using pins from the operator's receipt."""
        if len(raw) > 32768 or hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError("prelayout_timing_guest_digest")
        report = json.loads(raw)
        if (
            not isinstance(report, dict)
            or report.get("schema_version") != 1
            or report.get("operation_id") != operation_id
            or report.get("plan_sha256") != plan_sha256
            or report.get("ocean_startup_only_ns") is not None
            or report.get("solver_kernel_only_ns") is not None
        ):
            raise ValueError("prelayout_timing_guest_binding")
        copying = report["copying"]
        if set(copying) != {
            "copy_wall_ns",
            "snapshot_wall_ns",
            "verified_copied_bytes",
            "snapshot_hashed_leaf_bytes",
        } or any(type(value) is not int or value < 0 for value in copying.values()):
            raise ValueError("prelayout_timing_copy")
        rows = report["programs"]
        if not isinstance(rows, list) or len(rows) > 32:
            raise ValueError("prelayout_timing_programs")
        for row in rows:
            wall, child = row["program_wall_ns"], row["observed_child_ns"]
            if (
                type(wall) is not int
                or wall < 0
                or type(row["started"]) is not bool
                or (
                    child is not None
                    and (type(child) is not int or not row["started"] or not 0 <= child <= wall)
                )
                or row["reason"] not in {"netlist", "spectre", "reader"}
                or row["outcome"] not in {"completed", "failed"}
                or (row["outcome"] == "completed" and child is None)
            ):
                raise ValueError("prelayout_timing_program_value")
        with self._lock:
            previous = self._guest.get(operation_id)
            if previous is not None:
                if previous[0] != expected_sha256:
                    raise ValueError("prelayout_timing_guest_conflict")
                return
            self._guest[operation_id] = (expected_sha256, report)
            self._meter.elapsed_ns["guest_snapshot"] += copying["snapshot_wall_ns"]
            self._meter.elapsed_ns["guest_copy"] += copying["copy_wall_ns"]
            self._meter.counts["guest_snapshot_hashed_bytes"] += copying[
                "snapshot_hashed_leaf_bytes"
            ]
            self._meter.counts["guest_copied_bytes"] += copying["verified_copied_bytes"]
            for row in rows:
                kind = "spectre" if row["reason"] == "spectre" else "ocean"
                self._meter.counts["guest_" + kind + "_starts"] += int(row["started"])
                self._meter.elapsed_ns["guest_" + row["reason"]] += row["program_wall_ns"]

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "fixed_calls": {"ssh": self._calls["ssh"], "local": self._calls["local"]},
                "fixed_wall_ns": dict(self._timing),
                "outcomes": dict(self._outcomes),
                "payload_bytes": dict(self._bytes),
                "workflow_stages": {k: dict(v) for k, v in self._workflow_stages.items()},
                "guest_stage_timing": {op: report for op, (_, report) in self._guest.items()}
                or None,
            }


_ACTIVE: ContextVar[FixedCallTrace | None] = ContextVar("fixed_operator_trace", default=None)


def active_fixed_trace() -> FixedCallTrace | None:
    return _ACTIVE.get()


@contextmanager
def workflow_stage(name: str) -> Iterator[None]:
    trace = active_fixed_trace()
    if trace is None:
        yield
    else:
        with trace.stage(name):
            yield


@contextmanager
def trace_fixed_calls(meter: CostMeter) -> Iterator[FixedCallTrace]:
    """Wrap a new isolated provider run, including asyncio.to_thread dispatch."""
    trace = FixedCallTrace(meter)
    token = _ACTIVE.set(trace)
    try:
        yield trace
    finally:
        _ACTIVE.reset(token)
