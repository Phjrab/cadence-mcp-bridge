"""Typed host for the isolated legacy copy service. No upload or installation."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shlex
import time
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_documents import strict_document
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_owned import Catalog, Layout
from cadence_mcp_bridge.layout_owned_native import (
    OwnedTarget,
    owned_digest,
    render_owned,
    validate_reopen,
    validate_saved,
)
from cadence_mcp_bridge.layout_rules import read_rule_pack
from cadence_mcp_bridge.operator_confirmation import _ssh
from cadence_mcp_bridge.operator_transport import run_fixed
from cadence_mcp_bridge.runtime_context import ExecutionContext
from cadence_mcp_bridge.ssh_backend import OpenSshBackend
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    LogicalId,
    VariableModel,
    canonical_digest,
)


def guest_asset() -> bytes:
    return (
        files("cadence_mcp_bridge")
        .joinpath("_owned_worker.py")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class GuestDestination(VariableModel):
    target: OwnedTarget
    paths_sha256: Digest
    cds_sha256: Digest


class GuestCopyScope(VariableModel):
    """Private registration bound to one authority and one worker configuration."""

    design_id: LogicalId
    context_sha256: Digest
    authority_sha256: Digest
    site_sha256: Digest
    worker_sha256: Digest
    ocean_sha256: Digest
    source_sha256: Digest
    schematic_sha256: Digest
    rule_pack_sha256: Digest
    technology_sha256: Digest
    pdk_id: LogicalId
    cell: BindingName
    catalog: Catalog
    destinations: Annotated[tuple[GuestDestination, ...], Field(min_length=1, max_length=101)]

    @model_validator(mode="after")
    def coherent(self) -> Self:
        first = self.destinations[0].target
        libraries = {d.target.library for d in self.destinations}
        if (
            ZERO_DIGEST in self.model_dump().values()
            or self.worker_sha256 != _hash(guest_asset())
            or len(libraries) != len(self.destinations)
            or any(d.cdf is None or d.cdf.master.library in libraries for d in self.catalog.devices)
            or any(
                ZERO_DIGEST in (d.paths_sha256, d.cds_sha256)
                or d.target.cell != self.cell
                or d.target.schematic_cell != self.cell
                or d.target.schematic_library != first.schematic_library
                or d.target.technology_library != first.technology_library
                for d in self.destinations
            )
        ):
            raise ValueError("owned_guest_registration")
        return self


class _Receipt(VariableModel):
    request_sha256: Digest
    layout_tree_sha256: Digest
    used_bytes: Annotated[int, Field(gt=0)]
    hard_quota_bytes: Annotated[int, Field(gt=0)]
    saved: str | None
    frame: Annotated[str, Field(min_length=4, max_length=960000)]


def _invoke(context: ExecutionContext, scope: GuestCopyScope, raw: bytes, timeout: float) -> bytes:
    root = context.transport.remote_root
    if not re.fullmatch(r"/[A-Za-z0-9_./-]{1,511}", root) or any(
        part in ("", ".", "..") for part in root[1:].split("/")
    ):
        raise ValueError("owned_guest_root")
    folder = root + "/owned-runtime/" + canonical_digest(scope)
    # Neither module is loaded until both pinned files are authenticated.
    program = (
        "import sys\nsys.path[:]=[p for p in sys.path if p]\nimport hashlib\n"
        f"root={folder!r}\n"
        "def checked(name,pin):\n"
        "    p=root+'/'+name\n"
        "    b=open(p,'rb').read(262145)\n"
        "    if len(b)>262144 or hashlib.sha256(b).hexdigest()!=pin: sys.exit(1)\n"
        "    return compile(b,p,'exec')\n"
        f"a=checked('worker.py',{scope.worker_sha256!r})\n"
        f"b=checked('site.py',{scope.site_sha256!r})\n"
        "w={'__name__':'fixed_worker','__file__':root+'/worker.py'}\n"
        "s={'__name__':'fixed_site','__file__':root+'/site.py'}\n"
        "try:\n"
        "    eval(a,w)\n"
        "    eval(b,s)\n"
        "    r=getattr(sys.stdin,'buffer',sys.stdin).read(1048577)\n"
        "    getattr(sys.stdout,'buffer',sys.stdout).write(w['entry'](r,s['admit']))\n"
        "except BaseException:\n"
        "    sys.exit(1)\n"
    )
    code, out, err = run_fixed(
        [*_ssh(context.contracts.environment), "-c", shlex.quote(program)],
        raw,
        OpenSshBackend._ssh_environment(),
        timeout=timeout,
        limit=1 << 20,
    )
    if code or err or len(out) > 1 << 20:
        raise ValueError("owned_guest_transport")
    return out


@dataclass(frozen=True)
class GuestCopies:
    evidence = "ASSURA"
    context: ExecutionContext
    scope: GuestCopyScope
    rule_pack_path: Path

    def _check(self) -> None:
        s = GuestCopyScope.model_validate(self.scope.model_dump())
        if self.context.context_sha256 != s.context_sha256:
            raise ValueError("owned_guest_context")
        self.context.resolve(s.design_id)
        pack, _ = read_rule_pack(self.rule_pack_path, s.rule_pack_sha256)
        if (
            pack.provenance != "operator_transcribed"
            or pack.pdk_id != s.pdk_id
            or pack.technology_sha256 != s.technology_sha256
        ):
            raise ValueError("owned_guest_pack")
        s.catalog.check_pack(pack)

    def validate_scope(
        self,
        cell: str,
        catalog: Catalog,
        source_sha256: str,
        schematic_sha256: str,
        rule_pack_sha256: str,
    ) -> None:
        s = self.scope
        if (cell, catalog, source_sha256, schematic_sha256, rule_pack_sha256) != (
            s.cell,
            s.catalog,
            s.source_sha256,
            s.schematic_sha256,
            s.rule_pack_sha256,
        ):
            raise ValueError("owned_guest_scope")
        self._check()

    def _exchange(
        self, revision_id: str, layout: Layout, create: bool, seconds: int, budget: int
    ) -> Layout:
        try:
            scope = self.scope
            if (
                type(seconds) is not int
                or seconds <= 0
                or type(budget) is not int
                or not 0 < budget < 1 << 63
                or not re.fullmatch("r[0-9]{4}", revision_id)
                or not 1 <= int(revision_id[1:]) <= len(scope.destinations)
            ):
                raise ValueError
            ceiling = min(60, seconds)
            until = time.monotonic() + ceiling
            self._check()
            layout = Layout.model_validate(layout.model_dump())
            target = scope.destinations[int(revision_id[1:]) - 1].target
            cat = scope.catalog
            read = _hash(render_owned(target, cat, layout, read_only=True))
            write = _hash(render_owned(target, cat, layout)) if create else None
            ms = int((until - time.monotonic()) * 1000) - 1000
            if ms <= 0:
                raise ValueError
            raw = json.dumps(
                {
                    "scope_sha256": canonical_digest(scope),
                    "revision_id": revision_id,
                    "layout": layout.model_dump(mode="json"),
                    "materialization": owned_digest(target, cat, layout),
                    "write_sha256": write,
                    "read_sha256": read,
                    "timeout_ms": ms,
                    "disk_bytes": budget,
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
            # Rounding must not extend the caller's limit or the fixed transport cap.
            remaining = min(ceiling, until - time.monotonic())
            if remaining <= 0:
                raise ValueError
            wire = _invoke(self.context, scope, raw, remaining)
            receipt = strict_document(_Receipt, wire)
            if (
                receipt.request_sha256 != _hash(raw)
                or receipt.layout_tree_sha256 == ZERO_DIGEST
                or not receipt.used_bytes <= receipt.hard_quota_bytes <= budget
                or create != (receipt.saved is not None)
            ):
                raise ValueError
            if receipt.saved is not None:
                validate_saved(receipt.saved.encode("ascii"), target, cat, layout)
            observed = validate_reopen(
                base64.b64decode(receipt.frame, validate=True), target, cat, layout
            )
            self._check()
            if time.monotonic() >= until:
                raise ValueError
            return observed
        except Exception:
            raise ValueError("owned_guest_unverified") from None

    def save(
        self, revision_id: str, layout: Layout, *, timeout_seconds: int, disk_bytes: int
    ) -> Layout:
        return self._exchange(revision_id, layout, True, timeout_seconds, disk_bytes)

    def reopen(
        self, revision_id: str, expected: Layout, *, timeout_seconds: int, disk_bytes: int
    ) -> Layout:
        return self._exchange(revision_id, expected, False, timeout_seconds, disk_bytes)
