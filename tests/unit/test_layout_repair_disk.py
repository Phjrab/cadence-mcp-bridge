"""Synthetic storage custody and headroom checks. No external worker or reservation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from cadence_mcp_bridge.layout_repair_disk import (
    DiskGuard,
    DiskObservation,
    DiskRejected,
    synthetic_disk,
)


class Meter:
    def __init__(self) -> None:
        self.live = DiskObservation(
            used_bytes=40,
            free_bytes=90,
            floor_bytes=10,
            reserved_bytes=20,
            reservations_sha256="1" * 64,
            ledger_sha256="2" * 64,
        )
        self.locked = False
        self.available = True
        self.reads = 0
        self.guard = DiskGuard(self.lock, self.observe)

    @contextmanager
    def lock(self) -> Iterator[None]:
        assert not self.locked
        self.locked = True
        try:
            yield
        finally:
            self.locked = False

    def observe(self) -> DiskObservation:
        assert self.locked
        self.reads += 1
        if not self.available:
            raise OSError("private observation detail")
        return self.live

    def change(self, **fields: object) -> None:
        self.live = self.live.model_copy(update=fields)


def test_only_actual_campaign_growth_is_charged_on_success_and_failure() -> None:
    meter = Meter()
    original = meter.live
    with meter.guard.claim("copy", 60, 100) as first:
        assert meter.live == original and meter.locked and first.used_bytes is None
        assert first.max_bytes == 60 and first.operation_id == "copy"
        meter.change(used_bytes=43, free_bytes=87)
    assert first.used_bytes == 3 and not meter.locked
    with meter.guard.claim("read", 57, 100) as second:
        # Free-space drift is not the amount billed to the campaign.
        meter.change(free_bytes=86)
    assert second.used_bytes == 0
    with pytest.raises(RuntimeError, match="failed"), meter.guard.claim("drc", 56, 100) as third:
        meter.change(used_bytes=50, free_bytes=79)
        raise RuntimeError("failed")
    assert third.used_bytes == 7 and meter.reads == 6 and not meter.locked
    assert meter.live.ledger_sha256 == original.ledger_sha256
    assert meter.live.reservations_sha256 == original.reservations_sha256


@pytest.mark.parametrize(
    ("maximum", "limit"), [(0, 100), (True, 100), (1, True), (61, 101), (60, 99)]
)
def test_no_dispatch_if_campaign_or_free_space_cannot_fit(maximum: int, limit: int) -> None:
    meter = Meter()
    with pytest.raises(DiskRejected), meter.guard.claim("op", maximum, limit):
        pytest.fail("must not dispatch")
    assert not meter.locked


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ledger_sha256", "3" * 64),
        ("reservations_sha256", "4" * 64),
        ("floor_bytes", 9),
        ("reserved_bytes", 19),
        ("used_bytes", 39),
        ("used_bytes", False),
    ],
)
def test_unattributable_changes_do_not_fabricate_a_charge(field: str, value: object) -> None:
    meter = Meter()
    with pytest.raises(DiskRejected), meter.guard.claim("op", 60, 100) as ticket:
        meter.change(**{field: value})
    assert ticket.used_bytes is None and not meter.locked


def test_postflight_failure_is_observable_even_when_worker_failed() -> None:
    meter = Meter()
    with (
        pytest.raises(DiskRejected, match="unavailable"),
        meter.guard.claim("copy", 10, 100) as ticket,
    ):
        meter.available = False
        raise RuntimeError("failed")
    assert ticket.used_bytes is None and not meter.locked
    with pytest.raises(DiskRejected, match="unavailable"), meter.guard.claim("op", 10, 100):
        pytest.fail("must not dispatch")


@pytest.mark.parametrize(("used", "free"), [(51, 79), (49, 29)])
def test_known_overrun_keeps_actual_delta_and_stops(used: int, free: int) -> None:
    meter = Meter()
    with (
        pytest.raises(DiskRejected, match="disk_limit"),
        meter.guard.claim("op", 10, 100) as ticket,
    ):
        meter.change(used_bytes=used, free_bytes=free)
    assert ticket.used_bytes == used - 40


def test_synthetic_observer_counts_only_regular_revision_files(tmp_path: Path) -> None:
    guard = synthetic_disk(tmp_path)
    (tmp_path / "r0001").write_bytes(b"abc")
    (tmp_path / "journal.sqlite").write_bytes(b"unrelated data")
    with guard.claim("op", 5, 8) as ticket:
        (tmp_path / "r0002").write_bytes(b"xy")
    assert ticket.used_bytes == 2 and guard.observe().used_bytes == 5
    with pytest.raises(DiskRejected), guard.claim("next", 4, 8):
        pytest.fail("cannot spend consumed bytes again")
    (tmp_path / "r0003").mkdir()
    with pytest.raises(DiskRejected), guard.claim("op", 1, 8):
        pytest.fail("must not dispatch")
    assert (tmp_path / "r0001").read_bytes() == b"abc"
