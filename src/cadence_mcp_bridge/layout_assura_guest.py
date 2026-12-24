"""Python 3 host for the closed Python 2.6 Assura service entry."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shlex
import time
from collections.abc import Callable
from importlib.resources import files
from typing import Annotated, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.layout_assura import CheckResult, Custody, Extent, _remaining, _result
from cadence_mcp_bridge.layout_documents import strict_document
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import ZERO_DIGEST
from cadence_mcp_bridge.layout_verification import FixedCheckProfile, LayoutCheckRequest
from cadence_mcp_bridge.operator_confirmation import _ssh
from cadence_mcp_bridge.operator_transport import run_fixed
from cadence_mcp_bridge.runtime_context import ExecutionContext
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.ssh_backend import OpenSshBackend
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


def guest_asset() -> bytes:
    """Operator packaging only. This function does not install or activate anything."""
    return (
        files("cadence_mcp_bridge")
        .joinpath("_assura_worker.py")
        .read_bytes()
        .replace(b"\r\n", b"\n")
    )


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


class GuestRoute(VariableModel):
    """Operator resolution for one sealed revision under the existing approval."""

    context_sha256: Digest
    authority_sha256: Digest
    site_sha256: Digest
    worker_sha256: Digest
    protected_sha256: Digest
    paths_sha256: Digest
    engine_sha256: Digest
    rsf_sha256: Digest
    exporter_sha256: Digest
    profile: FixedCheckProfile
    binding: RevisionBinding
    layout_sha256: Digest
    extents: Annotated[tuple[Extent, ...], Field(max_length=16384)]

    @model_validator(mode="after")
    def pinned(self) -> Self:
        if (
            self.profile.engine != "assura"
            or self.worker_sha256 != hashlib.sha256(guest_asset()).hexdigest()
            or ZERO_DIGEST in self.model_dump().values()
        ):
            raise ValueError("assura_guest_binding")
        return self

    def scope(self) -> dict[str, object]:
        values = self.model_dump(mode="json")
        values["extents_sha256"] = hashlib.sha256(_canonical(values.pop("extents"))).hexdigest()
        return values

    @property
    def sha256(self) -> str:
        return hashlib.sha256(_canonical(self.scope())).hexdigest()


class _Envelope(VariableModel):
    packet_sha256: Digest
    report_sha256: Digest
    report: Annotated[str, Field(min_length=4, max_length=960000)]
    used_bytes: Annotated[int, Field(gt=0)]
    hard_quota_bytes: Annotated[int, Field(gt=0)]


def _invoke(context: ExecutionContext, route: GuestRoute, raw: bytes, timeout: float) -> bytes:
    root = context.transport.remote_root
    if not re.fullmatch(r"/[A-Za-z0-9_./-]{1,511}", root) or any(
        part in ("", ".", "..") for part in root[1:].split("/")
    ):
        raise ValueError("assura_guest_root")
    # Both assets are authenticated before loading either. The site has no wire controls.
    folder = root + "/assura-runtime/" + route.sha256
    bootstrap = (
        "import sys\n"
        "sys.path[:]=[p for p in sys.path if p]\n"
        "import hashlib\n"
        f"root={folder!r}\n"
        "def checked(name,pin):\n"
        "    p=root+'/'+name\n"
        "    b=open(p,'rb').read(262145)\n"
        "    if len(b)>262144 or hashlib.sha256(b).hexdigest()!=pin: sys.exit(1)\n"
        "    return compile(b,p,'exec')\n"
        f"a=checked('worker.py',{route.worker_sha256!r})\n"
        f"b=checked('site.py',{route.site_sha256!r})\n"
        "w={'__name__':'fixed_worker','__file__':root+'/worker.py'}\n"
        "s={'__name__':'fixed_site','__file__':root+'/site.py'}\n"
        "try:\n"
        "    eval(a,w)\n"
        "    eval(b,s)\n"
        "    r=getattr(sys.stdin,'buffer',sys.stdin).read(4097)\n"
        "    getattr(sys.stdout,'buffer',sys.stdout).write(w['entry'](r,s['admit']))\n"
        "except BaseException:\n"
        "    sys.exit(1)\n"
    )
    code, stdout, stderr = run_fixed(
        [*_ssh(context.contracts.environment), "-c", shlex.quote(bootstrap)],
        raw,
        OpenSshBackend._ssh_environment(),
        timeout=timeout,
        limit=1 << 20,
    )
    if code or stderr or len(stdout) > 1 << 20:
        raise ValueError("assura_guest_transport")
    return stdout


class GuestAssuraRunner:
    evidence = "ASSURA"

    def __init__(
        self, context: ExecutionContext, resolve: Callable[[LayoutCheckRequest], GuestRoute]
    ) -> None:
        self._context = context
        self._resolve = resolve

    def run(
        self, request: LayoutCheckRequest, *, timeout_seconds: int, disk_bytes: int
    ) -> CheckResult:
        try:
            if (
                type(timeout_seconds) is not int
                or type(disk_bytes) is not int
                or timeout_seconds <= 0
                or not 0 < disk_bytes < 1 << 63
            ):
                raise ValueError("assura_guest_budget")
            ceiling = min(60, timeout_seconds)
            deadline = time.monotonic() + ceiling
            request = LayoutCheckRequest.model_validate(request.model_dump())
            route = GuestRoute.model_validate(self._resolve(request).model_dump())
            if (
                route.context_sha256 != self._context.context_sha256
                or request.binding != route.binding
                or request.expected_layout_sha256 != route.layout_sha256
                or request.expected_profile_sha256 != route.profile.sha256
                or request.kind != route.profile.kind
            ):
                raise ValueError("assura_guest_scope")
            self._context.resolve(request.binding.design_id)
            timeout_ms = int(_remaining(deadline) * 1000) - 1000
            if timeout_ms <= 0:
                raise TimeoutError
            raw = _canonical(
                {
                    "request": request.model_dump(mode="json"),
                    "scope_sha256": route.sha256,
                    "timeout_ms": timeout_ms,
                    "disk_bytes": disk_bytes,
                }
            )
            if len(raw) > 4096:
                raise ValueError("assura_guest_request")
            # Two reads in one clock tick can round deadline - now above the transport cap.
            remaining = min(ceiling, _remaining(deadline))
            wire = _invoke(self._context, route, raw, remaining)
            packet = strict_document(_Envelope, wire)
            summary = base64.b64decode(packet.report, validate=True)
            if (
                packet.packet_sha256 != hashlib.sha256(raw).hexdigest()
                or packet.report_sha256 != hashlib.sha256(summary).hexdigest()
                or not len(summary) <= min(700 * 1024, packet.used_bytes)
                or not packet.used_bytes <= packet.hard_quota_bytes <= disk_bytes
            ):
                raise ValueError("assura_guest_receipt")
            custody = Custody(
                binding=route.binding,
                layout_sha256=route.layout_sha256,
                profile=route.profile,
                extents=route.extents,
                hard_quota_bytes=packet.hard_quota_bytes,
                used_bytes=packet.used_bytes,
            )
            result = _result(request, custody, summary, deadline)
            _remaining(deadline)
            return result
        except TimeoutError:
            raise LayoutRejected("assura_timeout") from None
        except Exception:
            raise LayoutRejected("assura_unverified") from None
