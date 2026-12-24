"""Fixed Assura worker for an independently admitted, sealed layout revision.

All private resources come from the operator. Nothing in a request selects a
file, executable, environment, option, exporter or interpretation of a result.
"""

from __future__ import annotations

import hashlib
import os
import signal
import stat
import subprocess
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_documents import bounded_bytes, strict_document
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import DBU, ZERO_DIGEST
from cadence_mcp_bridge.layout_verification import (
    Count,
    FixedCheckProfile,
    LayoutCheckRequest,
    Mismatches,
    RuleId,
)
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, LogicalId, VariableModel

_REPORT_LIMIT = 1 << 20


class _Region(VariableModel):
    layer: BindingName
    box: tuple[DBU, DBU, DBU, DBU]

    @model_validator(mode="after")
    def ordered(self) -> Self:
        left, bottom, right, top = self.box
        if left > right or bottom > top:
            raise ValueError("assura_reversed_box")
        return self


class Extent(_Region):
    """One occupied rectangle on one layer from the reopened inventory."""

    object_id: LogicalId


class _Violation(_Region):
    rule_id: RuleId


class Marker(_Violation):
    object_ids: Annotated[tuple[LogicalId, ...], Field(max_length=128)]

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len(set(self.object_ids)) != len(self.object_ids):
            raise ValueError("assura_duplicate_object")
        return self


class CheckResult(VariableModel):
    request: LayoutCheckRequest
    profile: FixedCheckProfile
    report_sha256: Digest
    evidence: Literal["SYNTHETIC", "ASSURA"]
    markers: Annotated[tuple[Marker, ...], Field(max_length=4096)] = ()
    mismatched_nets: Mismatches = ()
    mismatched_devices: Mismatches = ()
    mismatched_pins: Mismatches = ()

    @property
    def count(self) -> int:
        return (
            len(self.markers)
            + len(self.mismatched_nets)
            + len(self.mismatched_devices)
            + len(self.mismatched_pins)
        )

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.evidence == "ASSURA" and not {
            "markers",
            "mismatched_nets",
            "mismatched_devices",
            "mismatched_pins",
        }.issubset(self.model_fields_set):
            raise ValueError("assura_missing_result_inventory")
        if (
            self.request.expected_profile_sha256 != self.profile.sha256
            or self.profile.kind != self.request.kind
            or self.profile.engine != "assura"
            or self.report_sha256 == ZERO_DIGEST
        ):
            raise ValueError("assura_result_identity")
        groups = self.mismatched_nets, self.mismatched_devices, self.mismatched_pins
        if (
            (self.request.kind == "drc" and any(groups))
            or (self.request.kind == "lvs" and self.markers)
            or any(len(g) != len(set(g)) for g in groups)
            or self.count > 4096
            or sum(len(m.object_ids) for m in self.markers) > 16384
        ):
            raise ValueError("assura_result_inventory")
        return self


class AssuraExport(VariableModel):
    """Bridge format written only by a reviewed installation-specific exporter."""

    request: LayoutCheckRequest
    layout_top: BindingName
    schematic_top: BindingName | None
    dbu_per_um: int
    complete: bool
    truncated: bool
    waived: Count
    verdict: Literal["CLEAN", "VIOLATIONS", "MATCH", "MISMATCH"]
    counts: tuple[Count, Count, Count, Count]
    markers: Annotated[tuple[_Violation, ...], Field(max_length=4096)]
    mismatched_nets: Mismatches
    mismatched_devices: Mismatches
    mismatched_pins: Mismatches

    @model_validator(mode="after")
    def require_complete(self) -> Self:
        expected = (
            len(self.markers),
            len(self.mismatched_nets),
            len(self.mismatched_devices),
            len(self.mismatched_pins),
        )
        success, failure = (
            ("CLEAN", "VIOLATIONS") if self.request.kind == "drc" else ("MATCH", "MISMATCH")
        )
        if (
            not self.complete
            or self.truncated
            or self.waived
            or self.counts != expected
            or self.verdict != (failure if any(expected) else success)
        ):
            raise ValueError("assura_incomplete_report")
        return self


def _associate(marker: _Violation, extents: tuple[Extent, ...]) -> Marker:
    # Include touching edges for spacing markers drawn in the gap.
    x0, y0, x1, y1 = marker.box
    ids = {
        e.object_id
        for e in extents
        if e.layer == marker.layer
        and e.box[0] <= x1
        and e.box[1] <= y1
        and e.box[2] >= x0
        and e.box[3] >= y0
    }
    return Marker(
        rule_id=marker.rule_id, layer=marker.layer, box=marker.box, object_ids=tuple(sorted(ids))
    )


class Custody(VariableModel):
    """Live measurements under the operator's exclusive EDA lock and OS quota."""

    binding: RevisionBinding
    layout_sha256: Digest
    profile: FixedCheckProfile
    extents: Annotated[tuple[Extent, ...], Field(max_length=16384)]
    hard_quota_bytes: Annotated[int, Field(gt=0)]
    used_bytes: Annotated[int, Field(ge=0)]


@dataclass(frozen=True)
class PinnedFile:
    path: Path
    sha256: str

    def verify(self) -> None:
        if not self.path.is_absolute() or self.path.resolve(strict=True) != self.path:
            raise ValueError("assura_indirection")
        info = self.path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size == 0
            or info.st_size > 1 << 30
            or (os.name == "posix" and info.st_mode & 0o022)
        ):
            raise ValueError("assura_unprotected_asset")
        with self.path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != self.sha256:
                raise ValueError("assura_pin_changed")


@dataclass(frozen=True)
class AssuraJob:
    """Private registration. The reviewed RSF selects these exact deck and option bytes."""

    root: Path
    profile: FixedCheckProfile
    engine: PinnedFile
    run_file: PinnedFile
    deck: Path
    options: Path
    exporter: PinnedFile
    observe: Callable[[], Custody]

    def check(self, request: LayoutCheckRequest, budget: int) -> Custody:
        if (
            self.profile.engine != "assura"
            or request.kind != self.profile.kind
            or request.expected_profile_sha256 != self.profile.sha256
            or self.engine.path.name != "assura"
            or self.run_file.path.suffix != ".rsf"
            or self.exporter.path.name != "assura-export"
            or self.root.resolve(strict=True) != self.root
            or not self.root.is_dir()
        ):
            raise ValueError("assura_registration_mismatch")
        live = Custody.model_validate(self.observe().model_dump())
        if (
            live.binding != request.binding
            or live.layout_sha256 != request.expected_layout_sha256
            or live.profile != self.profile
            or live.used_bytes > live.hard_quota_bytes
            or live.hard_quota_bytes > budget
        ):
            raise ValueError("assura_scope_changed")
        for pin in (
            self.engine,
            self.run_file,
            self.exporter,
            PinnedFile(self.deck, self.profile.deck_sha256),
            PinnedFile(self.options, self.profile.options_sha256),
        ):
            pin.verify()
        return live


def _remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _dispatch(job: AssuraJob, cwd: Path, deadline: float, *, export: bool) -> None:
    """The worker is a trusted POSIX process. No shell or user-specified argv."""
    kill_group = getattr(os, "killpg", None)
    kill_signal = getattr(signal, "SIGKILL", None)
    if os.name != "posix" or kill_group is None or kill_signal is None:
        raise ValueError("assura_posix_required")
    _remaining(deadline)
    args = [job.exporter.path] if export else [job.engine.path, job.run_file.path]
    proc = subprocess.Popen(
        args,
        start_new_session=True,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        code = proc.wait(timeout=_remaining(deadline))
    except BaseException:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                kill_group(proc.pid, kill_signal)
        proc.wait(timeout=2)
        raise
    if code:
        raise ValueError("assura_nonzero_exit")


def _result(request: LayoutCheckRequest, live: Custody, raw: bytes, deadline: float) -> CheckResult:
    report = strict_document(AssuraExport, raw)
    profile = live.profile
    if (
        report.request != request
        or report.layout_top != profile.layout_top
        or report.dbu_per_um != profile.dbu_per_um
        or report.schematic_top != (profile.schematic.top if profile.schematic else None)
    ):
        raise ValueError("assura_export_mismatch")
    markers = []
    for marker in report.markers:
        _remaining(deadline)
        markers.append(_associate(marker, live.extents))
    return CheckResult(
        request=request,
        profile=profile,
        report_sha256=hashlib.sha256(raw).hexdigest(),
        evidence="ASSURA",
        markers=tuple(markers),
        mismatched_nets=report.mismatched_nets,
        mismatched_devices=report.mismatched_devices,
        mismatched_pins=report.mismatched_pins,
    )


# Admission includes authorization, durable reservation, custody and hard quota.
# There is deliberately no default job or path-based registration via MCP.
Admission = Callable[[LayoutCheckRequest, float, int], AbstractContextManager[AssuraJob]]


class AssuraRunner:
    evidence = "ASSURA"

    def __init__(self, admit: Admission) -> None:
        self._admit = admit

    def run(
        self, request: LayoutCheckRequest, *, timeout_seconds: int, disk_bytes: int
    ) -> CheckResult:
        """Run once behind a journal. A failed attempt keeps all evidence and reservations."""
        try:
            if (
                type(timeout_seconds) is not int
                or type(disk_bytes) is not int
                or timeout_seconds <= 0
                or disk_bytes <= 0
            ):
                raise ValueError("assura_budget")
            request = LayoutCheckRequest.model_validate(request.model_dump())
            deadline = time.monotonic() + timeout_seconds
            with self._admit(request, deadline, disk_bytes) as job:
                live = job.check(request, disk_bytes)
                _remaining(deadline)
                if live.used_bytes:
                    raise ValueError("assura_fresh_quota_required")
                cwd = job.root / request.operation_id
                cwd.mkdir(mode=0o700)
                created = cwd.lstat()
                report = cwd / "summary.json"
                for export in (False, True):
                    if os.path.lexists(report):
                        raise ValueError("assura_preexisting_report")
                    try:
                        _dispatch(job, cwd, deadline, export=export)
                    finally:
                        after = job.check(request, disk_bytes)
                        if (
                            after.extents != live.extents
                            or after.hard_quota_bytes != live.hard_quota_bytes
                            or cwd.resolve(strict=True) != cwd
                            or not os.path.samestat(created, cwd.lstat())
                        ):
                            raise ValueError("assura_changed_inventory")
                if report.lstat().st_nlink != 1:
                    raise ValueError("assura_shared_report")
                raw = bounded_bytes(report, min(_REPORT_LIMIT, after.used_bytes))
                result = _result(request, live, raw, deadline)
            _remaining(deadline)
            return result
        except (TimeoutError, subprocess.TimeoutExpired):
            raise LayoutRejected("assura_timeout") from None
        except Exception:
            raise LayoutRejected("assura_unverified") from None
