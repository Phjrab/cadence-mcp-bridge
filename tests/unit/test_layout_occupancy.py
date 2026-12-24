"""Read-only census tests. All entries are disposable fixtures or virtual leaves."""

from __future__ import annotations

import errno
import os
import stat
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_storage_worker import TestIO

from cadence_mcp_bridge import _layout_occupancy as census
from cadence_mcp_bridge import _native_gate as legacy
from cadence_mcp_bridge import _storage_worker as storage

NATIVE = "native-mcp-v1-jobs"
LEGACY = "sim-mcp-v2-jobs"


@pytest.fixture
def io(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestIO]:
    fixture = TestIO(tmp_path, monkeypatch)
    monkeypatch.setattr(storage, "PosixIO", lambda: fixture)
    yield fixture
    assert not fixture.paths, "managed root and every descendant descriptor must close"


def measure(io: TestIO, guard: Callable[[], None] = lambda: None) -> dict[str, Any]:
    result: dict[str, Any] = census.measure(  # type: ignore[no-untyped-call]
        storage, str(io.root_path), guard
    )
    return result


def old_totals(io: TestIO) -> tuple[int, int]:
    gate = object.__new__(legacy.ConfirmedGate)
    gate.root = str(io.root_path)
    gate.storage = storage
    gate.accounting = SimpleNamespace(JOBS=NATIVE)
    totals: tuple[int, int] = gate.occupancy()  # type: ignore[no-untyped-call]
    return totals


def test_per_entry_blocks_sparse_files_and_layout_scope(
    io: TestIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = io.root_path / NATIVE / "copy"
    nested = io.root_path / LEGACY / "other" / "nested"
    job.mkdir(parents=True)
    nested.mkdir(parents=True)
    (job / "layout-intent.json").write_bytes(b"{}")
    (job / "sparse").write_bytes(b"s" * 700)
    (io.root_path / LEGACY / "alias").hardlink_to(job / "sparse")
    # A deeper marker cannot turn the containing job into a layout operation.
    (nested / "layout-intent.json").write_bytes(b"x")
    original = os.fstat

    def blocks(fd: int) -> Any:
        info: Any = original(fd)
        info.st_blocks = 2 if stat.S_ISDIR(info.st_mode) else 1
        return info

    monkeypatch.setattr(os, "fstat", blocks)
    result = measure(io)
    assert not result["admission"] and result["passes"] == 2
    assert result["tree_sha256"] == measure(io)["tree_sha256"]
    assert len(bytes.fromhex(result["tree_sha256"])) == 32
    assert result["nodes"] == 9 and result["hardlinked_entries"] == 2
    assert result["max_depth"] == 3 and result["largest_directory"] == 2
    assert result["roots"] == {
        "native": {"nodes": 4, "logical_bytes": 702, "allocated_bytes": 3072},
        "legacy": {"nodes": 5, "logical_bytes": 701, "allocated_bytes": 4096},
    }
    assert result["layout_upper_bytes"] == 1024 + 512 + 700
    assert (result["logical_bytes"], result["allocated_bytes"]) == old_totals(io) == (1403, 7168)


def test_global_pages_cover_both_roots_and_never_admit_partial_results(
    io: TestIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(census, "PAGE_NODES", 2)
    monkeypatch.setattr(census, "MAX_PAGES", 2)
    native, other = io.root_path / NATIVE, io.root_path / LEGACY
    native.mkdir()
    other.mkdir()
    (native / "a").touch()
    (native / "b").touch()
    result = measure(io)
    assert result["pages"] == 2 and result["nodes"] == 4
    (other / "one-over").touch()
    with pytest.raises(ValueError, match="page_limit"):
        measure(io)


def test_depth_directory_and_simultaneously_live_name_limits(
    io: TestIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = io.root_path / NATIVE
    (io.root_path / LEGACY).mkdir()
    for _ in range(16):
        parent /= "d"
    parent.mkdir(parents=True)
    assert measure(io)["max_depth"] == 16
    with monkeypatch.context() as limits:
        limits.setattr(census, "MAX_LIVE_NAMES", 15)
        with pytest.raises(ValueError, match="directory_bound"):
            measure(io)
    with monkeypatch.context() as limits:
        limits.setattr(census, "MAX_DIRECTORY", 1)
        (io.root_path / NATIVE / "second").touch()
        with pytest.raises(ValueError, match="directory_bound"):
            measure(io)
    (parent / "too-deep").touch()
    with pytest.raises(ValueError, match="depth"):
        measure(io)


@pytest.mark.parametrize("fault", ["missing", "wrong-type", "symlink", "vanished"])
def test_incomplete_or_unsafe_scan_never_returns_a_total(
    io: TestIO, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    (io.root_path / NATIVE).mkdir()
    other = io.root_path / LEGACY
    if fault == "wrong-type":
        other.touch()
    elif fault != "missing":
        other.mkdir()
        (other / "leaf").touch()
        original = io.open

        def interrupted(parent: int, name: str, **kwargs: bool) -> int:
            if name == "leaf":
                # The no-follow open returns ELOOP, even on hosts without symlink privileges.
                raise OSError(errno.ELOOP if fault == "symlink" else errno.ENOENT, "fixture")
            return original(parent, name, **kwargs)

        monkeypatch.setattr(io, "open", interrupted)
    with pytest.raises(ValueError, match="occupancy_io_error"):
        measure(io)


@pytest.mark.parametrize("fault", ["guard", "duplicate", "unknown-blocks"])
def test_inconclusive_guard_or_metadata_fails_closed(
    io: TestIO, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    (io.root_path / NATIVE).mkdir()
    (io.root_path / LEGACY).mkdir()
    fstat = os.fstat

    def without_blocks(fd: int) -> Any:
        info: Any = fstat(fd)
        del info.st_blocks
        return info

    if fault == "duplicate":
        monkeypatch.setattr(io, "names", lambda fd: ["x", "x"])
    if fault == "unknown-blocks":
        monkeypatch.setattr(os, "fstat", without_blocks)

    def guard() -> Any:
        return False if fault == "guard" else None

    with pytest.raises(ValueError, match="guard_result|directory_order|unstable_metadata"):
        measure(io, guard)


def test_guard_expiry_at_page_boundary_closes_suspended_walk(
    io: TestIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    (io.root_path / NATIVE / "job").mkdir(parents=True)
    (io.root_path / LEGACY).mkdir()
    monkeypatch.setattr(census, "PAGE_NODES", 1)

    def guard() -> None:
        if io.root_path / NATIVE in io.paths.values():
            assert io.root_path / NATIVE / "job" not in io.paths.values()
            raise ValueError("expired")

    with pytest.raises(ValueError, match="expired"):
        measure(io, guard)


@pytest.mark.parametrize("during_visit", [True, False])
def test_inode_drift_rejected_even_when_totals_are_identical(
    io: TestIO, monkeypatch: pytest.MonkeyPatch, during_visit: bool
) -> None:
    (io.root_path / NATIVE).mkdir()
    (io.root_path / LEGACY).mkdir()
    leaf = io.root_path / NATIVE / "unchanged-size"
    leaf.write_bytes(b"123")
    original = storage.metadata
    seen = 0

    def drifting(fd: int) -> list[Any]:
        nonlocal seen
        result: list[Any] = original(fd)  # type: ignore[no-untyped-call]
        if io.paths[fd] == leaf:
            seen += 1
            if seen >= (2 if during_visit else 3):
                result[1] += 1
        return result

    monkeypatch.setattr(storage, "metadata", drifting)
    with pytest.raises(ValueError, match="entry_changed" if during_visit else "tree_changed"):
        measure(io)


def test_over_32k_virtual_inventory_does_not_relax_legacy_gate(
    io: TestIO, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Real directory descriptors, virtual leaves. Avoid creating thousands of fixture files.
    for index in range(4):
        (io.root_path / NATIVE / str(index)).mkdir(parents=True)
    (io.root_path / LEGACY).mkdir()
    names, open_entry, fstat = io.names, io.open, os.fstat
    leaves = [f"v{i:04}" for i in range(8192)]

    def listing(fd: int) -> list[str]:
        return leaves if io.paths[fd].parent.name == NATIVE else names(fd)

    def visit(parent: int, name: str, **kwargs: bool) -> int:
        if name.startswith("v"):
            return io.directory(io.paths[parent] / name)
        return open_entry(parent, name, **kwargs)

    def virtual_stat(fd: int) -> Any:
        path = io.paths.get(fd)
        if path and path.name.startswith("v"):
            return SimpleNamespace(
                st_dev=1,
                st_ino=int(path.parent.name) * 8192 + int(path.name[1:]) + 1,
                st_mode=stat.S_IFREG | 0o600,
                st_nlink=1,
                st_blocks=1,
                st_size=10,
                st_mtime=1,
                st_ctime=1,
            )
        return fstat(fd)

    monkeypatch.setattr(io, "names", listing)
    monkeypatch.setattr(io, "open", visit)
    monkeypatch.setattr(os, "fstat", virtual_stat)
    result = measure(io)
    assert result["nodes"] == 32768 + 6 and result["pages"] == 9
    assert result["logical_bytes"] == 327680 and result["largest_directory"] == 8192
    assert result["admission"] is False
    with pytest.raises(ValueError, match="inventory traversal bound"):
        old_totals(io)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="requires Linux dirfds")
def test_real_descriptor_walk_rejects_links_and_preserves_files(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    native, legacy = root / NATIVE, root / LEGACY
    native.mkdir()
    legacy.mkdir()
    payload = native / "retained"
    payload.write_bytes(b"history")
    alias = legacy / "more"
    alias.hardlink_to(payload)
    report = census.measure(storage, str(root), lambda: None)  # type: ignore[no-untyped-call]
    assert report["nodes"] == 4
    assert report["logical_bytes"] == 2 * payload.stat().st_size
    assert report["allocated_bytes"] == sum(
        getattr(p.stat(), "st_blocks", -1) * 512 for p in (native, legacy, payload, alias)
    )
    assert report["hardlinked_entries"] == 2
    (legacy / "indirect").symlink_to(payload)
    with pytest.raises(ValueError, match="occupancy_io_error"):
        census.measure(storage, str(root), lambda: None)  # type: ignore[no-untyped-call]
    assert payload.read_bytes() == alias.read_bytes() == b"history"
