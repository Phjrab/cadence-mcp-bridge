"""Exercise cleanup state machine with actual temporary leaf data.

Windows tests emulate POSIX descriptor/permission metadata, not libc qualification.
The production PosixIO uses Linux dirfds; actual guest qualification is separate.
"""

from __future__ import annotations

import errno
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from cadence_mcp_bridge import _native_gate as gate_module
from cadence_mcp_bridge import _storage_worker as w


class TestIO:
    __test__ = False

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.paths: dict[int, Path] = {}
        self.next_fd = -100
        self.root_path = root
        self.rename_hook: Any = None
        self.fail_unlink = False
        self.emulated_unlinked_fds: set[int] = set()
        self.real_close = os.close
        self.bad_permission: set[str] = set()
        real_fstat, real_close, real_fsync = os.fstat, os.close, os.fsync
        actual_uid = os.getuid() if hasattr(os, "getuid") else 0

        def fstat(fd: int) -> Any:
            s = self.paths[fd].stat() if fd < 0 else real_fstat(fd)
            mode = s.st_mode
            if stat.S_ISDIR(mode):
                mode = stat.S_IFDIR | 0o700
            if stat.S_ISREG(mode):
                mode = stat.S_IFREG | (
                    0o644 if str(self.paths.get(fd)) in self.bad_permission else 0o600
                )
            return SimpleNamespace(
                st_dev=s.st_dev,
                st_ino=s.st_ino,
                st_mode=mode,
                st_nlink=s.st_nlink,
                st_size=s.st_size,
                st_mtime=s.st_mtime,
                st_ctime=s.st_ctime,
                st_uid=os.getuid() if hasattr(os, "getuid") else 0,
                st_gid=s.st_gid,
                st_blocks=(s.st_size + 511) // 512,
            )

        def close(fd: int) -> None:
            if fd in self.emulated_unlinked_fds:
                self.emulated_unlinked_fds.remove(fd)
            elif fd >= 0:
                real_close(fd)
            self.paths.pop(fd, None)

        monkeypatch.setattr(w.os, "fstat", fstat)
        monkeypatch.setattr(w.os, "close", close)
        monkeypatch.setattr(w.os, "fsync", lambda fd: real_fsync(fd) if fd >= 0 else None)
        monkeypatch.setattr(w.os, "getuid", lambda: actual_uid, raising=False)
        monkeypatch.setattr(
            w.os,
            "fstatvfs",
            lambda fd: SimpleNamespace(f_bavail=1000000, f_frsize=4096, f_blocks=2000000),
            raising=False,
        )

    def open(self, parent: int, name: str, directory: bool = False, create: bool = False) -> int:
        if not name or name in (".", "..") or "/" in name or "\x00" in name:
            raise ValueError("unsafe component")
        path = self.paths[parent] / name
        if path.is_symlink():
            raise OSError(errno.ELOOP, "link denied")
        if directory or path.is_dir():
            if not path.is_dir():
                raise OSError(
                    errno.ENOENT if not path.exists() else errno.ENOTDIR, "directory denied"
                )
            return self.directory(path)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL if create else os.O_RDONLY)
        self.paths[fd] = path
        return fd

    def directory(self, path: Path) -> int:
        self.next_fd -= 1
        self.paths[self.next_fd] = path
        return self.next_fd

    def account_home(self) -> str:
        return str(self.root_path)

    def root(self, path: str) -> int:
        return self.directory(Path(path))

    def canonical_root(self, fd: int) -> str:
        return str(self.paths[fd])

    def names(self, fd: int) -> list[str]:
        names = sorted(p.name for p in self.paths[fd].iterdir())
        if len(names) > w.MAX_NODES:
            raise ValueError("directory bound")
        return names

    def mkdir(self, parent: int, name: str) -> None:
        (self.paths[parent] / name).mkdir()

    def rename(self, parent: int, name: str, destination: int, leaf: str) -> None:
        source = self.paths[parent] / name
        if self.rename_hook:
            self.rename_hook(source)
        target = self.paths[destination] / leaf
        source.rename(target)
        # POSIX open descriptors retain the renamed inode. Track that move so
        # Windows emulation closes every handle before unlink, including the
        # original fingerprint handle and the reopened quarantine handle.
        for fd, path in self.paths.items():
            if fd >= 0 and path == source:
                self.paths[fd] = target

    def unlink(self, parent: int, name: str) -> None:
        if self.fail_unlink:
            raise OSError(errno.EIO, "injected delete failure")
        target = self.paths[parent] / name
        # Emulate POSIX unlink of an open file on Windows, which otherwise rejects it.
        for fd, path in self.paths.items():
            if fd >= 0 and path == target:
                self.real_close(fd)
                self.emulated_unlinked_fds.add(fd)
        target.unlink()


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestIO, int, Path]:
    for directory in (
        "sim-mcp-v2-jobs",
        "jobs",
        w.SPOOL,
        w.CONTROL + "/registrations",
        w.CONTROL + "/approvals",
        w.CONTROL + "/operations",
    ):
        (tmp_path / directory).mkdir(parents=True, exist_ok=True)
    (tmp_path / "sim-mcp-v2-jobs/counter.json").write_bytes(
        w.canonical(dict(campaign_id="AUTO-PHASE-01", count=62, result_reserved_bytes=7114588160))
    )
    io = TestIO(tmp_path, monkeypatch)
    return io, io.directory(tmp_path), tmp_path



@pytest.mark.parametrize("native_leaves, accepted", [(3, True), (4, False)])
def test_native_aggregate_occupancy_shares_one_budget(
    store: tuple[TestIO, int, Path],
    monkeypatch: pytest.MonkeyPatch,
    native_leaves: int,
    accepted: bool,
) -> None:
    io, parent, path = store
    native = path / "native-mcp-v1-jobs"
    native.mkdir()
    for index in range(native_leaves):
        (native / str(index)).write_bytes(b"x")
    counter = path / "sim-mcp-v2-jobs/counter.json"
    monkeypatch.setattr(w, "MAX_NODES", 4)
    monkeypatch.setattr(gate_module, "AGGREGATE_OCCUPANCY_MAX_NODES", 6)
    monkeypatch.setattr(w, "PosixIO", lambda: io)
    gate = object.__new__(gate_module.ConfirmedGate)
    gate.root = str(path)
    gate.storage = w
    gate.accounting = SimpleNamespace(JOBS=native.name)
    if accepted:
        logical, allocated = gate.occupancy()  # type: ignore[no-untyped-call]
        assert logical == native_leaves + counter.stat().st_size
        assert allocated > 0
    else:
        with pytest.raises(ValueError, match="inventory traversal bound"):
            gate.occupancy()  # type: ignore[no-untyped-call]
        with pytest.raises(ValueError, match="inventory traversal bound"):
            w.tree(io, parent, native.name, [0])  # type: ignore[no-untyped-call]
    assert set(io.paths) == {parent}


def test_native_aggregate_occupancy_keeps_tree_depth_limit(
    store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    io, parent, path = store
    nested = path / "native-mcp-v1-jobs"
    for _ in range(17):
        nested /= "child"
    nested.mkdir(parents=True)
    monkeypatch.setattr(w, "PosixIO", lambda: io)
    gate = object.__new__(gate_module.ConfirmedGate)
    gate.root = str(path)
    gate.storage = w
    gate.accounting = SimpleNamespace(JOBS="native-mcp-v1-jobs")
    with pytest.raises(ValueError, match="inventory traversal bound"):
        gate.occupancy()  # type: ignore[no-untyped-call]
    assert set(io.paths) == {parent}


def register(
    store: tuple[TestIO, int, Path], payload: bytes = b"disposable simulation intermediate"
) -> str:
    io, root, path = store
    identity = str(uuid4())
    directory = path / w.SPOOL / identity
    directory.mkdir()
    (directory / "payload.bin").write_bytes(payload)
    leaf = io.open(root, w.SPOOL, directory=True)
    child = io.open(leaf, identity, directory=True)
    try:
        fingerprint, _, content = w.payload_fingerprint(io, child)
    finally:
        os.close(child)
        os.close(leaf)
    record = dict(
        contract_version=1,
        artifact_uuid=identity,
        analysis_type="tran",
        measurement_extracted=True,
        replay_dependency=False,
        evidence_dependency=False,
        active_dependency=False,
        fingerprint=fingerprint,
        content_sha256=content,
    )
    (path / w.CONTROL / "registrations" / (identity + ".json")).write_bytes(w.canonical(record))
    return identity


def request_for(store: tuple[TestIO, int, Path], *identities: str) -> dict[str, Any]:
    io, root, _ = store
    s = w.snapshot(io, root, False)
    ids = ["sa-" + w.digest(["disposable", name]) for name in identities]
    selection = dict(snapshot_id=s["snapshot_id"], artifact_ids=ids)
    p = w.plan(s, selection)
    return dict(
        selection=selection,
        cleanup_plan_id=p["cleanup_plan_id"],
        plan_sha256=p["plan_sha256"],
        selected_artifact_ids=ids,
        operation_id=str(uuid4()),
        dry_run=False,
    )


def approve(store: tuple[TestIO, int, Path], request: dict[str, Any]) -> None:
    _, _, path = store
    approval = dict(
        contract_version=1,
        request_sha256=w.digest(request),
        selected_artifact_ids=request["selected_artifact_ids"],
        plan_sha256=request["plan_sha256"],
        user_selection="explicit-selected-items",
    )
    (path / w.CONTROL / "approvals" / (request["operation_id"] + ".json")).write_bytes(
        w.canonical(approval)
    )


def test_selected_leaf_delete_audit_and_restart_replay(store: tuple[TestIO, int, Path]) -> None:
    io, root, path = store
    a, b = register(store, b"A" * 5000), register(store, b"B" * 7000)
    request = request_for(store, a, b)
    # User selects only A from the concrete two-item plan.
    request["selected_artifact_ids"] = request["selected_artifact_ids"][:1]
    approve(store, request)
    ledger = (path / "sim-mcp-v2-jobs/counter.json").read_bytes()
    result = w.cleanup(io, root, request, False)
    assert result["state"] == "COMPLETE" and result["removed_logical_bytes"] == 5000
    assert result["actual_reclaimed_bytes"] is None and result["unlinked_allocated_bytes"] >= 5000
    assert not (path / w.SPOOL / a / "payload.bin").exists()
    assert (path / w.SPOOL / b / "payload.bin").read_bytes() == b"B" * 7000
    assert result["audit_recorded"] and result["reservation_refunded_bytes"] == 0
    assert (path / "sim-mcp-v2-jobs/counter.json").read_bytes() == ledger
    assert w.cleanup(io, root, json.loads(json.dumps(request)), False) == result
    forged = {**request, "selected_artifact_ids": ["sa-" + "f" * 64]}
    with pytest.raises(ValueError):
        w.cleanup(io, root, forged, False)


def test_missing_or_wrong_approval_and_dry_run_never_delete(
    store: tuple[TestIO, int, Path],
) -> None:
    io, root, path = store
    identity = register(store)
    request = request_for(store, identity)
    assert w.cleanup(io, root, request, False)["state"] == "DENIED"
    dry = w.cleanup(io, root, {**request, "dry_run": True}, False)
    assert (
        dry["state"] == "DRY_RUN" and not dry["removed_artifact_ids"] and not dry["audit_recorded"]
    )
    assert not list((path / w.CONTROL / "operations").iterdir())
    approve(store, request)
    approval = path / w.CONTROL / "approvals" / (request["operation_id"] + ".json")
    data = json.loads(approval.read_bytes())
    data["request_sha256"] = "0" * 64
    approval.write_bytes(w.canonical(data))
    assert w.cleanup(io, root, request, False)["state"] == "DENIED"
    assert (path / w.SPOOL / identity / "payload.bin").exists()


@pytest.mark.parametrize("changed", ["content", "plan", "active", "permission", "dependency"])
def test_revalidation_denies_changed_conditions(
    store: tuple[TestIO, int, Path], changed: str
) -> None:
    io, root, path = store
    identity = register(store)
    request = request_for(store, identity)
    approve(store, request)
    payload = path / w.SPOOL / identity / "payload.bin"
    if changed == "content":
        payload.write_bytes(b"new contents")
    elif changed == "plan":
        request["plan_sha256"] = "0" * 64
        request["cleanup_plan_id"] = "sc-" + "0" * 64
    elif changed == "permission":
        io.bad_permission.add(
            str(path / w.CONTROL / "approvals" / (request["operation_id"] + ".json"))
        )
    elif changed == "dependency":
        record = path / w.CONTROL / "registrations" / (identity + ".json")
        value = json.loads(record.read_bytes())
        value["evidence_dependency"] = True
        record.write_bytes(w.canonical(value))
    if changed in ("content", "plan", "dependency", "active"):
        with pytest.raises(ValueError):
            w.cleanup(io, root, request, changed == "active")
    else:
        assert w.cleanup(io, root, request, False)["state"] == "DENIED"
    assert payload.exists()


def test_queued_job_blocks_unrelated_selected_cleanup(store: tuple[TestIO, int, Path]) -> None:
    io, root, path = store
    identity = register(store)
    queued = path / "jobs" / str(uuid4())
    queued.mkdir()
    (queued / "status.json").write_text('{"state":"queued"}', encoding="ascii")
    request = request_for(store, identity)
    approve(store, request)
    assert w.cleanup(io, root, request, False)["state"] == "DENIED"
    assert (path / w.SPOOL / identity / "payload.bin").exists()


def test_partial_delete_and_uncertain_retry_are_durable(store: tuple[TestIO, int, Path]) -> None:
    io, root, path = store
    a, b = register(store), register(store)
    request = request_for(store, a, b)
    approve(store, request)
    real_unlink = io.unlink
    calls = 0

    def failing(parent: int, name: str) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError(errno.EIO, "second unlink failure")
        real_unlink(parent, name)

    io.unlink = failing  # type: ignore[method-assign]
    result = w.cleanup(io, root, request, False)
    assert result["state"] == "PARTIAL" and len(result["removed_artifact_ids"]) == 1
    assert w.cleanup(io, root, request, False) == result and calls == 2
    assert (
        len(
            list(
                (path / w.CONTROL / "operations" / request["operation_id"] / "quarantine").iterdir()
            )
        )
        == 1
    )


def test_race_substitution_is_quarantined_never_unlinked(store: tuple[TestIO, int, Path]) -> None:
    io, root, path = store
    identity = register(store)
    request = request_for(store, identity)
    approve(store, request)

    def substitute(payload: Path) -> None:
        payload.rename(payload.parent / "original-preserved.bin")
        payload.write_bytes(b"different inode must not be deleted")

    io.rename_hook = substitute
    result = w.cleanup(io, root, request, False)
    assert result["state"] == "UNKNOWN" and not result["removed_artifact_ids"]
    assert (path / w.SPOOL / identity / "original-preserved.bin").exists()
    moved = path / w.CONTROL / "operations" / request["operation_id"] / "quarantine" / identity
    assert moved.read_bytes() == b"different inode must not be deleted"


def test_crash_intent_prevents_blind_reexecution(store: tuple[TestIO, int, Path]) -> None:
    io, root, path = store
    identity = register(store)
    request = request_for(store, identity)
    operation = path / w.CONTROL / "operations" / request["operation_id"]
    operation.mkdir()
    (operation / "intent.json").write_bytes(
        w.canonical(dict(request_sha256=w.digest(request), expected_bytes=10))
    )
    result = w.cleanup(io, root, request, False)
    assert result["state"] == "UNKNOWN" and result["audit_recorded"]
    assert (path / w.SPOOL / identity / "payload.bin").exists()


@pytest.mark.parametrize(
    "case", ["unregistered", "extra_leaf", "hardlink", "hash_bound", "partial_inventory"]
)
def test_unknown_disposable_or_incomplete_inventory_not_eligible(
    store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    io, root, path = store
    identity = register(store)
    if case == "unregistered":
        (path / w.CONTROL / "registrations" / (identity + ".json")).unlink()
    elif case == "extra_leaf":
        (path / w.SPOOL / identity / "unexpected.bin").write_bytes(b"keep")
    elif case == "hardlink":
        os.link(path / w.SPOOL / identity / "payload.bin", path / "external-link.bin")
    elif case == "hash_bound":
        monkeypatch.setattr(w, "MAX_HASH_BYTES", 1)
    else:
        monkeypatch.setattr(w, "MAX_NODES", 1)
    s = w.snapshot(io, root, False)
    assert not any(a["deletion_status"] == "ELIGIBLE" for a in s["artifacts"])
    if case == "partial_inventory":
        assert not s["coverage_complete"]


def test_protected_roots_are_not_traversed_and_public_payload_has_no_paths(
    store: tuple[TestIO, int, Path],
) -> None:
    io, root, path = store
    protected = path / "source-oa"
    protected.mkdir()
    (protected / "secret-file").write_bytes(b"private data")
    s = w.snapshot(io, root, False)
    raw = json.dumps(s)
    assert str(path) not in raw and "secret-file" not in raw and "private data" not in raw
    assert all(a["deletion_status"] != "ELIGIBLE" for a in s["artifacts"])


def test_inventory_symlink_escape_and_component_traversal_denied(
    store: tuple[TestIO, int, Path],
) -> None:
    io, root, path = store
    for component in ("..", "/tmp", "a/b", "\x00"):
        with pytest.raises(ValueError):
            io.open(root, component)
    outside = path / "protected-outside"
    outside.mkdir()
    try:
        (path / "jobs/escape").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit symlink fixture")
    s = w.snapshot(io, root, False)
    assert not s["coverage_complete"] and s["group_coverage"]["legacy"] == "PARTIAL"


def test_worker_rejects_malformed_and_artifact_substitution(
    store: tuple[TestIO, int, Path],
) -> None:
    io, root, _ = store
    identity = register(store)
    request = request_for(store, identity)
    for changed in (
        {**request, "path": "/tmp"},
        {**request, "dry_run": 1},
        {**request, "operation_id": "../"},
        {**request, "selected_artifact_ids": ["sa-" + "f" * 64]},
    ):
        with pytest.raises(ValueError):
            w.cleanup(io, root, changed, False)


def test_historical_groups_over_64_preserve_all_roots_and_plan_identity(
    store: tuple[TestIO, int, Path],
) -> None:
    from cadence_mcp_bridge.storage import StorageSnapshot, snapshot_digest

    io, root, path = store
    for _ in range(70):
        job = path / "jobs" / str(uuid4())
        job.mkdir()
        (job / "status.json").write_bytes(w.canonical({"state": "succeeded"}))
        (job / "output.bin").write_bytes(b"keep")
    for group in ("native-mcp-v1-jobs", "ade-pvt-qual-v1-jobs", "bias-headroom-v1-jobs"):
        job = path / group / str(uuid4())
        job.mkdir(parents=True)
        (job / "request.json").write_bytes(w.canonical({"analysis": "ac"}))
    job = path / "sim-mcp-v2-jobs" / str(uuid4())
    job.mkdir()
    (job / "request.json").write_bytes(w.canonical({"analysis": "dc"}))
    disposable = register(store)
    s = w.snapshot(io, root, False)
    assert s["coverage_complete"] and set(s["group_coverage"].values()) == {"SCANNED"}
    assert len(s["artifacts"]) < 20 and sum(a["job_count"] for a in s["artifacts"]) == 74
    assert s["snapshot_id"] == snapshot_digest(StorageSnapshot.model_validate(s))
    for group in ("legacy", "native", "diagnostic", "pvt", "headroom"):
        items = [a for a in s["artifacts"] if a["storage_group_id"] == group]
        assert items and all(a["deletion_status"] == "PROTECTED_OR_UNKNOWN" for a in items)
        assert all(a["job_id"] is None for a in items)
    expected = sum(
        p.stat().st_size for g in w.GROUPS for p in (path / g[1]).rglob("*") if p.is_file()
    )
    assert sum(a["size_bytes"] for a in s["artifacts"]) == expected
    # A hidden member change invalidates a plan for an unrelated disposable leaf.
    request = request_for(store, disposable)
    next((path / "jobs").iterdir()).joinpath("output.bin").write_bytes(b"changed")
    with pytest.raises(ValueError, match="stale"):
        w.cleanup(io, root, request, False)


def test_grouped_inventory_budget_exhaustion_stays_partial(
    store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    io, root, path = store
    for _ in range(5):
        job = path / "jobs" / str(uuid4())
        job.mkdir()
        (job / "status.json").write_bytes(w.canonical({"state": "succeeded"}))
    monkeypatch.setattr(w, "MAX_NODES", 4)
    s = w.snapshot(io, root, False)
    assert not s["coverage_complete"] and s["group_coverage"]["legacy"] == "PARTIAL"
    assert len(s["artifacts"]) <= 64


@pytest.mark.parametrize("group", [g[1] for g in w.GROUPS if g[0] != "disposable"])
def test_orphan_active_marker_in_every_historical_group_blocks_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, group: str
) -> None:
    process = SimpleNamespace(returncode=0, communicate=lambda: (b"python\n", b""))
    monkeypatch.setattr(w.subprocess, "Popen", lambda *args, **kwargs: process)
    assert not w.active_eda(str(tmp_path))
    marker = tmp_path / group / "active"
    marker.parent.mkdir()
    marker.write_bytes(b"unresolved queued operation")
    assert w.active_eda(str(tmp_path))


@pytest.fixture
def fresh_store(store: tuple[TestIO, int, Path]) -> tuple[TestIO, int, Path]:
    from cadence_mcp_bridge import _shared_reservations as a

    _, _, path = store
    (path / "run.lock").write_bytes(b"x")
    (path / a.JOBS).mkdir(mode=0o700)
    (path / a.REGISTRY).mkdir(mode=0o700)
    campaign = str(uuid4())
    baseline = dict(campaign_id=campaign, count=0, result_reserved_bytes=0)
    anchor = dict(
        schema_version=2,
        root_sha256=a.digest(str(path).encode("utf-8")),
        resource_domain_sha256="a" * 64,
        ledger_ref=a.LEDGER,
        baseline=baseline,
        legacy_operation_ids=[],
        policy=dict(campaign_id=campaign, attempt_ceiling=2, result_ceiling_bytes=131072),
    )
    (path / a.LEDGER).write_bytes(a.canonical(baseline))
    (path / a.REGISTRY / "manifest.json").write_bytes(a.canonical(anchor))
    index = path / ".cadence_mcp-domain"
    index.mkdir(mode=0o700)
    (index / "manifest.json").write_bytes(
        a.canonical(
            dict(
                schema_version=1,
                root=str(path),
                resource_domain_sha256="a" * 64,
                identity_manifest_sha256=a.digest(a.canonical(anchor)),
                plan_sha256="b" * 64,
            )
        )
    )
    return store


def test_fresh_storage_zero_consumed_exhausted_and_power_counters(
    fresh_store: tuple[TestIO, int, Path],
) -> None:
    from pydantic import TypeAdapter

    from cadence_mcp_bridge import _shared_reservations as a
    from cadence_mcp_bridge.power_measurements import RegisteredPowerCounter
    from cadence_mcp_bridge.storage import StorageSnapshot, snapshot_digest

    io, root, path = fresh_store
    anchor = a.read(str(path / a.REGISTRY / "manifest.json"))
    binding = dict(
        root_sha256=anchor["root_sha256"],
        resource_domain_sha256="a" * 64,
        ledger_ref=a.LEDGER,
        identity_manifest_sha256=a.digest(a.canonical(anchor)),
        grant_sha256="b" * 64,
        runner_sha256="c" * 64,
        plan_sha256="d" * 64,
        execution_input_sha256="e" * 64,
        expires_at=4000000000,
        max_attempts=2,
        max_reserved_bytes=131072,
        reserve_bytes=65536,
        disk_floor_bytes=0,
    )
    for count in range(3):
        before = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
        value = w.snapshot(io, root, False)
        snapshot = StorageSnapshot.model_validate(value)
        assert snapshot.snapshot_id == snapshot_digest(snapshot)
        assert snapshot.spectre_attempts == count
        assert snapshot.result_ceiling_bytes == 131072
        assert snapshot.ledger_policy is not None
        assert snapshot.ledger_policy.campaign_id == anchor["policy"]["campaign_id"]
        counter = a.read(str(path / a.LEDGER))
        power = TypeAdapter(RegisteredPowerCounter).validate_python(
            dict(counter, policy=anchor["policy"])
        )
        assert power.count == count and power.result_reserved_bytes == count * 65536
        assert before == {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
        if count < 2:
            identity = str(uuid4())
            work = path / a.JOBS / identity / "work"
            work.mkdir(parents=True, mode=0o700)
            a.reserve(str(path), identity, binding)
    # A fully consumed domain remains readable; reading never reserves/refunds.
    assert w.snapshot(io, root, False)["reserved_result_bytes"] == 131072


@pytest.mark.parametrize(
    "change",
    ["campaign", "ceiling", "anchor", "lost-slot", "policy-reset", "legacy-fallback", "index"],
)
def test_fresh_storage_rejects_forged_or_unconserved_policy(
    fresh_store: tuple[TestIO, int, Path],
    change: str,
) -> None:
    from cadence_mcp_bridge import _shared_reservations as a

    io, root, path = fresh_store
    counter = a.read(str(path / a.LEDGER))
    anchor_path = path / a.REGISTRY / "manifest.json"
    anchor = a.read(str(anchor_path))
    if change == "campaign":
        counter["campaign_id"] = str(uuid4())
    elif change == "ceiling":
        counter["result_reserved_bytes"] = 131073
    elif change == "anchor":
        anchor["root_sha256"] = "b" * 64
        anchor_path.write_bytes(a.canonical(anchor))
    elif change == "policy-reset":
        anchor["policy"]["result_ceiling_bytes"] = 1048576
        anchor_path.write_bytes(a.canonical(anchor))
    elif change == "legacy-fallback":
        counter.update(campaign_id="AUTO-PHASE-01", count=62, result_reserved_bytes=7114588160)
    elif change == "index":
        index = path / ".cadence_mcp-domain" / "manifest.json"
        registration = a.read(str(index))
        registration["root"] = str(path / "new-domain")
        index.write_bytes(a.canonical(registration))
    else:
        counter.update(count=1, result_reserved_bytes=65536)
    (path / a.LEDGER).write_bytes(a.canonical(counter))
    before = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    with pytest.raises(ValueError):
        w.snapshot(io, root, False)
    assert before == {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_fresh_standalone_legacy_deployment_cannot_import_cwd_code(
    fresh_store: tuple[TestIO, int, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    io, root, path = fresh_store
    # The old standalone worker is not a verified schema3 generic bundle.
    # An attacker-controlled CWD sibling must never be imported as accounting.
    (path / "reservations.py").write_text("raise AssertionError('untrusted import executed')")
    monkeypatch.setattr(w, "__package__", "")
    before = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="fixed asset location"):
        w.snapshot(io, root, False)
    assert before == {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}


@pytest.mark.parametrize("lock_held", [True, False])
def test_retained_v6_snapshot_power_observation_and_policy_tamper(fresh_store, lock_held):
    from pydantic import TypeAdapter

    from cadence_mcp_bridge import _shared_reservations as a
    from cadence_mcp_bridge.power_measurements import RegisteredPowerCounter
    from cadence_mcp_bridge.storage import StorageSnapshot, snapshot_digest

    io, root, path = fresh_store
    baseline = dict(campaign_id="AUTO-PHASE-01", count=82, result_reserved_bytes=9798942720)
    anchor = a.read(str(path / a.REGISTRY / "manifest.json"))
    anchor.pop("policy")
    anchor.update(schema_version=1, baseline=baseline)
    (path / a.REGISTRY / "manifest.json").write_bytes(a.canonical(anchor))
    index_path = path / ".cadence_mcp-domain" / "manifest.json"
    index = a.read(str(index_path))
    index["identity_manifest_sha256"] = a.digest(a.canonical(anchor))
    index_path.write_bytes(a.canonical(index))
    (path / a.LEDGER).write_bytes(a.canonical(baseline))
    upgrade = dict(
        schema_version=6,
        kind="EXPLICIT_RETAINED_RESULT_LIMIT_16GIB",
        root_sha256=anchor["root_sha256"],
        resource_domain_sha256=anchor["resource_domain_sha256"],
        identity_manifest_sha256=a.digest(a.canonical(anchor)),
        policy_sha256=a.RESULT_POLICY_SHA,
        baseline=baseline,
        plan_sha256="f" * 64,
        operator_authority="SYNTHETIC NOT HUMAN CONSENT",
    )
    policy_path = path / a.REGISTRY / a.RESULT_POLICY_FILE
    policy_path.write_bytes(a.canonical(upgrade))
    before = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    snapshot = StorageSnapshot.model_validate(w.snapshot(io, root, False, lock_held=lock_held))
    assert snapshot.active_eda is (not lock_held)
    assert snapshot.coverage_complete is lock_held
    assert snapshot.contract_version == 3 and snapshot.result_ceiling_bytes == 17179869184
    assert snapshot.snapshot_id == snapshot_digest(snapshot)
    power = TypeAdapter(RegisteredPowerCounter).validate_python(
        dict(baseline, policy=snapshot.ledger_policy.model_dump())
    )
    assert power.result_reserved_bytes == 9798942720
    assert before == {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    upgrade["policy_sha256"] = "0" * 64
    policy_path.write_bytes(a.canonical(upgrade))
    with pytest.raises(ValueError, match="retained_policy_binding"):
        w.snapshot(io, root, False, lock_held=lock_held)
    assert a.read(str(path / a.LEDGER)) == baseline


@pytest.mark.parametrize("version", [7, 8, 9, 10, 11, 12, 13, 14, 15])
def test_retained_successor_capacity_appears_in_read_only_snapshot(fresh_store, version):
    from cadence_mcp_bridge import _shared_reservations as a
    from cadence_mcp_bridge.storage import StorageSnapshot, snapshot_digest

    io, root, path = fresh_store
    registry = path / a.REGISTRY
    anchor_path = registry / "manifest.json"
    anchor = a.read(str(anchor_path))
    anchor.pop("policy")
    prior_baseline = dict(campaign_id="AUTO-PHASE-01", count=82, result_reserved_bytes=9798942720)
    anchor.update(schema_version=1, baseline=prior_baseline)
    anchor_path.write_bytes(a.canonical(anchor))
    index_path = path / ".cadence_mcp-domain" / "manifest.json"
    index = a.read(str(index_path))
    index["identity_manifest_sha256"] = a.digest(a.canonical(anchor))
    index_path.write_bytes(a.canonical(index))
    (path / a.LEDGER).write_bytes(a.canonical(a.RESULT_POLICY_V7_BASELINE))
    prior = dict(
        schema_version=6, kind="EXPLICIT_RETAINED_RESULT_LIMIT_16GIB",
        root_sha256=anchor["root_sha256"], resource_domain_sha256=anchor["resource_domain_sha256"],
        identity_manifest_sha256=index["identity_manifest_sha256"],
        policy_sha256=a.RESULT_POLICY_SHA,
        baseline=prior_baseline, plan_sha256="1" * 64, operator_authority="fixture only",
    )
    prior_path = registry / a.RESULT_POLICY_FILE
    prior_path.write_bytes(a.canonical(prior))
    successor = dict(
        prior, schema_version=7, kind="EXPLICIT_RETAINED_RESULT_LIMIT_V7",
        policy_sha256=a.RESULT_POLICY_V7_SHA, baseline=a.RESULT_POLICY_V7_BASELINE,
        prior_receipt_sha256=a.digest(prior_path.read_bytes()),
    )
    successor_path = registry / a.RESULT_POLICY_V7_FILE
    successor_path.write_bytes(a.canonical(successor))
    _, policy_sha, ceiling, baseline, _, _ = a.RETAINED_SUCCESSORS[version]
    path_from = successor_path
    for successor_version in range(8, version + 1):
        name, pin, _, opening, _, _ = a.RETAINED_SUCCESSORS[successor_version]
        document = dict(successor, schema_version=successor_version,
                        kind=f"EXPLICIT_RETAINED_RESULT_LIMIT_V{successor_version}",
                        policy_sha256=pin, baseline=opening,
                        prior_receipt_sha256=a.digest(path_from.read_bytes()))
        path_from = registry / name
        path_from.write_bytes(a.canonical(document))
        (path / a.LEDGER).write_bytes(a.canonical(opening))
    # Lock-contended branch intentionally does not attest transaction history.
    before = {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}
    snapshot = StorageSnapshot.model_validate(w.snapshot(io, root, False, lock_held=False))
    assert not snapshot.coverage_complete and snapshot.active_eda
    assert snapshot.contract_version == version - 3
    assert snapshot.result_ceiling_bytes == ceiling
    assert snapshot.snapshot_id == snapshot_digest(snapshot)
    assert snapshot.ledger_policy is not None
    assert snapshot.ledger_policy.model_dump()["policy_sha256"] == policy_sha
    assert {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()} == before
    with pytest.raises(ValueError, match="slot_missing"):
        w.snapshot(io, root, False, lock_held=True)
    prior_path.unlink()
    with pytest.raises(ValueError, match="v7 predecessor"):
        w.snapshot(io, root, False, lock_held=False)


def fresh_binding(path: Path) -> dict[str, Any]:
    from cadence_mcp_bridge import _shared_reservations as accounting

    anchor = accounting.read(str(path / accounting.REGISTRY / "manifest.json"))
    return dict(
        root_sha256=anchor["root_sha256"], resource_domain_sha256="a" * 64,
        ledger_ref=accounting.LEDGER,
        identity_manifest_sha256=accounting.digest(accounting.canonical(anchor)),
        grant_sha256="b" * 64, runner_sha256="c" * 64, plan_sha256="d" * 64,
        execution_input_sha256="e" * 64, expires_at=4000000000,
        max_attempts=2, max_reserved_bytes=131072, reserve_bytes=65536, disk_floor_bytes=0,
    )


def test_busy_inventory_during_each_reservation_write_is_read_only_and_protected(
    fresh_store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cadence_mcp_bridge import _shared_reservations as accounting
    from cadence_mcp_bridge.storage import StorageSnapshot, snapshot_digest

    io, root, path = fresh_store
    register(fresh_store)
    identity = str(uuid4())
    (path / accounting.JOBS / identity / "work").mkdir(parents=True, mode=0o700)
    original_write = accounting.write_new
    observations = []
    lock_path = path / "run.lock"
    lock_before = lock_path.read_bytes()

    def paused_write(filename: str, value: Any) -> None:
        original_write(filename, value)
        # Windows byte-range locking prevents reading this exact held lock file.
        # Its identity/metadata are checked during observation and bytes afterward.
        lock_metadata = lock_path.stat()
        before = {
            leaf: leaf.read_bytes() for leaf in path.rglob("*")
            if leaf.is_file() and leaf != lock_path
        }
        result = w.snapshot(io, root, False, lock_held=False)
        parsed = StorageSnapshot.model_validate(result)
        assert parsed.snapshot_id == snapshot_digest(parsed)
        assert parsed.active_eda and not parsed.coverage_complete
        assert parsed.result_ceiling_bytes == 131072
        assert parsed.reserved_result_bytes == parsed.spectre_attempts * 65536
        assert all(item.deletion_status == "PROTECTED_OR_UNKNOWN" for item in parsed.artifacts)
        assert all(item.active_dependency for item in parsed.artifacts)
        assert before == {
            leaf: leaf.read_bytes() for leaf in path.rglob("*")
            if leaf.is_file() and leaf != lock_path
        }
        assert lock_metadata == lock_path.stat()
        observations.append((Path(filename).name, parsed.spectre_attempts))
        if Path(filename).name != "reservation-receipt.json":
            # The strict transaction audit is still required by spending/cleanup.
            with pytest.raises(ValueError):
                w.snapshot(io, root, False)

    monkeypatch.setattr(accounting, "write_new", paused_write)
    accounting.reserve(str(path), identity, fresh_binding(path))
    assert lock_before == lock_path.read_bytes()
    assert observations == [
        ("counter.json.ade-tmp", 0), (identity + ".json", 0),
        ("reservation-intent.json", 0), ("attempt-reserved", 0),
        ("reservation-receipt.json", 1),
    ]
    final = w.snapshot(io, root, False)
    assert final["coverage_complete"] and not final["active_eda"]
    assert final["spectre_attempts"] == 1 and final["reserved_result_bytes"] == 65536


@pytest.mark.parametrize("change", [
    "campaign", "ceiling", "bool", "orphan-bytes", "missing-bytes", "duplicate", "index", "anchor",
])
def test_busy_inventory_still_denies_malformed_counter_and_unknown_policy(
    fresh_store: tuple[TestIO, int, Path], change: str,
) -> None:
    from cadence_mcp_bridge import _shared_reservations as accounting

    io, root, path = fresh_store
    counter = accounting.read(str(path / accounting.LEDGER))
    if change == "campaign":
        counter["campaign_id"] = str(uuid4())
    elif change == "ceiling":
        counter.update(count=1, result_reserved_bytes=131073)
    elif change == "bool":
        counter["count"] = False
    elif change == "orphan-bytes":
        counter["result_reserved_bytes"] = 1
    elif change == "missing-bytes":
        counter["count"] = 1
    elif change == "index":
        (path / ".cadence_mcp-domain" / "manifest.json").write_bytes(b"{}")
    elif change == "anchor":
        (path / accounting.REGISTRY / "manifest.json").write_bytes(b"{}")
    raw = accounting.canonical(counter)
    if change == "duplicate":
        raw = raw[:-1] + b',"count":0}'
    (path / accounting.LEDGER).write_bytes(raw)
    before = {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}
    with pytest.raises(ValueError):
        w.snapshot(io, root, True, lock_held=False)
    assert before == {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}


@pytest.mark.parametrize("lock_errno", [errno.EAGAIN, errno.EACCES, errno.EIO])
@pytest.mark.parametrize("operation", ["inventory", "cleanup"])
def test_fixed_main_only_expected_contention_uses_partial_inventory(
    fresh_store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], lock_errno: int, operation: str,
) -> None:
    import sys

    io, _root, path = fresh_store
    request = request_for(fresh_store, register(fresh_store)) if operation == "cleanup" else {}
    encoded_request = w.canonical(request).hex()
    (path / "sim-mcp-v2-jobs/counter.json.ade-tmp").write_bytes(b"uncommitted")
    calls = []

    def contended(fd: int, mode: int) -> None:
        calls.append((fd, mode))
        raise OSError(lock_errno, "synthetic lock failure")

    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(
        flock=contended, LOCK_EX=2, LOCK_NB=4,
    ))
    monkeypatch.setattr(w, "PosixIO", lambda: io)
    monkeypatch.setattr(w, "ROOT", str(path))
    monkeypatch.setattr(sys, "argv", ["fixed-storage", operation, encoded_request])
    before = {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}
    if lock_errno == errno.EIO:
        with pytest.raises(OSError):
            w.main()
        assert capsys.readouterr().out == ""
    elif operation == "cleanup":
        with pytest.raises(ValueError, match="active EDA lock"):
            w.main()
        assert capsys.readouterr().out == ""
    else:
        w.main()
        output = json.loads(capsys.readouterr().out)
        assert output["active_eda"] and not output["coverage_complete"]
        assert output["spectre_attempts"] == output["reserved_result_bytes"] == 0
        assert output["result_ceiling_bytes"] == 131072
    assert len(calls) == 1
    assert before == {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}


@pytest.mark.skipif(os.name == "nt", reason="Requires real POSIX flock; covered by Ubuntu CI")
@pytest.mark.parametrize("operation", ["inventory", "cleanup"])
def test_fixed_main_real_reservation_lock_does_not_audit_an_incomplete_transaction(
    fresh_store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], operation: str,
) -> None:
    import sys

    from cadence_mcp_bridge import _shared_reservations as accounting

    io, _root, path = fresh_store
    request = request_for(fresh_store, register(fresh_store)) if operation == "cleanup" else {}
    encoded_request = w.canonical(request).hex()
    original_write = accounting.write_new
    observations = []
    identity = str(uuid4())
    (path / accounting.JOBS / identity / "work").mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(w, "PosixIO", lambda: io)
    monkeypatch.setattr(w, "ROOT", str(path))
    monkeypatch.setattr(sys, "argv", ["fixed-storage", operation, encoded_request])

    def paused_write(filename: str, value: Any) -> None:
        original_write(filename, value)
        if Path(filename).name != "counter.json.ade-tmp":
            return
        before = {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}
        # reserve() is holding its actual flock; main opens the same lock independently.
        if operation == "cleanup":
            with pytest.raises(ValueError, match="active EDA lock"):
                w.main()
            assert capsys.readouterr().out == ""
        else:
            w.main()
            observed = json.loads(capsys.readouterr().out)
            assert observed["active_eda"] and not observed["coverage_complete"]
            assert observed["spectre_attempts"] == observed["reserved_result_bytes"] == 0
            assert observed["result_ceiling_bytes"] == 131072
        assert before == {leaf: leaf.read_bytes() for leaf in path.rglob("*") if leaf.is_file()}
        observations.append(operation)

    monkeypatch.setattr(accounting, "write_new", paused_write)
    accounting.reserve(str(path), identity, fresh_binding(path))
    assert observations == [operation]


@pytest.mark.parametrize("busy", [False, True])
def test_fixed_dispatcher_checks_activation_after_actual_lock_decision(
    fresh_store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch, busy: bool,
) -> None:
    import sys

    io, _root, path = fresh_store
    sequence = []

    def lock(fd: int, mode: int) -> None:
        sequence.append("lock")
        if busy:
            raise OSError(errno.EAGAIN, "active transaction")

    def before() -> None:
        assert sequence == ["lock"]
        sequence.append("activation")

    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(flock=lock, LOCK_EX=2, LOCK_NB=4))
    monkeypatch.setattr(w, "PosixIO", lambda: io)
    monkeypatch.setattr(w, "active_eda", lambda root: False)
    original = w.snapshot

    def observe(*args: Any, **kwargs: Any) -> Any:
        assert sequence == ["lock", "activation"]
        assert kwargs["native_generic"] is False
        sequence.append("snapshot")
        return original(*args, **kwargs)

    monkeypatch.setattr(w, "snapshot", observe)
    before_bytes = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    result = w.execute_fixed(str(path), "inventory", {}, before=before)
    assert sequence == ["lock", "activation", "snapshot"]
    assert result["coverage_complete"] is (not busy)
    assert before_bytes == {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}


def test_fixed_dispatcher_failed_activation_prevents_inventory_and_cleanup(
    fresh_store: tuple[TestIO, int, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    io, _root, path = fresh_store
    request = request_for(fresh_store, register(fresh_store))
    monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(
        flock=lambda *_args: None, LOCK_EX=2, LOCK_NB=4,
    ))
    monkeypatch.setattr(w, "PosixIO", lambda: io)

    def denied() -> None:
        raise ValueError("exact activation drift")

    monkeypatch.setattr(w, "snapshot", lambda *_args, **_kw: pytest.fail("snapshot reached"))
    monkeypatch.setattr(w, "cleanup", lambda *_args, **_kw: pytest.fail("cleanup reached"))
    before = {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
    for action, payload in (("inventory", {}), ("cleanup", request)):
        with pytest.raises(ValueError, match="activation drift"):
            w.execute_fixed(str(path), action, payload, before=denied)
    assert before == {p: p.read_bytes() for p in path.rglob("*") if p.is_file()}
