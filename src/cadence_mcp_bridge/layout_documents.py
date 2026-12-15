"""Strict local layout inputs shared by offline validators."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any

from pydantic import BaseModel


def bounded_bytes(path: Path, limit: int) -> bytes:
    """Read one bounded regular file, rejecting symlinks and junctions in the path."""
    path = path.absolute()
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("indirection")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise ValueError("bounded_regular_document_required")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversized")
    return raw


def _unique_pairs(rows: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(rows)
    if len(rows) != len(result):
        raise ValueError("duplicate_json_field")
    return result


def strict_document[T: BaseModel](model: type[T], raw: bytes) -> T:
    """Reject duplicate keys before typed JSON validation can collapse them."""
    json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    return model.model_validate_json(raw)
