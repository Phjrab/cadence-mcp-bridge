"""Actual storage accounting for a bounded repair campaign.

The operator's existing exclusive lock must span both observations and the
entire operation. Nothing here allocates, refunds or writes a reservation.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import stat
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge._layout_occupancy import MAX_DIRECTORY, MAX_PAGES, PAGE_NODES
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel

_MAX = (1 << 63) - 1
_Count = Annotated[int, Field(ge=0, le=_MAX)]


class DiskRejected(ValueError):
    """An unknown or exhausted resource state stops the campaign."""


class TreeUsage(VariableModel):
    """One complete retained root, including its directory entry."""

    nodes: Annotated[int, Field(ge=1, le=PAGE_NODES * MAX_PAGES)]
    logical_bytes: _Count
    allocated_bytes: Annotated[int, Field(ge=0, le=_MAX, multiple_of=512)]


class JobRoots(VariableModel):
    native: TreeUsage
    legacy: TreeUsage


class JobInventory(TreeUsage):
    """Aggregate of two equal passes by the trusted observer, never a tool argument."""

    roots: JobRoots
    hardlinked_entries: _Count
    layout_upper_bytes: _Count
    max_depth: Annotated[int, Field(ge=0, le=16)]
    largest_directory: Annotated[int, Field(ge=0, le=MAX_DIRECTORY)]
    pages: Annotated[int, Field(ge=1, le=MAX_PAGES)]
    tree_sha256: Digest
    passes: Annotated[int, Field(ge=2, le=2)]
    admission: bool

    @model_validator(mode="after")
    def reconcile(self) -> Self:
        a, b = self.roots.native, self.roots.legacy
        if (
            self.admission
            or self.tree_sha256 == ZERO_DIGEST
            or a.nodes + b.nodes != self.nodes
            or a.logical_bytes + b.logical_bytes != self.logical_bytes
            or a.allocated_bytes + b.allocated_bytes != self.allocated_bytes
            or self.pages != (self.nodes + PAGE_NODES - 1) // PAGE_NODES
            or self.hardlinked_entries > self.nodes - 2
            or self.max_depth > max(a.nodes, b.nodes) - 1
            or self.largest_directory > max(a.nodes, b.nodes) - 1
            or self.layout_upper_bytes > self.logical_bytes + self.allocated_bytes
        ):
            raise ValueError("retained_inventory_inconsistent")
        return self


class RetainedUsage(VariableModel):
    """All inputs are measured under the same lock. No proposed ceiling is credited."""

    jobs: JobInventory
    ledger_reserved_bytes: _Count
    active_ceiling_bytes: _Count
    outside_jobs_bytes: _Count
    owned_in_jobs_bytes: _Count

    @property
    def available(self) -> int:
        # Each physical path counts once. The existing reservation check
        # additionally protects all owned libraries, even nested ones.
        committed = max(
            self.jobs.logical_bytes,
            self.jobs.allocated_bytes,
            self.ledger_reserved_bytes + self.jobs.layout_upper_bytes + self.owned_in_jobs_bytes,
        )
        return self.active_ceiling_bytes - committed - self.outside_jobs_bytes

    def continues(self, previous: RetainedUsage) -> bool:
        return (
            self.ledger_reserved_bytes == previous.ledger_reserved_bytes
            and self.active_ceiling_bytes == previous.active_ceiling_bytes
            and self.outside_jobs_bytes >= previous.outside_jobs_bytes
            and self.owned_in_jobs_bytes >= previous.owned_in_jobs_bytes
            and self.jobs.layout_upper_bytes >= previous.jobs.layout_upper_bytes
            and all(
                new.nodes >= old.nodes
                and new.logical_bytes >= old.logical_bytes
                and new.allocated_bytes >= old.allocated_bytes
                for new, old in (
                    (self.jobs.roots.native, previous.jobs.roots.native),
                    (self.jobs.roots.legacy, previous.jobs.roots.legacy),
                )
            )
        )


class DiskObservation(VariableModel):
    """Trusted, live reading for the whole approval, across every control.

    used_bytes counts retained campaign data including failed operations.
    free_bytes is current filesystem space available to the worker.
    reserved_bytes is remaining unspent capacity promised to other work.
    reservations_sha256 pins those sibling commitments. ledger_sha256 pins
    the pre-campaign ledger prefix, excluding authorized append-only activity.
    The site must verify both against the registered historical anchors.
    """

    used_bytes: _Count
    free_bytes: _Count
    floor_bytes: _Count
    reserved_bytes: _Count
    reservations_sha256: Digest
    ledger_sha256: Digest
    retained: RetainedUsage | None = None

    @property
    def available(self) -> int:
        free = self.free_bytes - self.floor_bytes - self.reserved_bytes
        return free if self.retained is None else min(free, self.retained.available)


@dataclass(frozen=True)
class DiskTicket:
    operation_id: str
    max_bytes: int
    used_bytes: int | None = None


@dataclass(frozen=True)
class DiskGuard:
    lock: Callable[[], AbstractContextManager[object]]
    observe: Callable[[], DiskObservation]

    def _read(self, require_inventory: bool) -> DiskObservation:
        try:
            reading = DiskObservation.model_validate(self.observe().model_dump())
            if require_inventory and reading.retained is None:
                raise ValueError
            if ZERO_DIGEST in (reading.ledger_sha256, reading.reservations_sha256):
                raise ValueError
            return reading
        except Exception:
            raise DiskRejected("disk_observation_unavailable") from None

    @contextmanager
    def claim(
        self,
        operation_id: str,
        max_bytes: int,
        limit_bytes: int,
        *,
        require_inventory: bool = False,
    ) -> Iterator[DiskTicket]:
        """Yield full headroom or refuse. Persist the ticket even after a failed dispatch."""
        if (
            type(operation_id) is not str
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", operation_id)
            or type(max_bytes) is not int
            or type(limit_bytes) is not int
            or not 0 < max_bytes <= limit_bytes <= _MAX
        ):
            raise DiskRejected("disk_invalid_bound")
        ticket = DiskTicket(operation_id, max_bytes)
        complete = False
        with self.lock():
            before = self._read(require_inventory)
            if before.used_bytes + max_bytes > limit_bytes or before.available < max_bytes:
                raise DiskRejected("disk_limit")
            try:
                yield ticket
            finally:
                after = self._read(require_inventory)
                delta = after.used_bytes - before.used_bytes
                if (
                    delta < 0
                    or after.floor_bytes != before.floor_bytes
                    or after.reserved_bytes != before.reserved_bytes
                    or after.reservations_sha256 != before.reservations_sha256
                    or after.ledger_sha256 != before.ledger_sha256
                    or (after.retained is None) != (before.retained is None)
                    or (
                        before.retained is not None
                        and after.retained is not None
                        and not after.retained.continues(before.retained)
                    )
                ):
                    raise DiskRejected("disk_custody_changed")
                # A measured overrun is still real usage. Never charge the
                # requested allowance or infer a refund from deleted data.
                object.__setattr__(ticket, "used_bytes", delta)
                if delta > max_bytes or after.used_bytes > limit_bytes or after.available < 0:
                    raise DiskRejected("disk_limit")
            complete = True
        if not complete:  # An operator context must never swallow a failure.
            raise DiskRejected("disk_lock_suppressed_failure")


_FIXTURE_LOCK = threading.Lock()
_EMPTY = hashlib.sha256(b"[]").hexdigest()


def synthetic_disk(root: Path) -> DiskGuard:
    """Single-process fixture only. Count local revision payloads, never the session journal."""

    def observe() -> DiskObservation:
        if root.is_symlink() or not root.is_dir():
            raise ValueError
        total = 0
        for path in root.iterdir():
            if not re.fullmatch(r"r[0-9]{4}", path.name):
                continue
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError
            total += info.st_size
        return DiskObservation(
            used_bytes=total,
            free_bytes=shutil.disk_usage(root).free,
            floor_bytes=0,
            reserved_bytes=0,
            reservations_sha256=_EMPTY,
            ledger_sha256=_EMPTY,
        )

    return DiskGuard(lambda: _FIXTURE_LOCK, observe)
