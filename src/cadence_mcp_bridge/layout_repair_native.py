"""Private, admitted OA materialization for layout repair. No MCP configuration inputs."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Annotated, Protocol, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_documents import bounded_bytes
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_native import LayoutRegisteredLibrary
from cadence_mcp_bridge.layout_owned import Catalog, Layout
from cadence_mcp_bridge.layout_owned_native import (
    OwnedTarget,
    render_owned,
    validate_reopen,
    validate_saved,
)
from cadence_mcp_bridge.layout_rules import read_rule_pack
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)


class CopyBindings(VariableModel):
    """Private runtime projection sealed into the independently approved scope."""

    ocean: str
    libraries: Annotated[tuple[LayoutRegisteredLibrary, ...], Field(min_length=1, max_length=256)]


class CopyScope(VariableModel):
    """Operator-only, sealed into the confirmation. Each destination has its own library."""

    cell: BindingName
    catalog: Catalog
    source_sha256: Digest
    schematic_sha256: Digest
    rule_pack_sha256: Digest
    technology_sha256: Digest
    pdk_id: LogicalId
    ocean_sha256: Digest
    bindings_sha256: Digest
    targets: Annotated[tuple[OwnedTarget, ...], Field(min_length=1, max_length=101)]

    @model_validator(mode="after")
    def closed(self) -> Self:
        master = self.targets[0]
        owned = {t.library for t in self.targets}
        if (
            ZERO_DIGEST
            in (
                self.source_sha256,
                self.schematic_sha256,
                self.rule_pack_sha256,
                self.technology_sha256,
                self.ocean_sha256,
                self.bindings_sha256,
            )
            or len(owned) != len(self.targets)
            or owned & {master.schematic_library, master.technology_library}
            or any(
                t.cell != self.cell
                or t.schematic_cell != self.cell
                or t.schematic_library != master.schematic_library
                or t.technology_library != master.technology_library
                for t in self.targets
            )
            or any(d.cdf is None or d.cdf.master.library in owned for d in self.catalog.devices)
        ):
            raise ValueError("repair_scope_invalid")
        return self


class CopyIntent(VariableModel):
    scope_sha256: Digest
    revision_id: LogicalId
    expected_layout_sha256: Digest
    create: bool


class CopyObservation(VariableModel):
    """From the admitted worker under its lock, never synthesized from the request."""

    scope_sha256: Digest
    source_sha256: Digest
    schematic_sha256: Digest
    technology_sha256: Digest
    # Fingerprint of all OTHER protected dependencies and earlier revisions.
    protected_sha256: Digest
    # None iff the destination cell is absent.
    layout_tree_sha256: Digest | None
    hard_quota_bytes: Annotated[int, Field(gt=0)]
    used_bytes: Annotated[int, Field(ge=0)]


@dataclass(frozen=True)
class _Journal:
    job: str
    work: str


class _Eda(Protocol):
    """The retained native EdaWorker.program contract."""

    def program(
        self,
        session: object,
        journal: _Journal,
        argv: list[str],
        label: str,
        seconds: float,
        limit: int,
    ) -> None: ...


@dataclass(frozen=True)
class CopyJob:
    """Trusted operator projection. Hold the same worker session through both launches."""

    session: object
    eda: _Eda
    observe: Callable[[], CopyObservation]
    bindings: CopyBindings
    work_root: Path


Admit = Callable[[CopyIntent, float, int], AbstractContextManager[CopyJob]]


def _remaining(deadline: float) -> float:
    left = deadline - monotonic()
    if left <= 0:
        raise ValueError("repair_copy_deadline")
    return left


def _mounts(job: CopyJob, scope: CopyScope, target: OwnedTarget) -> bytes:
    # The admitted worker attests the library map under the resource lock.
    # Never mount other writable revision libraries in the current OCEAN session.
    owned = {t.library for t in scope.targets}
    libraries = job.bindings.libraries
    by_name = {lib.name: lib for lib in libraries}
    required = {*owned, target.schematic_library, target.technology_library}
    required.update(d.cdf.master.library for d in scope.catalog.devices if d.cdf)
    if (
        len(by_name) != len(libraries)
        or not required <= set(by_name)
        or by_name[target.technology_library].tree_sha256 != scope.technology_sha256
    ):
        raise ValueError("repair_library_map")
    roots: list[Path] = []
    lines: list[str] = []
    for lib in libraries:
        path = Path(lib.path)
        if (
            not re.fullmatch(r"/[a-zA-Z0-9_./-]{1,511}", lib.path)
            or any(part in ("", ".", "..") for part in lib.path[1:].split("/"))
            or path.resolve(strict=True) != path
            or not path.is_dir()
            or any(path.is_relative_to(p) or p.is_relative_to(path) for p in roots)
            or path.is_relative_to(job.work_root)
            or job.work_root.is_relative_to(path)
            or (lib.name in owned) != (lib.tree_sha256 is None)
            or lib.tree_sha256 == ZERO_DIGEST
        ):
            raise ValueError("repair_library_binding")
        roots.append(path)
        if lib.name == target.library or lib.name not in owned:
            lines.append(f"DEFINE {lib.name} {lib.path}\n")
    return "".join(lines).encode("ascii")


def _launch(
    job: CopyJob,
    scope: CopyScope,
    target: OwnedTarget,
    script: bytes,
    read_only: bool,
    deadline: float,
    limit: int,
) -> bytes:
    """Fixed argv under the retained native process, ledger and process-group guards."""
    ocean = Path(job.bindings.ocean)
    if (
        os.name != "posix"
        or not ocean.is_absolute()
        or not job.work_root.is_absolute()
        or job.work_root.resolve(strict=True) != job.work_root
        or hashlib.sha256(bounded_bytes(ocean, 64 << 20)).hexdigest() != scope.ocean_sha256
    ):
        raise ValueError("repair_worker_identity")
    cds = _mounts(job, scope, target)
    owned = next(lib for lib in job.bindings.libraries if lib.name == target.library)
    destination = Path(owned.path) / target.cell
    if read_only:
        view = destination / "layout"
        if not view.is_dir() or view.resolve(strict=True) != view:
            raise ValueError("repair_copy_missing")
    elif os.path.lexists(destination):
        raise ValueError("repair_copy_exists")
    if not script or len(script) > 1 << 20 or len(script) + len(cds) >= limit:
        raise ValueError("repair_program_bound")
    root = job.work_root / ("reopen" if read_only else "create")
    work = root / "work"
    root.mkdir(mode=0o700)
    work.mkdir(mode=0o700)
    for name, data in (("cds.lib", cds), ("layout.ocn", script)):
        with (work / name).open("xb") as stream:
            stream.write(data)
    argv = [
        str(ocean),
        "-nograph",
        "-nocdsinit",
        "-log",
        str(work / "cadence.log"),
        "-cdslib",
        str(work / "cds.lib"),
        "-restore",
        str(work / "layout.ocn"),
    ]
    job.eda.program(
        job.session, _Journal(str(root), str(work)), argv, "layout", _remaining(deadline), limit
    )
    if hashlib.sha256(bounded_bytes(ocean, 64 << 20)).hexdigest() != scope.ocean_sha256:
        raise ValueError("repair_worker_identity")
    _remaining(deadline)
    return bounded_bytes(work / "layout.stdout", 1 << 20)


@dataclass(frozen=True)
class NativeCopies:
    evidence = "ASSURA"
    scope: CopyScope
    rule_pack_path: Path
    admit: Admit

    def validate_scope(
        self,
        cell: str,
        catalog: Catalog,
        source_sha256: str,
        schematic_sha256: str,
        rule_pack_sha256: str,
    ) -> None:
        s = self.scope
        if (
            s.cell != cell
            or s.catalog != catalog
            or s.source_sha256 != source_sha256
            or s.schematic_sha256 != schematic_sha256
            or s.rule_pack_sha256 != rule_pack_sha256
        ):
            raise ValueError("repair_scope_mismatch")
        self._rules()

    def _rules(self) -> None:
        pack, _ = read_rule_pack(self.rule_pack_path, self.scope.rule_pack_sha256)
        if (
            pack.provenance != "operator_transcribed"
            or pack.pdk_id != self.scope.pdk_id
            or pack.technology_sha256 != self.scope.technology_sha256
        ):
            raise ValueError("repair_private_rules_required")
        self.scope.catalog.check_pack(pack)

    def _observe(
        self,
        job: CopyJob,
        intent: CopyIntent,
        deadline: float,
        disk_bytes: int,
    ) -> CopyObservation:
        self._rules()
        live = job.observe()
        if (
            canonical_digest(job.bindings) != self.scope.bindings_sha256
            or live.scope_sha256 != intent.scope_sha256
            or live.source_sha256 != self.scope.source_sha256
            or live.schematic_sha256 != self.scope.schematic_sha256
            or live.technology_sha256 != self.scope.technology_sha256
            or ZERO_DIGEST in (live.protected_sha256, live.layout_tree_sha256)
            or live.hard_quota_bytes > disk_bytes
            or live.used_bytes > live.hard_quota_bytes
        ):
            raise ValueError("repair_live_custody")
        _remaining(deadline)
        return live

    def _copy(
        self,
        revision_id: str,
        layout: Layout,
        create: bool,
        timeout_seconds: int,
        disk_bytes: int,
    ) -> Layout:
        if (
            not re.fullmatch(r"r[0-9]{4}", revision_id)
            or not 1 <= int(revision_id[1:]) <= len(self.scope.targets)
            or type(timeout_seconds) is not int
            or timeout_seconds <= 0
            or type(disk_bytes) is not int
            or disk_bytes <= 0
        ):
            raise ValueError("repair_target_or_budget")
        deadline = monotonic() + timeout_seconds
        target = self.scope.targets[int(revision_id[1:]) - 1]
        intent = CopyIntent(
            scope_sha256=canonical_digest(self.scope),
            revision_id=revision_id,
            expected_layout_sha256=canonical_digest(layout),
            create=create,
        )
        self._rules()
        with self.admit(intent, deadline, disk_bytes) as job:
            live = self._observe(job, intent, deadline, disk_bytes)
            if create != (live.layout_tree_sha256 is None):
                raise ValueError("repair_copy_existence")
            for read_only in (False, True) if create else (True,):
                program = render_owned(target, self.scope.catalog, layout, read_only=read_only)
                if live.used_bytes >= live.hard_quota_bytes:
                    raise ValueError("repair_program_bound")
                try:
                    output = _launch(
                        job,
                        self.scope,
                        target,
                        program,
                        read_only,
                        deadline,
                        live.hard_quota_bytes - live.used_bytes,
                    )
                finally:
                    after = self._observe(job, intent, deadline, disk_bytes)
                    if (
                        after.protected_sha256 != live.protected_sha256
                        or after.hard_quota_bytes != live.hard_quota_bytes
                        or (read_only and after.layout_tree_sha256 != live.layout_tree_sha256)
                    ):
                        raise ValueError("repair_copy_drift")
                if after.layout_tree_sha256 is None:
                    raise ValueError("repair_copy_missing")
                if read_only:
                    observed = validate_reopen(output, target, self.scope.catalog, layout)
                    if observed != layout:
                        raise ValueError("repair_reopen_mismatch")
                else:
                    validate_saved(output, target, self.scope.catalog, layout)
                live = after
        _remaining(deadline)
        return observed

    def save(
        self,
        revision_id: str,
        layout: Layout,
        *,
        timeout_seconds: int,
        disk_bytes: int,
    ) -> Layout:
        return self._copy(revision_id, layout, True, timeout_seconds, disk_bytes)

    def reopen(
        self,
        revision_id: str,
        expected: Layout,
        *,
        timeout_seconds: int,
        disk_bytes: int,
    ) -> Layout:
        return self._copy(revision_id, expected, False, timeout_seconds, disk_bytes)
