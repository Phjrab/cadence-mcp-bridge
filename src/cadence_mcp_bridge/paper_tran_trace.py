"""Optional per-call transient timing, separate from deterministic evidence identities."""

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from uuid import uuid4

_path: ContextVar[Path | None] = ContextVar("paper_trace", default=None)


@contextmanager
def tracing(journal: Path, enabled: bool) -> Iterator[Path | None]:
    if not enabled:
        yield None
        return
    root = journal.with_suffix(".reports")
    if any(p.is_symlink() or p.is_junction() for p in (root, *root.parents)):
        raise ValueError("linked trace directory")
    root.mkdir(parents=True, exist_ok=True)
    path = root / ("trace-" + uuid4().hex + ".jsonl")
    path.touch(exist_ok=False)
    token = _path.set(path)
    try:
        yield path
    finally:
        _path.reset(token)


@contextmanager
def span(stage: str, operation_id: str | None = None) -> Iterator[dict[str, Any]]:
    row: dict[str, Any] = {}
    path = _path.get()
    if path is None:
        yield row
        return
    start = time.monotonic()
    row.update(stage=stage, operation_id=operation_id, start_unix=time.time(), ok=False)
    try:
        yield row
        row["ok"] = True
    finally:
        row.update(end_unix=time.time(), seconds=time.monotonic() - start)
        with path.open("a", encoding="ascii") as stream:
            stream.write(json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n")
