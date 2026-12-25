"""Local opt-in and an operator-installed, hash-bound site. No MCP configuration API."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import stat
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

type Data = dict[str, Any]
type Driver = Callable[[Data], Data]
type Pin = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Refused(ValueError):
    """Only fixed reason codes may leave the process."""


def require(value: object, code: str) -> None:
    if not value:
        raise Refused(code)


def encode(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    ).encode("ascii")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def sha(value: object) -> str:
    return digest(encode(value))


def read_local(path: Path, limit: int = 8388608) -> bytes:
    meta = path.lstat()
    require(
        path.is_absolute()
        and path.resolve(strict=True) == path
        and stat.S_ISREG(meta.st_mode)
        and meta.st_nlink == 1
        and 0 < meta.st_size <= limit,
        "private_file_invalid",
    )
    with path.open("rb") as stream:
        require(os.path.samestat(meta, os.fstat(stream.fileno())), "file_changed")
        raw = stream.read(limit + 1)
    require(len(raw) == meta.st_size, "file_changed")
    return raw


def reserve(path: Path, value: object) -> None:
    # Exclusive append-only journal. Partial writes are never retry permission.
    raw = encode(value)
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


class Grant(BaseModel):
    """Fixed before startup. No field is accepted over MCP."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    campaign: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")]
    adapter_sha256: Pin
    site_sha256: Pin
    max_revisions: int = Field(gt=0, le=128)
    max_checks: int = Field(gt=0, le=512)
    max_bytes: int = Field(gt=0, le=2**63 - 1)
    seconds: int = Field(gt=0, le=86400)
    check_seconds: int = Field(ge=120, le=300)
    max_edits: int = Field(gt=0, le=128)
    controls: Literal[
        "none",
        "blind_and_limit",
        "via_open",
        "metal_open",
        "short_bridge",
        "via_shift",
        "metal_gap",
    ]
    current_capacity: Literal["UNVERIFIED"]


def enable(settings: Path) -> None:
    doc = tomllib.loads(read_local(settings, 4096).decode("utf8"))
    require(
        set(doc) == {"experimental_personal_vm"} and doc["experimental_personal_vm"] is True,
        "experimental_mode_disabled",
    )


def load_site(settings: Path) -> tuple[Grant, Data, Driver]:
    enable(settings)
    path = settings.with_name("registration.json")
    grant = Grant.model_validate_json(read_local(path, 16384))
    require(
        sys.flags.isolated and sys.flags.no_user_site and not sys.flags.optimize,
        "isolated_interpreter_required",
    )
    # Resolve a single fixed, installed source module. Never load a file named
    # by settings, environment, an MCP request or the current working directory.
    spec = importlib.util.find_spec("cadence_personal_site")
    require(
        spec and spec.origin and spec.submodule_search_locations is None,
        "operator_adapter_required",
    )
    if spec is None or spec.origin is None:
        raise Refused("operator_adapter_required")
    origin = Path(spec.origin)
    require(
        origin.name == "cadence_personal_site.py"
        and origin.is_relative_to(Path(sys.prefix).resolve()),
        "adapter_not_installed",
    )

    def verify() -> None:
        enable(settings)
        require(Grant.model_validate_json(read_local(path, 16384)) == grant, "registration_changed")
        require(digest(read_local(origin)) == grant.adapter_sha256, "adapter_changed")

    verify()
    module = importlib.import_module("cadence_personal_site")
    require(module.__file__ == str(origin), "adapter_changed")

    def registered_site() -> Data:
        site = module.site()
        require(type(site) is dict, "site_changed")
        # The fixed sibling file is joined to the signed-off site before hashing.
        rules_path = settings.with_name("rule-bindings.json")
        if rules_path.exists():
            require("rule_bindings" not in site, "ambiguous_registration")
            site = dict(site, rule_bindings=json.loads(read_local(rules_path, 1 << 20)))
        require(sha(site) == grant.site_sha256, "site_changed")
        return dict(site)

    site = registered_site()

    def execute(request: Data) -> Data:
        verify()
        registered_site()
        response = module.execute(request)
        verify()
        registered_site()
        require(type(response) is dict, "adapter_failed")
        return dict(response)

    return grant, site, execute
