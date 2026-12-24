"""Read-only retained storage census for a trusted, locked operator (Python 2.6).

This observer has no command line, network, journal, cleanup or reservation path.
It never produces an admission. The operator supplies a verified storage module,
its registered root, a finite process timeout and a live lock/ledger guard.
"""

# mypy: ignore-errors
# Python 2.6 has distinct I/O exceptions, no exception chaining and no yield from.
# ruff: noqa: UP028, UP024, B904
import hashlib
import json
import os
import stat
from itertools import islice

_AREAS = (("native", "native-mcp-v1-jobs"), ("legacy", "sim-mcp-v2-jobs"))
PAGE_NODES = 4096
MAX_PAGES = 32
MAX_DIRECTORY = 8192
MAX_LIVE_NAMES = 32768


def _frame(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii") + b"\n"


def _visit(storage, io, parent, name, area, depth, layout, live_names, remaining):
    if depth > 16:
        raise ValueError("occupancy_depth")
    if remaining[0] <= 0:
        raise ValueError("occupancy_page_limit")
    remaining[0] -= 1
    fd = io.open(parent, name, directory=depth == 0)
    try:
        meta = storage.metadata(fd)
        state = os.fstat(fd)
        regular = stat.S_ISREG(state.st_mode)
        directory = stat.S_ISDIR(state.st_mode)
        if (not depth and not directory) or not (regular or directory):
            raise ValueError("occupancy_entry_type")
        if state.st_nlink <= 0 or state.st_size < 0 or getattr(state, "st_blocks", -1) < 0:
            raise ValueError("occupancy_unstable_metadata")
        children = io.names(fd) if directory else []
        if len(children) > MAX_DIRECTORY or len(children) + live_names > MAX_LIVE_NAMES:
            raise ValueError("occupancy_directory_bound")
        if any(children[i - 1] >= children[i] for i in range(1, len(children))):
            raise ValueError("occupancy_directory_order")
        if depth == 1 and "layout-intent.json" in children:
            layout = True
        size = state.st_size if regular else 0
        blocks = state.st_blocks * 512
        fingerprint = _frame([area, depth, name, meta, blocks, len(children)])
        yield (
            area, depth, size, blocks, regular and state.st_nlink > 1,
            layout, len(children), fingerprint,
        )
        for child in children:
            stream = _visit(
                storage, io, fd, child, area, depth + 1, layout,
                live_names + len(children), remaining,
            )
            try:
                for entry in stream:
                    yield entry
            finally:
                stream.close()
        if storage.metadata(fd) != meta or os.fstat(fd).st_blocks != state.st_blocks:
            raise ValueError("occupancy_entry_changed")
    finally:
        os.close(fd)


def _entries(storage, io, root):
    # Neither the traversal budget nor the page stream restarts at a root boundary.
    remaining = [PAGE_NODES * MAX_PAGES]
    for area, name in _AREAS:
        stream = _visit(storage, io, root, name, area, 0, False, 0, remaining)
        try:
            for entry in stream:
                yield entry
        finally:
            stream.close()


def _counts():
    return {"nodes": 0, "logical_bytes": 0, "allocated_bytes": 0}


def _pass(storage, managed_root, guard):
    guard()
    io = storage.PosixIO()
    root = io.root(managed_root)
    result = _counts()
    totals = dict((key, _counts()) for key, name in _AREAS)
    result.update(
        roots=totals, pages=0, layout_upper_bytes=0, hardlinked_entries=0,
        max_depth=0, largest_directory=0,
    )
    entries = _entries(storage, io, root)
    try:
        identity = storage.metadata(root)
        seal = hashlib.sha256(_frame(identity))
        while True:
            guard()
            count = 0
            page = hashlib.sha256()
            for area, depth, size, blocks, linked, layout, width, record in islice(
                entries, PAGE_NODES
            ):
                count += 1
                page.update(record)
                for row in (totals[area], result):
                    row["nodes"] += 1
                    row["logical_bytes"] += size
                    row["allocated_bytes"] += blocks
                if layout:
                    result["layout_upper_bytes"] += max(size, blocks)
                result["hardlinked_entries"] += int(linked)
                result["max_depth"] = max(result["max_depth"], depth)
                result["largest_directory"] = max(result["largest_directory"], width)
            if count:
                seal.update(_frame([result["pages"], count, page.hexdigest()]))
                result["pages"] += 1
            if count < PAGE_NODES:
                break
        guard()
        if storage.metadata(root) != identity or not all(t["nodes"] for t in totals.values()):
            raise ValueError("occupancy_incomplete")
        result["tree_sha256"] = seal.hexdigest()
        return result
    finally:
        try:
            entries.close()
        finally:
            os.close(root)


def measure(storage, managed_root, guard):
    """Return complete, repeatable observations only. The guard raises on lost custody."""
    if not callable(guard) or not os.path.isabs(managed_root):
        raise ValueError("occupancy_guard_required")

    def checked():
        if guard() is not None:
            raise ValueError("occupancy_invalid_guard_result")

    try:
        first = _pass(storage, managed_root, checked)
        second = _pass(storage, managed_root, checked)
        if first != second:
            raise ValueError("occupancy_tree_changed")
        checked()
    except (OSError, IOError):
        raise ValueError("occupancy_io_error")
    first.update(admission=False, passes=2)
    return first
