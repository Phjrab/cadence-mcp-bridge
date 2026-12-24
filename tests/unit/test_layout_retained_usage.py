"""Synthetic accounting for a retained census immediately before and after one job."""

from __future__ import annotations

from contextlib import nullcontext

import pytest
from pydantic import ValidationError

from cadence_mcp_bridge.layout_repair_disk import (
    DiskGuard,
    DiskObservation,
    DiskRejected,
    JobInventory,
    RetainedUsage,
)


def inventory(**changes: object) -> JobInventory:
    native = {"nodes": 3, "logical_bytes": 13, "allocated_bytes": 512}
    legacy = {"nodes": 1, "logical_bytes": 0, "allocated_bytes": 512}
    fields = {
        "nodes": 4,
        "logical_bytes": 13,
        "allocated_bytes": 1024,
        "roots": {"native": native, "legacy": legacy},
        "hardlinked_entries": 0,
        "layout_upper_bytes": 13,
        "max_depth": 2,
        "largest_directory": 1,
        "pages": 1,
        "tree_sha256": "3" * 64,
        "passes": 2,
        "admission": False,
    }
    return JobInventory.model_validate({**fields, **changes})


def observation() -> DiskObservation:
    return DiskObservation(
        used_bytes=17,
        free_bytes=300,
        floor_bytes=20,
        reserved_bytes=180,
        reservations_sha256="1" * 64,
        ledger_sha256="2" * 64,
        retained=RetainedUsage(
            jobs=inventory(),
            ledger_reserved_bytes=1100,
            active_ceiling_bytes=1200,
            outside_jobs_bytes=37,
            owned_in_jobs_bytes=0,
        ),
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("roots", {}),
        ("nodes", 3),
        ("logical_bytes", 12),
        ("allocated_bytes", 512),
        ("layout_upper_bytes", 1100),
        ("pages", 2),
        ("passes", 1),
        ("admission", True),
        ("tree_sha256", "0" * 64),
        ("max_depth", 17),
        ("largest_directory", 3),
        ("hardlinked_entries", 4),
    ],
)
def test_partial_or_incoherent_totals_are_not_observations(key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        inventory(**{key: value})


def test_ledger_floor_and_outside_libraries_all_bind() -> None:
    value = observation()
    assert value.retained is not None
    assert value.available == 50
    nested = value.retained.model_copy(update={"owned_in_jobs_bytes": 9})
    assert nested.available == 41
    assert nested.model_copy(update={"ledger_reserved_bytes": 40}).available == 139
    assert not value.retained.continues(nested)
    assert value.model_copy(update={"free_bytes": 225}).available == 25
    # The trees can also be larger than promises on the ledger.
    assert value.retained.model_copy(update={"ledger_reserved_bytes": 40}).available == 139
    guard = DiskGuard(nullcontext, lambda: value)
    with pytest.raises(DiskRejected, match="disk_limit"), guard.claim(
        "copy", 51, 1000, require_inventory=True
    ):
        pytest.fail("would displace prior claims")
    with guard.claim("copy", 50, 1000, require_inventory=True) as ticket:
        value = value.model_copy(
            update={
                "used_bytes": 19,
                "retained": value.retained.model_copy(update={"outside_jobs_bytes": 39}),
            }
        )
    assert ticket.used_bytes == 2


def test_native_missing_inventory_never_dispatches() -> None:
    value = observation().model_copy(update={"retained": None})
    guard = DiskGuard(nullcontext, lambda: value)
    with pytest.raises(DiskRejected, match="unavailable"), guard.claim(
        "copy", 1, 1000, require_inventory=True
    ):
        pytest.fail("native verification requires both roots and outside accounting")


@pytest.mark.parametrize(
    ("key", "new"),
    [("active_ceiling_bytes", 1250), ("ledger_reserved_bytes", 1099), ("outside_jobs_bytes", 36)],
)
def test_protected_history_and_policy_cannot_change_mid_job(key: str, new: int) -> None:
    value = observation()
    assert value.retained is not None
    guard = DiskGuard(nullcontext, lambda: value)
    after = value.retained.model_copy(update={key: new})
    with pytest.raises(DiskRejected, match="custody"), guard.claim(
        "copy", 12, 1000, require_inventory=True
    ):
        value = value.model_copy(update={"retained": after})
