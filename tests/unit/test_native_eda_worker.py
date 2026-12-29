"""Compiled worker uses disposable OA/PSF placeholders and synthetic programs."""

import errno
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest
from test_native_gate import confirmed_domain, qualified, root
from test_storage_worker import TestIO

from cadence_mcp_bridge import _native_copy as copying
from cadence_mcp_bridge import _native_eda_worker as eda
from cadence_mcp_bridge import _native_operations as operations
from cadence_mcp_bridge import _native_rendering as rendering
from cadence_mcp_bridge import _ota_mos_candidate_runtime as ota
from cadence_mcp_bridge import _runner_bootstrap as installer
from cadence_mcp_bridge import _shared_reservations as accounting
from cadence_mcp_bridge import _storage_worker as storage

# Re-export imported dependent fixtures for pytest discovery.
__all__ = ["confirmed_domain", "qualified", "root"]


@pytest.fixture
def frame_worker():
    worker = eda.EdaWorker(None, operations, rendering, copying, installer)
    worker.operation_id = str(uuid4())
    plan = {"analysis": "dc"}
    reader = {
        "nodes": [{"logical_id": "out", "selector": "/out"}],
        "sources": [],
        "maximum_samples": 16,
    }
    route = {"reader": reader}
    header = "|".join(
        (
            "MCP_GREL_FRAME",
            "1",
            worker.operation_id,
            operations.digest(operations.canonical(plan)),
            "1" * 64,
            operations.digest(operations.canonical(reader)),
        )
    )
    return worker, plan, route, header


def test_native_frame_has_bound_identity_inventory_and_finite_values(frame_worker):
    worker, plan, route, header = frame_worker
    worker.frame((header + "\nV|out|0.5\nEND\n").encode(), plan, route, "1" * 64)


@pytest.fixture
def hnl_include(frame_worker, monkeypatch):
    worker, _, _, _ = frame_worker
    libraries = [{"name": "gpdk090", "path": "/pdk/libs.oa22/gpdk090"}]
    old = "/pdk/libs.oa22/gpdk090/../../models/spectre/gpdk090.scs"
    new = "/pdk/models/spectre/gpdk090.scs"
    regular = SimpleNamespace(st_mode=eda.stat.S_IFREG, st_dev=1, st_ino=4)
    guest = SimpleNamespace(
        path=SimpleNamespace(realpath=Mock(return_value=new)), stat=Mock(return_value=regular)
    )
    monkeypatch.setattr(eda, "os", guest)
    raw = (
        f'simulator lang=spectre\r\n// HNL\r\nglobal 0\r\n  include "{old}" section=NN\r\n'
        "saveOptions options save=allpub\r\n"
    ).encode("ascii")
    return worker, libraries, guest, raw, old, new


def test_hnl_include_normalizes_one_attested_file_and_preserves_other_bytes(hnl_include):
    worker, libraries, guest, raw, old, new = hnl_include
    expected = [(new, "NN")]
    result = worker.normalize_model_includes(raw, expected, libraries)
    assert result == raw.replace(old.encode("ascii"), new.encode("ascii"))
    guest.path.realpath.assert_called_once_with(old)
    assert [call.args for call in guest.stat.call_args_list] == [(old,), (new,)]
    assert worker.normalize_model_includes(result, expected, libraries) is result
    assert guest.stat.call_count == 2


@pytest.mark.parametrize(
    "change", ["section", "unregistered_alias", "resolved_path", "inode", "duplicate"]
)
def test_hnl_include_rejects_mismatched_model_identity(hnl_include, change):
    worker, libraries, guest, raw, old, new = hnl_include
    if change == "section":
        raw = raw.replace(b"section=NN", b"section=FF")
    elif change == "unregistered_alias":
        raw = raw.replace(b"libs.oa22/gpdk090", b"unknown/path")
    elif change == "resolved_path":
        guest.path.realpath.return_value = "/elsewhere/gpdk090.scs"
    elif change == "inode":
        guest.stat.side_effect = [
            guest.stat.return_value, SimpleNamespace(st_mode=eda.stat.S_IFREG, st_dev=1, st_ino=5)
        ]
    else:
        raw += f'include "{old}" section=NN\n'.encode("ascii")
    with pytest.raises(ValueError, match="spectre_model_binding_mismatch"):
        worker.normalize_model_includes(raw, [(new, "NN")], libraries)


def supply_save_input():
    registration = {
        "schema_version": 2,
        "nodes": [{"logical_id": "supply", "selector": "/vdd"}],
        "sources": [{
            "role": "supply", "positive_node": "supply", "negative_node": None,
            "current_selector": "/VDD/PLUS",
            "current_convention": "positive_into_source_positive_terminal_A",
        }],
    }
    original = (
        b"simulator lang=spectre\nglobal 0\nVDD (vdd 0) vsource dc=1 type=dc\n"
        b"tran tran stop=0.00000015 maxstep=0.000000001 method=trap\n"
        b"saveOptions options save=allpub\n"
    )
    return original, registration


def test_transient_input_adds_only_bound_supply_save_once():
    original, registration = supply_save_input()
    augmented = original + b"save VDD:p\n"
    assert rendering.tran_supply_saves(original, registration) == augmented
    assert rendering.tran_supply_saves(augmented, registration) == augmented
    assert rendering.tran_supply_saves(original, {"schema_version": 1}) == original
    _, _, _, static = rendering.partition_input(augmented)
    checked = rendering.effective_input(
        augmented, {}, [],
        {"analysis": "tran", "stop_s": "0.00000015", "maxstep_s": "0.000000001", "method": "trap"},
        rendering.static_fingerprint(static),
    )
    assert checked["input_sha256"] == operations.digest(augmented)


@pytest.mark.parametrize(
    "before,after",
    [
        (b"(vdd 0)", b"(0 vdd)"),
        (b"type=dc", b"type=sine"),
        (b"vsource dc=1 type=dc", b"isource dc=1 type=dc"),
        (b"VDD (vdd 0) vsource dc=1 type=dc\n",
         b"subckt DUT vdd\nVDD (vdd 0) vsource dc=1 type=dc\nends DUT\n"),
        (b"tran tran stop=0.00000015 maxstep=0.000000001 method=trap",
         b"dc dc annotate=status"),
    ],
)
def test_transient_supply_save_refuses_changed_source_or_analysis(before, after):
    original, registration = supply_save_input()
    with pytest.raises(ValueError, match="spectre_supply_save_"):
        rendering.tran_supply_saves(original.replace(before, after), registration)


def test_small_file_copy_allocation_rejects_before_materialization(
    frame_worker, tmp_path, monkeypatch
):
    from types import SimpleNamespace

    worker, _, _, _ = frame_worker
    source = tmp_path / "source"
    source.mkdir(mode=0o700)
    for i in range(200):
        (source / str(i)).write_bytes(b"x")
    observed = copying.snapshot(str(source.resolve()))
    monkeypatch.setattr(
        eda.os, "statvfs", lambda _: SimpleNamespace(f_frsize=4096, f_bsize=4096), raising=False
    )
    monkeypatch.setattr(worker, "size", lambda _: (0, 0, "a" * 64))
    # Payload200B plus1MiB fits; allocated-entry estimate correctly does not.
    with pytest.raises(ValueError, match="copy_capacity"):
        worker.copy_capacity({"source_cell": observed}, str(tmp_path), 2 * 1024**2)
    assert copying.snapshot(str(source.resolve())) == observed
    assert not (tmp_path / "owned-copy").exists()
    worker.copy_capacity({"source_cell": observed}, str(tmp_path), 4 * 1024**2)


def test_copy_capacity_includes_existing_job_and_filesystem_unit(frame_worker, monkeypatch):
    from types import SimpleNamespace

    worker, _, _, _ = frame_worker
    monkeypatch.setattr(
        eda.os, "statvfs", lambda _: SimpleNamespace(f_frsize=4096, f_bsize=65536), raising=False
    )
    monkeypatch.setattr(worker, "size", lambda _: (1, 1048576, "a" * 64))
    rows = [["directory", ""], ["file", "data", 0, 0, 0, 0, 65537]]
    with pytest.raises(ValueError, match="copy_capacity"):
        worker.copy_capacity({"source": {"metadata": rows}}, "/synthetic", 2300000)
    worker.copy_capacity({"source": {"metadata": rows}}, "/synthetic", 3 * 1024**2)


@pytest.mark.parametrize("analysis", ["ac", "tran"])
def test_maximum_long_id_waveform_uses_shared_bounded_frame_limit(frame_worker, analysis):
    from cadence_mcp_bridge.generic_measurements import FRAME_LIMIT

    worker, _, _, _ = frame_worker
    plan = {"analysis": analysis}
    reader = {
        "nodes": [{"logical_id": "n" + str(i) + "x" * 60} for i in range(6)],
        "sources": [],
        "maximum_samples": 256,
    }
    route = {"reader": reader}
    header = "|".join(
        (
            "MCP_GREL_FRAME",
            "1",
            worker.operation_id,
            operations.digest(operations.canonical(plan)),
            "1" * 64,
            operations.digest(operations.canonical(reader)),
        )
    )
    rows = [
        f"P|{node['logical_id']}|{i}|{(i + 1) * 1.234567890123456e-10:.16g}|"
        "-1.234567890123456e+10|1.234567890123456e-10"
        for node in reader["nodes"]
        for i in range(256)
    ]
    data = (header + "\n" + "\n".join(rows) + "\nEND\n").encode("ascii")
    assert 65536 < len(data) <= FRAME_LIMIT == eda.FRAME_LIMIT
    worker.frame(data, plan, route, "1" * 64)
    with pytest.raises(ValueError, match="frame_binding"):
        worker.frame(data + b" " * (FRAME_LIMIT + 1), plan, route, "1" * 64)


@pytest.mark.parametrize(
    "rows",
    [
        "V|wrong|1\nEND",
        "V|out|NaN\nEND",
        "V|out|inf\nEND",
        "V|out|1\nV|out|2\nEND",
        "V|out|1",
        "END",
    ],
)
def test_native_frame_rejects_malformed_or_partial(frame_worker, rows):
    worker, plan, route, header = frame_worker
    with pytest.raises((ValueError, IndexError)):
        worker.frame((header + "\n" + rows + "\n").encode(), plan, route, "1" * 64)


@pytest.mark.parametrize("field", ["operation", "plan", "input", "reader"])
def test_frame_identity_cannot_be_rebound(frame_worker, field):
    worker, plan, route, header = frame_worker
    parts = header.split("|")
    index = {"operation": 2, "plan": 3, "input": 4, "reader": 5}[field]
    parts[index] = "9" * 64
    with pytest.raises(ValueError, match="frame_binding"):
        worker.frame(("|".join(parts) + "\nV|out|1\nEND\n").encode(), plan, route, "1" * 64)


@pytest.mark.skipif(os.name != "posix", reason="compiled EDA driver requires POSIX")
@pytest.mark.parametrize("failure", [None, "effective", "reader", "source", "terminal"])
def test_owned_copy_netlist_effective_reader_and_preservation_pipeline(
    qualified, monkeypatch, failure
):
    root, gate, plan, _ = qualified
    gate.storage = storage
    gate.profile["paths"]["job_root"] = str(root / accounting.JOBS)
    gate.profile["tools"] = {
        "ocean": {"path": "/synthetic/ocean"},
        "spectre": {"path": "/synthetic/spectre"},
    }
    route = gate.route(plan)
    route["profile"] = {
        "binding": {
            "library": "SourceLib",
            "cell": "SourceCell",
            "view": "schematic",
            "ade": {"state": "state1"},
        }
    }
    route["libraries"] = [
        {
            "name": "SourceLib",
            "path": str(Path(route["source_cell"]).parent),
            "tree_sha256": copying.dependency_snapshot(str(Path(route["source_cell"]).parent))[
                "tree_sha256"
            ],
        }
    ]
    route["ade"].update(
        inputs={
            "analysis": "dc",
            "mode": "saved_operating_point",
            "statement_sha256": operations.digest(b"dc "),
        },
        static_statements_sha256=rendering.static_fingerprint(["R0 (in out) resistor r=1000"]),
    )
    route["reader"] = {
        "nodes": [{"logical_id": "out", "selector": "/out"}],
        "sources": [],
        "maximum_samples": 16,
    }
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    calls = []
    op = str(uuid4())
    journal = operations.OperationJournal(str(root), op, plan, accounting)
    originals = {key: copying.snapshot(route[key]) for key in ("source_cell", "source_state")}

    def program(session, journal, argv, label, seconds, amount):
        calls.append(label)
        session.check()
        assert amount == plan["request"]["result_reservation_bytes"] - (
            16384 + 8 * max(4096, os.statvfs(journal.job).f_frsize)
        )
        if label == "netlist":
            folder = Path(journal.job) / "project/nested/netlist"
            folder.mkdir(parents=True)
            resistor = "2000" if failure == "effective" else "1000"
            (folder / "input.scs").write_text(
                "simulator lang=spectre\nR0 (in out) resistor r=" + resistor + "\ndc0 dc\n",
                encoding="ascii",
            )
            if failure == "source":
                (Path(route["source_cell"]) / "synthetic-oa").write_bytes(b"injected source drift")
        elif label == "spectre":
            (Path(journal.work) / "psf").mkdir()
            (Path(journal.work) / "psf/synthetic-result").write_bytes(b"synthetic PSF placeholder")
        else:
            header = "|".join(
                (
                    "MCP_GREL_FRAME",
                    "1",
                    op,
                    journal.plan_sha,
                    operations.digest(installer.regular(journal.work + "/input.scs")),
                    operations.digest(operations.canonical(route["reader"])),
                )
            )
            (Path(journal.work) / "generic-frame.txt").write_text(
                header + ("\nEND\n" if failure == "reader" else "\nV|out|0.5\nEND\n"),
                encoding="ascii",
            )
            (Path(journal.work) / "generic-frame.txt").chmod(0o600)

    original_size = worker.size

    def size(job):
        logical, allocated, fingerprint = original_size(job)
        if failure == "terminal" and calls == ["netlist", "spectre", "reader"]:
            return plan["request"]["result_reservation_bytes"] - 1, allocated, fingerprint
        return logical, allocated, fingerprint

    monkeypatch.setattr(worker, "size", size)
    monkeypatch.setattr(worker, "program", program)
    with accounting.ReservationSession(str(root)) as session:
        permit, _ = gate.check(session, plan, "submit")
        journal.create(permit)
        receipt = session.reserve(op, permit)
        journal.append(session, "RESERVED", operations.digest(operations.canonical(receipt)))
        journal.append(session, "DISPATCHED", "e" * 64)
        journal.append(session, "RUNNING", "e" * 64)
        if failure:
            with pytest.raises((ValueError, IndexError)):
                worker.run(session, journal, plan)
        else:
            worker.run(session, journal, plan)
    if failure != "source":
        for key in originals:
            assert copying.snapshot(route[key]) == originals[key]
    assert accounting.read(str(root / accounting.LEDGER))["count"] == 83
    if failure in ("effective", "source"):
        assert calls == ["netlist"]
        assert not (Path(journal.work) / "psf").exists()
    else:
        assert calls == ["netlist", "spectre", "reader"]
        assert journal.observation()["progress"]["phase"] == (
            "EXTRACTION_FAILED" if failure else "SUCCEEDED"
        )
    if failure == "terminal":
        assert not (Path(journal.work) / "extraction-receipt.json").exists()
    if failure is None:
        result = worker.result(journal, plan)
        assert result["observation"] == journal.observation()
        assert result["frame"].endswith("V|out|0.5\nEND\n")
        assert result["terminal_event"]["evidence_sha256"] == operations.digest(
            operations.canonical(result["receipt"])
        )
        completed = result["completed_size"]
        assert completed["logical_bytes"] > result["receipt"]["logical_bytes"]
        assert completed["allocated_bytes"] > result["receipt"]["allocated_bytes"]
        assert (
            max(completed["logical_bytes"], completed["allocated_bytes"])
            <= plan["request"]["result_reservation_bytes"]
        )
        original_size = worker.size
        monkeypatch.setattr(
            worker,
            "size",
            lambda job: (plan["request"]["result_reservation_bytes"] + 1, 1, "a" * 64),
        )
        with pytest.raises(ValueError, match="completed_result_limit"):
            worker.result(journal, plan)
        monkeypatch.setattr(worker, "size", original_size)
        psf = Path(journal.work) / "psf/synthetic-result"
        psf.write_bytes(b"changed after extraction")
        with pytest.raises(ValueError, match="result_psf_drift"):
            worker.result(journal, plan)
        assert accounting.read(str(root / accounting.LEDGER))["count"] == 83
        assert (
            operations.read(journal.work + "/effective-input.json")[
                "planned_execution_input_sha256"
            ]
            != operations.read(journal.work + "/extraction-receipt.json")["native_input_sha256"]
        )
        owned_info = Path(journal.job) / (
            "state-root/MCP_GREL_Work/Grel_"
            + op.replace("-", "_")
            + "/spectre/state1/ADE_state.info"
        )
        assert b"MCP_GREL_Work" in owned_info.read_bytes()
        assert b"SourceLib" in (Path(route["source_state"]) / "ADE_state.info").read_bytes()


@pytest.mark.skipif(os.name != "posix", reason="actual bounded process group requires POSIX")
@pytest.mark.parametrize("case", ["success", "nonzero", "deadline"])
def test_fixed_program_bounds_owned_group_and_retains_private_logs(qualified, case):
    root, gate, plan, _ = qualified
    gate.storage = storage
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    journal = operations.OperationJournal(str(root), str(uuid4()), plan, accounting)
    with accounting.ReservationSession(str(root)) as session:
        permit, _ = gate.check(session, plan, "submit")
        journal.create(permit)
        script = {
            "success": "print('synthetic output')",
            "nonzero": "raise SystemExit(3)",
            "deadline": "import time;time.sleep(5)",
        }[case]
        if case == "success":
            worker.program(
                session, journal, [sys.executable, "-I", "-c", script], "synthetic", 2, 1048576
            )
        else:
            with pytest.raises(
                ValueError, match="program_failed" if case == "nonzero" else "owned_process_limit"
            ):
                worker.program(
                    session,
                    journal,
                    [sys.executable, "-I", "-c", script],
                    "synthetic",
                    0.2 if case == "deadline" else 2,
                    1048576,
                )
    assert (Path(journal.work) / "synthetic.stdout").exists()
    assert (Path(journal.work) / "synthetic.stderr").exists()
    assert accounting.read(str(root / accounting.LEDGER))["count"] == 82


@pytest.mark.skipif(os.name != "posix", reason="Linux process identity and group ownership")
@pytest.mark.parametrize("ignores_term", [False, True])
def test_exited_leader_does_not_abandon_live_descendant(qualified, ignores_term):
    root, gate, plan, _ = qualified
    gate.storage = storage
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    journal = operations.OperationJournal(str(root), str(uuid4()), plan, accounting)
    # Parent exits immediately. Its child retains the group/logs; no reaping
    # or next execution is allowed until the child has stopped.
    child = (
        "import os,signal,time;"
        + ("signal.signal(signal.SIGTERM,signal.SIG_IGN);" if ignores_term else "")
        + "print(os.getpid(),flush=True);time.sleep(30)"
    )
    parent = (
        "import subprocess,sys;subprocess.Popen([sys.executable,'-I','-c'," + repr(child) + "])"
    )
    with accounting.ReservationSession(str(root)) as session:
        permit, _ = gate.check(session, plan, "submit")
        journal.create(permit)
        with pytest.raises(ValueError, match="owned_process_limit"):
            worker.program(
                session, journal, [sys.executable, "-I", "-c", parent], "descendant", 0.5, 1048576
            )
        pid = int((Path(journal.work) / "descendant.stdout").read_text().strip())
        try:
            state = worker.process_identity(pid)[0]
        except FileNotFoundError:
            state = "gone"
        assert state in ("Z", "X", "gone")
        session.check()
    assert accounting.read(str(root / accounting.LEDGER))["count"] == 82


@pytest.mark.skipif(os.name != "posix", reason="Linux private log descriptors")
def test_partial_log_setup_closes_open_descriptor_without_spawning(qualified, monkeypatch):
    root, gate, plan, _ = qualified
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    journal = operations.OperationJournal(str(root), str(uuid4()), plan, accounting)
    with accounting.ReservationSession(str(root)) as session:
        permit, _ = gate.check(session, plan, "submit")
        journal.create(permit)
        (Path(journal.work) / "partial.stderr").write_bytes(b"retained")
        before = set(os.listdir("/proc/self/fd"))
        monkeypatch.setattr(
            eda.subprocess,
            "Popen",
            lambda *args, **kwargs: pytest.fail("failed setup must not spawn"),
        )
        with pytest.raises(FileExistsError):
            worker.program(session, journal, ["unused"], "partial", 1, 1048576)
        assert set(os.listdir("/proc/self/fd")) == before
        assert (Path(journal.work) / "partial.stderr").read_bytes() == b"retained"


@pytest.mark.parametrize("code", [errno.ENOENT, errno.ESRCH, errno.EACCES])
@pytest.mark.parametrize("failure_at", ["uid", "identity"])
def test_py26_vanished_member_ioerror_only_skips_confirmed_absence(monkeypatch, code, failure_at):
    # Python 3 aliases IOError/OSError. Simulate the distinct Python 2.6 class
    # exposed by an actual standard-VM /proc read.
    class Py26IOError(Exception):
        def __init__(self, value):
            self.errno = value

    monkeypatch.setattr(eda, "IOError", Py26IOError, raising=False)
    monkeypatch.setattr(eda.os, "getuid", lambda: 500, raising=False)
    monkeypatch.setattr(eda.os, "listdir", lambda _: ["123", "456", "self"])
    worker = eda.EdaWorker(None, operations, rendering, copying, installer)

    def identity(pid):
        if pid == 123:
            return "Z", 123, 123, "start"
        if failure_at == "identity":
            raise Py26IOError(code)
        pytest.fail("vanished UID lookup must not proceed to identity")

    def uid(pid):
        if failure_at == "uid" and pid == 456:
            raise Py26IOError(code)
        return (os.getuid(),) * 4

    monkeypatch.setattr(worker, "process_identity", identity)
    monkeypatch.setattr(worker, "process_uid", uid)
    process = type("Process", (), {"pid": 123})()
    if code == errno.EACCES:
        with pytest.raises(Py26IOError):
            worker.group_active(process, ("Z", 123, 123, "start"))
    else:
        assert not worker.group_active(process, ("Z", 123, 123, "start"))


@pytest.mark.skipif(os.name != "posix", reason="ordinary-user Linux process")
def test_spectre_relative_outputs_remain_inside_owned_job(qualified):
    root, gate, plan, _ = qualified
    gate.storage = storage
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    journal = operations.OperationJournal(str(root), str(uuid4()), plan, accounting)
    with accounting.ReservationSession(str(root)) as session:
        permit, _ = gate.check(session, plan, "submit")
        journal.create(permit)
        worker.program(
            session,
            journal,
            [
                sys.executable,
                "-I",
                "-c",
                "from pathlib import Path;Path('spectre.dc').write_text('synthetic')",
            ],
            "spectre",
            2,
            1048576,
        )
    assert (Path(journal.work) / "spectre.dc").read_text() == "synthetic"
    assert not (Path(journal.job) / "spectre.dc").exists()
    assert accounting.read(str(root / accounting.LEDGER))["count"] == 82


@pytest.mark.parametrize("while_live", [True, False])
def test_fixed_program_disappearing_entry_rescans_only_while_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, while_live: bool
) -> None:
    job = tmp_path / "job"
    work = job / "work"
    work.mkdir(parents=True)
    transient = job / "cadence-temporary"
    transient.write_bytes(b"temporary")
    io = TestIO(tmp_path, monkeypatch)
    open_entry = io.open
    scan_root = Mock(wraps=io.root)
    monkeypatch.setattr(io, "root", scan_root)

    def open_after_listing(parent: int, name: str) -> int:
        if name == transient.name:
            transient.unlink()
        return open_entry(parent, name)

    monkeypatch.setattr(io, "open", open_after_listing)
    monkeypatch.setattr(storage, "PosixIO", lambda: io)
    gate = SimpleNamespace(
        storage=storage, accounting=SimpleNamespace(sync_directory=lambda _: None)
    )
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    child = SimpleNamespace(pid=56, wait=Mock(return_value=0))
    start = Mock(return_value=child)
    signal = Mock()
    monkeypatch.setattr(eda.subprocess, "Popen", start)
    monkeypatch.setattr(eda.os, "setsid", lambda: None, raising=False)
    monkeypatch.setattr(eda.time, "sleep", lambda _: None)
    monkeypatch.setattr(worker, "process_identity", lambda _: ("R", 56, 56, "start"))
    active = iter((True, False) if while_live else (False,))
    monkeypatch.setattr(worker, "group_active", lambda *_: next(active))
    monkeypatch.setattr(worker, "signal_group", signal)
    session = SimpleNamespace(check=Mock())
    journal = SimpleNamespace(job=str(job), work=str(work))
    if while_live:
        worker.program(session, journal, ["fixed"], "synthetic", 2, 1048576)
        assert scan_root.call_count == 3
    else:
        with pytest.raises(OSError) as failed:
            worker.program(session, journal, ["fixed"], "synthetic", 2, 1048576)
        assert failed.value.errno == errno.ENOENT
        assert vars(failed.value)["native_program_failure"] == {
            "stage": "FINAL_OCCUPANCY",
            "errno": errno.ENOENT,
            "path_category": "OWNED_JOB_TREE",
            "child_exit": 0,
            "cleanup": "REAPED",
            "cleanup_errno": None,
        }
        assert scan_root.call_count == 1
    start.assert_called_once()
    child.wait.assert_called_once()
    signal.assert_not_called()
    assert not io.paths


@pytest.mark.parametrize(
    ("mode", "attempts", "error"),
    [
        ("exhausted", 3, storage.LiveEntryVanished),
        ("deadline", 1, ValueError),
        ("allocated", 2, ValueError),
        ("missing_root", 1, OSError),
        ("permission", 1, OSError),
        ("symlink", 1, OSError),
    ],
)
def test_live_occupancy_recheck_is_bounded_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch, mode: str, attempts: int, error: type[Exception]
) -> None:
    gate = SimpleNamespace(storage=storage)
    worker = eda.EdaWorker(gate, operations, rendering, copying, installer)
    elapsed = 0.0

    def sleep(_: float) -> None:
        nonlocal elapsed
        if mode == "deadline":
            elapsed = 1

    monkeypatch.setattr(eda.time, "sleep", sleep)
    monkeypatch.setattr(eda.os, "times", lambda: (0, 0, 0, 0, elapsed))
    errors = {
        "missing_root": errno.ENOENT,
        "permission": errno.EACCES,
        "symlink": errno.ELOOP,
    }
    calls = 0

    def size(job: str, live: bool = False) -> tuple[int, int, str]:
        nonlocal calls
        assert job == "/owned/job" and live
        calls += 1
        if mode in errors:
            raise OSError(errors[mode], "fixed fixture")
        if mode == "allocated" and calls == 2:
            return 1, 101, "stable"
        raise storage.LiveEntryVanished(errno.ENOENT, "fixed fixture")

    monkeypatch.setattr(worker, "size", size)
    session = SimpleNamespace(check=Mock())
    with pytest.raises(error) as failed:
        worker.measure_live(session, "/owned/job", 1, 100)
    assert calls == attempts
    if mode in errors:
        assert not isinstance(failed.value, storage.LiveEntryVanished)
    if mode in ("deadline", "allocated"):
        assert str(failed.value) == "native_worker_owned_process_limit"


def inventory_worker() -> eda.EdaWorker:
    return eda.EdaWorker(SimpleNamespace(storage=storage), None, None, None, None)


@pytest.mark.parametrize("code", [errno.EACCES, errno.ENOENT, errno.EIO])
def test_hidden_second_netlist_cannot_prove_uniqueness(tmp_path, monkeypatch, code):
    nested = tmp_path / "branch"
    nested.mkdir()
    (tmp_path / "input.scs").touch()
    (nested / "input.scs").touch()
    real_scan = os.scandir

    def scan(path):
        if Path(path) == nested:
            raise OSError(code, "synthetic directory failure")
        return real_scan(path)

    with monkeypatch.context() as guarded:
        guarded.setattr(os, "scandir", scan)
        with pytest.raises(OSError) as error:
            inventory_worker().find_input(tmp_path.as_posix())
        assert error.value.errno == code
    with pytest.raises(ValueError, match="unique_effective_input_required"):
        inventory_worker().find_input(tmp_path.as_posix())
    (nested / "input.scs").unlink()
    assert Path(inventory_worker().find_input(tmp_path.as_posix())) == tmp_path / "input.scs"


@pytest.mark.parametrize("listed_dir", [True, False])
def test_inconsistent_inventory_entry_kind(tmp_path, monkeypatch, listed_dir):
    (tmp_path / "input.scs").touch()
    hidden = tmp_path / "branch"
    if listed_dir:
        hidden.touch()
    else:
        hidden.mkdir()
    dirs, files = (["branch"], []) if listed_dir else ([], ["branch"])
    rows = [(tmp_path.as_posix(), dirs, files + ["input.scs"])]
    monkeypatch.setattr(os, "walk", Mock(return_value=rows))
    with pytest.raises(ValueError, match="netlist_inventory"):
        inventory_worker().find_input(tmp_path.as_posix())


def removed_entry():
    return storage.LiveEntryVanished(errno.ENOENT, "removed during enumeration")


@pytest.fixture
def active_job(monkeypatch):
    engine = inventory_worker()
    sizes = Mock()
    monkeypatch.setattr(engine, "size", sizes)
    monkeypatch.setattr(eda.time, "sleep", Mock())
    session = SimpleNamespace(check=Mock())

    def run(owner, guard, *_):
        guard.check()

    owner = SimpleNamespace(
        rt=SimpleNamespace(eda=engine),
        legacy=SimpleNamespace(Source9MosJob=SimpleNamespace(run=run)),
        owned="external/cell",
        job="writer",
        copy="copy",
        scope={"valid_until_unix": time.time() + 60},
        limit=32768 + 100,
    )

    def measure():
        return ota._OtaJob.run(owner, session, None, None, None, None, None)

    return measure, sizes, owner, session


def test_writer_retry_charges_complete_tree_and_external_tree(active_job):
    measure, sizes, _, _ = active_job
    sizes.side_effect = [(8, 2, ""), removed_entry(), removed_entry(), (1, 72, ""), (20, 4, "")]
    measure()
    assert sizes.call_args_list == [
        call("copy"),
        call("writer", live=True),
        call("writer", live=True),
        call("writer", live=True),
        call("external", live=True),
    ]


@pytest.mark.parametrize("writer", [(73, 2, ""), (1, 73, "")])
def test_writer_retry_still_rejects_combined_excess(active_job, writer):
    measure, sizes, _, _ = active_job
    sizes.side_effect = [(8, 2, ""), removed_entry(), writer, (20, 4, "")]
    with pytest.raises(ValueError, match="owned_process_limit"):
        measure()


def test_nested_retry_exhaustion_is_classified(active_job):
    measure, sizes, _, _ = active_job
    sizes.side_effect = [(8, 2, ""), removed_entry(), removed_entry(), removed_entry()]
    with pytest.raises(storage.LiveEntryVanished) as error:
        measure()
    assert error.value.live_job_descendant
    assert sizes.call_count == 1 + eda.LIVE_SCAN_ATTEMPTS


@pytest.mark.parametrize("code", [errno.ENOENT, errno.EACCES, errno.EIO])
def test_root_and_permission_errors_after_transient_are_fatal(active_job, code):
    measure, sizes, _, _ = active_job
    sizes.side_effect = [(8, 2, ""), removed_entry(), OSError(code, "unavailable")]
    with pytest.raises(OSError) as error:
        measure()
    assert error.value.errno == code
    assert sizes.call_count == 3


@pytest.mark.parametrize("external", [False, True])
def test_recheck_approval_during_writer_and_external_retry(active_job, monkeypatch, external):
    measure, sizes, owner, _ = active_job
    scans = [(8, 2, "")]
    if external:
        scans.append((1, 72, ""))
    sizes.side_effect = [*scans, removed_entry()]
    monkeypatch.setattr(eda.time, "sleep", lambda _: owner.scope.update(valid_until_unix=0))
    with pytest.raises(ValueError, match="approval_expired"):
        measure()
    assert sizes.call_count == len(scans) + 1


def test_session_revocation_cannot_be_retried_as_file_loss(active_job):
    measure, sizes, _, session = active_job
    sizes.side_effect = [(8, 2, ""), removed_entry()]
    session.check.side_effect = [None, PermissionError("closed session")]
    with pytest.raises(PermissionError, match="closed session"):
        measure()
    assert sizes.call_count == 2
