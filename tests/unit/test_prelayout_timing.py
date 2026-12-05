import asyncio
import hashlib
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from cadence_mcp_bridge import _native_eda_worker as stock_worker
from cadence_mcp_bridge import _prelayout_guest_timing as guest
from cadence_mcp_bridge import operator_transport
from cadence_mcp_bridge.prelayout_metrics import CostMeter
from cadence_mcp_bridge.prelayout_timing import active_fixed_trace, trace_fixed_calls


def test_actual_fixed_executor_counts_launches_in_provider_thread(monkeypatch):
    meter = CostMeter()
    popen = subprocess.Popen

    def fake_ssh(argv, **kwargs):
        assert argv == ["ssh", "secret-host"]
        return popen(
            [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
            **kwargs,
        )

    monkeypatch.setattr(operator_transport.subprocess, "Popen", fake_ssh)
    with trace_fixed_calls(meter) as trace:
        result = asyncio.run(
            asyncio.to_thread(
                operator_transport.run_fixed, ["ssh", "secret-host"], b"abc", os.environ
            )
        )
        assert result == (0, b"abc", b"")
        with pytest.raises(ValueError, match="bounds"):
            operator_transport.run_fixed(["ssh"], b"abc", {}, limit=1)
    snapshot = trace.snapshot()
    assert snapshot["fixed_calls"] == {"ssh": 1, "local": 0}
    assert snapshot["payload_bytes"] == {"ssh_request": 3, "ssh_stdout": 3, "ssh_stderr": 0}
    assert snapshot["fixed_wall_ns"]["ssh"] > 0
    assert snapshot["guest_stage_timing"] is None
    assert "secret" not in str(snapshot)
    assert meter.counts == {"remote_calls": 1}
    assert active_fixed_trace() is None


def test_prelaunch_failure_is_not_counted():
    with trace_fixed_calls(CostMeter()) as trace, pytest.raises(OSError):
        operator_transport.run_fixed(["no-such-transport-prelayout-118"], b"", dict(os.environ))
    assert trace.snapshot()["fixed_calls"] == {"ssh": 0, "local": 0}


def test_observer_at_stock_program_launch_and_completion(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    journal = SimpleNamespace(
        job=str(tmp_path), work=str(work), operation_id="example", plan_sha="1" * 64
    )
    accounting = SimpleNamespace(sync_directory=lambda path: None)
    worker = stock_worker.EdaWorker(SimpleNamespace(accounting=accounting), None, None, None, None)
    session = SimpleNamespace(check=lambda: None)
    popen = subprocess.Popen

    def local_popen(argv, **kwargs):
        kwargs.pop("preexec_fn")  # The Windows test process has no POSIX process group.
        return popen(argv, **kwargs)

    monkeypatch.setattr(stock_worker.subprocess, "Popen", local_popen)
    monkeypatch.setattr(stock_worker.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(worker, "process_identity", lambda pid: pid)
    monkeypatch.setattr(worker, "group_active", lambda process, identity: process.poll() is None)
    monkeypatch.setattr(worker, "measure_live", lambda *args: None)
    monkeypatch.setattr(worker, "size", lambda job: (1024, 1024, "digest"))
    with guest.observe_worker(worker, "example", journal.plan_sha) as report:
        worker.program(
            session, journal, [sys.executable, "-I", "-c", "print(42)"], "netlist", 5, 8192
        )
    assert (work / "netlist.stdout").read_bytes().strip() == b"42"
    (row,) = report["programs"]
    assert row["outcome"] == "completed" and row["started"]
    assert 0 <= row["observed_child_ns"] <= row["program_wall_ns"]


class SampleWorker:
    def __init__(self):
        self.copying = SimpleNamespace(
            snapshot=lambda _: {"bytes": 10},
            copy_owned=lambda *args: {"bytes": 20},
        )

    def process_identity(self, pid):
        return pid

    def group_active(self, child, identity):
        return False

    def program(self, session, journal, argv, label, seconds, limit):
        if label == "reader":
            raise ValueError("program failed before launch")
        identity = self.process_identity(1)
        assert not self.group_active(None, identity)
        return "original_value"


def test_guest_clock_observes_copy_hash_and_actual_start_boundary_preserving_results():
    worker = SampleWorker()
    clock = iter(range(0, 30000, 10)).__next__
    journal = SimpleNamespace(operation_id="op", plan_sha="p" * 64)
    old_copy = worker.copying
    with guest.observe_worker(worker, "op", journal.plan_sha, clock) as report:
        assert worker.copying.snapshot("source") == {"bytes": 10}
        assert worker.copying.copy_owned("src", "dest", "sha") == {"bytes": 20}
        for label in ("netlist", "spectre"):
            assert worker.program(None, journal, [], label, 10, 20) == "original_value"
        with pytest.raises(ValueError, match="before launch"):
            worker.program(None, journal, [], "reader", 10, 20)
    assert worker.copying is old_copy
    assert "program" not in worker.__dict__
    assert [row["started"] for row in report["programs"]] == [True, True, False]
    raw = json.dumps(report).encode()
    digest = hashlib.sha256(raw).hexdigest()
    meter = CostMeter()
    with trace_fixed_calls(meter) as trace:
        for _ in range(2):
            trace.include_guest_timing(
                raw, expected_sha256=digest, operation_id="op", plan_sha256=journal.plan_sha
            )
        with pytest.raises(ValueError, match="binding"):
            trace.include_guest_timing(
                raw, expected_sha256=digest, operation_id="other", plan_sha256=journal.plan_sha
            )
        with pytest.raises(ValueError, match="digest"):
            trace.include_guest_timing(
                raw + b"x", expected_sha256=digest, operation_id="op", plan_sha256=journal.plan_sha
            )
    assert meter.counts["guest_ocean_starts"] == meter.counts["guest_spectre_starts"] == 1
    assert meter.counts["guest_snapshot_hashed_bytes"] == 10
    assert meter.counts["guest_copied_bytes"] == 20
    assert meter.elapsed_ns["guest_netlist"] == 30
    assert report["programs"][0]["observed_child_ns"] == 10
    assert report["solver_kernel_only_ns"] is None
    assert report["ocean_startup_only_ns"] is None
