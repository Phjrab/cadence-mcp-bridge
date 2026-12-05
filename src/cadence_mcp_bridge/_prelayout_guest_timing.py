"""Optional timing around one exclusively owned stock EdaWorker (Python 2.6).

Use only in a newly enrolled observer service. Nothing here installs a worker,
launches a process, persists a file, or changes the signed stock guest bundle.
"""

# mypy: ignore-errors
# ruff: noqa: UP004
import os
from contextlib import contextmanager


def _elapsed_ns():
    # POSIX elapsed real time. Resolution is the guest clock tick.
    return int(os.times()[4] * 1000000000)


class _CopyObserver(object):
    def __init__(self, copying, counters, clock):
        self.copying = copying
        self.counters = counters
        self.clock = clock

    def __getattr__(self, key):
        return getattr(self.copying, key)

    def snapshot(self, source):
        start = self.clock()
        try:
            result = self.copying.snapshot(source)
            self.counters["snapshot_hashed_leaf_bytes"] += result["bytes"]
            return result
        finally:
            self.counters["snapshot_wall_ns"] += self.clock() - start

    def copy_owned(self, source, destination, expected_sha):
        start = self.clock()
        try:
            result = self.copying.copy_owned(source, destination, expected_sha)
            self.counters["verified_copied_bytes"] += result["bytes"]
            return result
        finally:
            self.counters["copy_wall_ns"] += self.clock() - start


@contextmanager
def observe_worker(worker, operation_id, plan_sha256, clock=_elapsed_ns):
    """Yield an in-memory report. Attach it to the enclosing operation receipt.

    Successful copy bytes and explicitly observed snapshot file payload bytes
    have separate counters. Embedded rehashes in copy_owned are not counted.
    The two stock OCEAN programs are netlisting and reading/extraction. The
    measured child interval includes process polling and application startup.
    """
    counts = {
        "copy_wall_ns": 0,
        "snapshot_wall_ns": 0,
        "verified_copied_bytes": 0,
        "snapshot_hashed_leaf_bytes": 0,
    }
    report = {
        "schema_version": 1,
        "operation_id": operation_id,
        "plan_sha256": plan_sha256,
        "copying": counts,
        "programs": [],
        "ocean_startup_only_ns": None,
        "solver_kernel_only_ns": None,
    }
    original_program = worker.program
    original_identity = worker.process_identity
    original_activity = worker.group_active
    active = [None]

    def identity(pid):
        event = active[0]
        if event is not None and event["launched_ns"] is None:
            # Stock worker enters process_identity immediately after successful Popen.
            event["launched_ns"] = clock()
        return original_identity(pid)

    def group_active(process, identity):
        result = original_activity(process, identity)
        event = active[0]
        if event is not None and not result and event["quiescent_ns"] is None:
            event["quiescent_ns"] = clock()
        return result

    def program(session, journal, argv, label, seconds, limit):
        if (
            journal.operation_id != operation_id
            or journal.plan_sha != plan_sha256
            or label not in ("netlist", "spectre", "reader")
        ):
            raise ValueError("prelayout_timing_worker_binding")
        start = clock()
        event = {"reason": label, "launched_ns": None, "quiescent_ns": None, "outcome": "failed"}
        active[0] = event
        try:
            result = original_program(session, journal, argv, label, seconds, limit)
            event["outcome"] = "completed"
            return result
        except Exception as exc:
            event["failure_stage"] = getattr(exc, "native_program_failure", {}).get("stage")
            raise
        finally:
            launched = event.pop("launched_ns")
            quiescent = event.pop("quiescent_ns")
            event["started"] = launched is not None
            event["observed_child_ns"] = (
                quiescent - launched if launched is not None and quiescent is not None else None
            )
            event["program_wall_ns"] = clock() - start
            report["programs"].append(event)
            active[0] = None

    overrides = {
        "program": program,
        "process_identity": identity,
        "group_active": group_active,
        "copying": _CopyObserver(worker.copying, counts, clock),
    }
    original = dict((key, worker.__dict__[key]) for key in overrides if key in worker.__dict__)
    try:
        for key, value in overrides.items():
            setattr(worker, key, value)
        yield report
    finally:
        for key in overrides:
            if key in original:
                setattr(worker, key, original[key])
            else:
                worker.__dict__.pop(key, None)
