"""Exercise the packaged gate under both guest entries with disposable inputs only."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from test_layout_assura_guest import Guest, _grammar
from test_layout_owned_guest import PLAN, Site
from test_storage_worker import TestIO

from cadence_mcp_bridge import _native_gate as native
from cadence_mcp_bridge import _storage_worker as storage
from cadence_mcp_bridge.layout_site_admission import guest_asset

NATIVE = "native-mcp-v1-jobs"
LEGACY = "sim-mcp-v2-jobs"


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def sha(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def packaged() -> Any:
    m = ModuleType("fixed_layout_admission")
    exec(compile(guest_asset(), "layout_site.py", "exec"), m.__dict__)
    return m


class Rig:
    def __init__(self, root: Path, patch: pytest.MonkeyPatch) -> None:
        self.root = root.resolve()
        self.campaign = self.root / "campaign"
        self.nested = self.root / NATIVE / "prior"
        self.extras = self.root / "external"
        for folder in (self.campaign, self.nested, self.extras, self.root / LEGACY):
            folder.mkdir(parents=True, mode=0o700)
        (self.nested / "layout-intent.json").write_bytes(b"retained")
        (self.extras / "staging").write_bytes(b"charged")
        self.calls: list[tuple[bool, int | None]] = []
        self.locked = self.dedicated = False
        self.guard_count = self.intents = 0
        self.abort = ""
        self.io = TestIO(self.root, patch)
        patch.setattr(storage, "PosixIO", lambda: self.io)
        fstat = os.fstat
        self.free = 10_000_000
        self.destination = 10_000_000
        self.total = 20_000_000

        def status(fd: int) -> Any:
            info: Any = fstat(fd)
            if fd in self.io.paths:
                if stat.S_ISDIR(info.st_mode):
                    info.st_blocks = 0  # Stable synthetic directory allocation across hosts.
                if self.dedicated and self.io.paths[fd] == self.campaign:
                    info.st_dev += 1
            return info

        def volume(fd: int) -> Any:
            available = self.destination if self.io.paths[fd] == self.campaign else self.free
            return SimpleNamespace(
                f_frsize=1, f_bavail=available, f_bfree=available, f_blocks=self.total
            )

        patch.setattr(os, "fstat", status)
        patch.setattr(os, "fstatvfs", volume, raising=False)
        self.anchor = {"schema_version": 2}
        self.ceiling = {"result_ceiling_bytes": 2_000_000}
        self.counter = {"count": 2, "result_reserved_bytes": 100_000}
        self.records: list[Any] = [
            [{"operation_id": "b", "binding": {"reserve_bytes": 1000}}, {"status": "ok"}],
            [{"operation_id": "a", "binding": {"reserve_bytes": 2000}}, {"status": "ok"}],
        ]
        self.binding = {"resource_domain_sha256": "4" * 64, "identity_manifest_sha256": "3" * 64}
        self.profile = {
            "limits": dict(
                disk_floor_bytes=1_000,
                disk_floor_percent=10,
                result_reserved_bytes=self.ceiling["result_ceiling_bytes"],
            )
        }
        rig = self

        class Session:
            def __init__(self, root: str) -> None:
                assert not rig.locked and root == str(rig.root)
                self.root = root
                rig.locked = True

            def __enter__(self) -> Any:
                return self

            def __exit__(self, *args: object) -> None:
                assert rig.locked
                rig.locked = False

            def check(self) -> None:
                assert rig.locked
                if rig.abort == "lock":
                    raise ValueError

            def observe(self, binding: object) -> tuple[object, object]:
                self.check()
                assert binding == rig.binding
                return rig.counter, rig.records

            def reserve(self, *args: object) -> None:
                pytest.fail("layout must never reserve a native attempt")

        def activation() -> None:
            assert self.locked
            if self.abort == "revoked":
                raise ValueError

        g = object.__new__(native.ConfirmedGate)
        g.storage, g.root, g.anchor = storage, str(self.root), "3" * 64
        g.activation = activation
        g.runtime_sha = "1" * 64
        g.profile, g.profile_raw = self.profile, canonical(self.profile)
        g.probe_sha = "5" * 64
        g.registration = {"environment_sha256": sha(self.profile)}
        g.confirmation = SimpleNamespace(
            domain=lambda *args: (
                g.root,
                self.binding,
                "user",
                os.getuid() if hasattr(os, "getuid") else 0,
            )
        )
        g.probe = SimpleNamespace(
            observe=lambda p, e, h, n: dict(
                profile_sha256=e,
                probe_sha256=h,
                nonce=n,
                root_containment=True,
                workspace_writable=True,
                protected_roots_disjoint=True,
            )
        )
        g.accounting = SimpleNamespace(
            JOBS=NATIVE,
            LEDGER="ledger",
            ReservationSession=Session,
            read=lambda path: self.counter,
            identity_manifest=lambda *args: self.anchor,
            effective_policy=lambda *args: self.ceiling,
        )
        self.gate = g
        self.job: Any = SimpleNamespace(
            scope={"authority_sha256": "2" * 64}, paths={"root": str(self.campaign / "work")}
        )
        self.job.eda = self.job
        self.module = packaged()
        self.entry = self.module.LayoutAdmission(self.gate, self.resolve)
        self.register(self.job, 4096)

    def register(self, job: Any, limit: int) -> None:
        self.job = job
        job.gate = self.gate
        job.guard, job.begin, job.finish = self.guard, self.begin, self.finish
        job.admit = self.entry.admit
        self.policy: dict[str, Any] = dict(
            authority_sha256=job.scope["authority_sha256"],
            scope_sha256=sha(job.scope),
            resource_domain_sha256="4" * 64,
            runtime_sha256=self.gate.runtime_sha,
            ledger_sha256=sha([self.anchor, self.ceiling, self.counter, self.records[::-1]]),
            history_sha256="8" * 64,
            siblings_sha256="9" * 64,
            additional_reserved_bytes=333,
            prior_used_bytes=self.retained(),
            max_job_bytes=limit,
            campaign_limit_bytes=500_000,
            volume_bytes=0,
            expires_unix=int(time.time()) + 500,
            trees=[
                ["outside", str(self.extras)],
                ["owned", str(self.nested)],
                ["campaign", str(self.campaign)],
            ],
        )
        job.policy = self.policy
        self.packet = dict(
            request={"kind": "drc"}, scope_sha256=sha(job.scope), timeout_ms=59000, disk_bytes=limit
        )

    def retained(self) -> int:
        return sum(
            (p.stat().st_size + 511) // 512 * 512 for p in self.campaign.rglob("*") if p.is_file()
        )

    def guard(self) -> dict[str, object]:
        assert self.locked
        self.guard_count += 1
        if self.abort == "guard":
            raise ValueError
        return dict(
            history_sha256="8" * 64,
            siblings_sha256="9" * 64,
            additional_reserved_bytes=333,
            hard_quota_bytes=self.policy["max_job_bytes"],
        )

    def resolve(self, session: object, packet: dict[str, Any]) -> Any:
        assert self.locked
        self.job.session = session
        if "layout" in packet:
            assert packet["layout"] == PLAN.model_dump(mode="json")
            self.job.plan = PLAN
        return self.job

    def begin(self) -> None:
        assert self.locked
        if self.abort == "replay":
            raise ValueError
        self.intents += 1
        if self.abort == "after-begin":
            self.free = 1

    def finish(self, ok: bool, delta: int | None) -> None:
        assert self.locked
        self.calls.append((ok, delta))

    def invoke(self) -> None:
        with self.entry.admit(self.packet):
            pass


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Rig:
    return Rig(tmp_path, monkeypatch)


def test_packaged_guest_and_owned_worker(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    _grammar(guest_asset().decode("ascii"))
    copies = Site(rig.campaign, monkeypatch)
    rig.register(copies, 100_000)
    before = rig.retained()
    assert copies.save() == PLAN
    assert copies.calls == [False, True]
    assert rig.calls == [(True, rig.retained() - before)]
    assert 0 < rig.retained() - before < 100_000
    assert not rig.locked and not rig.io.paths


def test_actual_assura_entry_uses_same_gate(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    destination = rig.campaign / "worker"
    destination.mkdir(mode=0o700)
    checks = Guest(destination, monkeypatch)
    rig.register(checks, 8192)
    before = rig.retained()
    assert checks.run().count == 0 and checks.rig.calls == [False, True]
    assert rig.calls == [(True, rig.retained() - before)] and not rig.locked


@pytest.mark.parametrize(
    "fault",
    [
        "lock",
        "revoked",
        "guard",
        "ledger",
        "history",
        "sibling",
        "expired",
        "older-policy",
        "quota",
        "replay",
        "alias",
        "location",
        "missing",
        "immutable",
        "unresolved",
        "occupied",
        "campaign",
        "active",
        "reserved",
        "outside",
        "seal",
        "prior",
        "policy",
        "runtime",
    ],
)
def test_refuse_before_intent(rig: Rig, fault: str) -> None:
    p = rig.policy
    rig.abort = fault
    if fault == "ledger":
        rig.counter["count"] += 1
    if fault == "history":
        p["history_sha256"] = "a" * 64
    if fault == "sibling":
        p["siblings_sha256"] = "a" * 64
    if fault == "expired":
        p["expires_unix"] = int(time.time())
    if fault == "older-policy":
        rig.ceiling["result_ceiling_bytes"] += 1
    if fault == "quota":
        rig.packet["disk_bytes"] = 1
    if fault == "alias":
        p["trees"].append(["outside", str(rig.extras / "nested")])
    if fault == "location":
        rig.job.paths["root"] = str(rig.extras)
    if fault == "missing":
        p["trees"].append(["outside", str(rig.root / "missing")])
    if fault == "immutable":
        rig.counter["result_reserved_bytes"] += 1
    if fault == "unresolved":
        rig.records[0][1] = None
        p["ledger_sha256"] = sha([rig.anchor, rig.ceiling, rig.counter, rig.records[::-1]])
    if fault == "occupied":
        (rig.root / LEGACY / "large").write_bytes(b"x" * 1_999_999)
    if fault == "campaign":
        (rig.campaign / "prior").write_bytes(b"x" * 499_999)
        p["prior_used_bytes"] = rig.retained()
    if fault == "active":
        (rig.root / NATIVE / "active").touch()
    if fault == "reserved":
        rig.free = 2_000_000 + 3000 + 333 + 4096 - 1
    if fault == "outside":
        (rig.extras / "earlier").write_bytes(b"x" * 1_896_000)
    if fault == "seal":
        rig.binding["identity_manifest_sha256"] = "a" * 64
    if fault == "prior":
        p["prior_used_bytes"] = 512
    if fault == "policy":
        p["campaign_limit_bytes"] = True
    if fault == "runtime":
        p["runtime_sha256"] = "7" * 64
    with pytest.raises((ValueError, OSError)):
        rig.invoke()
    assert not rig.intents and not rig.calls and not rig.locked and not rig.io.paths


@pytest.mark.parametrize(
    "fault", ["failure", "ceiling", "after-begin", "uncertain", "old", "ledger"]
)
def test_retain_failures_overruns_and_unknown(rig: Rig, fault: str) -> None:
    rig.abort = fault
    with pytest.raises(ValueError), rig.entry.admit(rig.packet):
        (rig.campaign / "attempt").write_bytes(b"x" * (4097 if fault == "ceiling" else 2))
        if fault == "failure":
            raise ValueError
        if fault == "uncertain":
            rig.abort = "guard"
        if fault == "old":
            (rig.extras / "staging").write_bytes(b"different")
        if fault == "ledger":
            rig.records[0][1]["status"] = "other"
    expected = {"failure": 512, "ceiling": 4608, "after-begin": 0}.get(fault)
    assert rig.calls == [(False, expected)]
    assert not rig.locked and not rig.io.paths


def test_mount_counts_metadata_and_checks_its_own_floor(rig: Rig) -> None:
    rig.dedicated = True
    rig.total = rig.free = 1_000_000
    rig.policy.update(volume_bytes=rig.total + 512, prior_used_bytes=1_536)
    rig.destination = rig.total - 1024
    with rig.entry.admit(rig.packet):
        rig.destination -= 2048
    assert rig.calls == [(True, 2048)]
    rig.policy["campaign_limit_bytes"] = rig.total
    rig.destination = 100_000 + 4095
    rig.policy["prior_used_bytes"] = rig.total + 512 - rig.destination
    with pytest.raises(ValueError):
        rig.invoke()
    assert rig.intents == 1


def test_injected_report_and_changed_scanner_bound_fail(rig: Rig) -> None:
    rig.packet["observed"] = {}
    with pytest.raises(ValueError):
        rig.invoke()
    rig.module.MAX_LIVE_NAMES += 1
    with pytest.raises(ValueError):
        rig.module.LayoutAdmission(rig.gate, rig.resolve)
    assert not rig.intents


def test_capacity_lost_at_child_boundary_stops_before_program(rig: Rig) -> None:
    with pytest.raises(ValueError), rig.entry.admit(rig.packet) as job:
        rig.free = 1
        job.eda.program(job.session, None, [], "assura", 2, 4096)
    assert rig.calls == [(False, 0)] and not rig.locked


def test_large_live_scan_keeps_historical_gate_closed(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Virtual siblings exceed the old combined traversal cap in a real admission.
    for index in range(5):
        (rig.root / NATIVE / str(index)).mkdir()
    io = rig.io
    names, original, fstat = io.names, io.open, os.fstat
    leaves = [f"v{i:04}" for i in range(6800)]

    def listing(fd: int) -> list[str]:
        return leaves if io.paths[fd].name.isdecimal() else names(fd)

    def visit(parent: int, name: str, **kwargs: bool) -> int:
        if name.startswith("v"):
            return io.directory(io.paths[parent] / name)
        return original(parent, name, **kwargs)

    def virtual_stat(fd: int) -> Any:
        path = io.paths.get(fd)
        if path and path.name.startswith("v"):
            return SimpleNamespace(
                st_dev=1,
                st_ino=int(path.parent.name) * 8192 + int(path.name[1:]) + 1,
                st_mode=stat.S_IFREG | 0o600,
                st_nlink=1,
                st_blocks=0,
                st_size=10,
                st_mtime=1,
                st_ctime=1,
            )
        return fstat(fd)

    monkeypatch.setattr(io, "names", listing)
    monkeypatch.setattr(io, "open", visit)
    monkeypatch.setattr(os, "fstat", virtual_stat)
    with pytest.raises(ValueError, match="inventory traversal bound"):
        rig.gate.occupancy()  # type: ignore[no-untyped-call]
    rig.invoke()
    assert rig.guard_count > 50 and rig.calls == [(True, 0)]
    assert native.AGGREGATE_OCCUPANCY_MAX_NODES == 32768
    with pytest.raises(ValueError, match="inventory traversal bound"):
        rig.gate.occupancy()  # type: ignore[no-untyped-call]
    assert not rig.io.paths
