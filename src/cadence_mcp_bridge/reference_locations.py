"""Offline expansion of the original reference scripts, in a new private directory only.

The exported fragments never confer authority. Historical approval digests must
still match the bytes after expansion. No remote paths are opened or probed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path, PurePosixPath
from typing import Literal

from cadence_mcp_bridge.environments import EnvironmentModel, EnvironmentProfile, _closed_json
from cadence_mcp_bridge.onboarding import OnboardingRejected, _local_path
from cadence_mcp_bridge.operator_locations import vm_directory, vm_user

_INVENTORY = "8e550ab3aaa506b670ab9d3811ebcd7a9dfcf205c5b52dfb88f88ad4ea0c7a51"
_SLOT = re.compile(rb"@(?:VM|REF)_[A-Z_]+@")
# The unexpanded command entry points are deliberately inert. Drop these
# precise guards only on reviewed templates inside the private projection.
_GUARDS = (
    b'if "@VM_WORK_ROOT@".startswith("@"):\n'
    b'    raise RuntimeError("Operator locations missing. '
    b'Use operator-setup render-reference.")\n',
    b'error("Operator locations missing. Use operator-setup render-reference.\\n")\n',
    b'    if "@VM_WORK_ROOT@".startswith("@"):\n'
    b'        raise SystemExit("Operator locations missing. '
    b'Use operator-setup render-reference.")\n',
    b'if ("@VM_WORK_ROOT@".StartsWith("@")) '
    b'{ throw "Use operator-setup render-reference first." }\n',
    b"case '@VM_WORK_ROOT@' in @*) echo "
    b"'Use operator-setup render-reference first.' >&2; exit 78 ;; esac\n",
)


class ReferenceLocations(EnvironmentModel):
    """Extra private, pre-context assets for the historical fixed reference family."""

    schema_version: Literal[1]
    model_file: str
    technology_library: str
    source_netlist: str
    source_state: str
    simulation_directory: str
    source_view: str
    phase_view: str
    copy_prefix: str
    other_library: str

    def substitutions(self, profile: EnvironmentProfile) -> dict[bytes, bytes]:
        work = PurePosixPath(vm_directory(profile.paths.workspace_root))
        source = PurePosixPath(vm_directory(self.source_view))
        phase = PurePosixPath(vm_directory(self.phase_view))
        prefix = PurePosixPath(vm_directory(self.copy_prefix))
        other = PurePosixPath(vm_directory(self.other_library))
        if (
            len(source.parts) < 4
            or len(phase.parts) < 4
            or source.name != "schematic"
            or phase.name != "schematic"
            or source.parents[1].parent != work
            or phase.parents[1].parent != work
            or prefix.parent != phase.parents[1]
            or other.parent != work
            or len({source.parents[1], phase.parents[1], other}) != 3
            or any(
                library.name.startswith(".")
                for library in (source.parents[1], phase.parents[1], other)
            )
        ):
            raise ValueError("reference library scope differs from workspace")
        values = {
            "VM_WORK_ROOT": str(work),
            "REF_VIRTUOSO": profile.tools.virtuoso.path,
            "REF_SPECTRE": profile.tools.spectre.path,
            "REF_OCEAN": profile.tools.ocean.path,
            "REF_TECH_LIBRARY": self.technology_library,
            "REF_MODEL_FILE": self.model_file,
            "REF_MODELS": str(PurePosixPath(self.model_file).parent),
            "REF_INPUT": self.source_netlist,
            "REF_STATE": self.source_state,
            "REF_SIMULATION": self.simulation_directory,
            "REF_SOURCE_VIEW": self.source_view,
            "REF_COPY_PREFIX": self.copy_prefix,
            "REF_PHASE_VIEW": self.phase_view,
            "REF_WORK_LIBRARY": str(phase.parents[1]),
            "REF_SOURCE_ROOT": str(source.parents[1]),
            "REF_OTHER_ROOT": self.other_library,
        }
        user = vm_user(profile.host.user).encode("ascii")
        return {
            b"@VM_USER@": user,
            b"@VM_OWNER@": user + b":" + user,
            **{
                f"@{k}@".encode("ascii"): vm_directory(v).encode("ascii") for k, v in values.items()
            },
        }


def _read(path: Path) -> bytes:
    local = _local_path(path)
    if not local.is_file() or local.stat().st_nlink != 1:
        raise ValueError("regular operator input required")
    with local.open("rb") as stream:
        raw = stream.read(131073)
    if len(raw) > 131072:
        raise ValueError("reference input too large")
    return raw.replace(b"\r\n", b"\n")


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def reference_inventory(root: Path) -> dict[str, dict[str, str]]:
    """Read only the package-pinned template list, never glob for assets or follow links."""
    raw = _read(root / "scripts" / "reference-templates.json")
    if _digest(raw) != _INVENTORY:
        raise OnboardingRejected("reference_template_changed")
    inventory: dict[str, dict[str, str]] = json.loads(raw)
    entry = "remote/profiles/{profile}/profile.json"
    spec = inventory.pop(entry)
    # Even the original demo profile ID need not appear in new files.
    parent = _local_path(root / "remote" / "profiles")
    for directory in parent.iterdir():
        name = entry.format(profile=directory.name)
        if _digest(name.encode()) == spec["path"]:
            inventory[name] = spec
            return inventory
    raise OnboardingRejected("reference_template_changed")


def _expand(raw: bytes, substitutions: dict[bytes, bytes]) -> bytes:
    for guard in _GUARDS:
        raw = raw.replace(guard, b"")
    return _SLOT.sub(lambda match: substitutions[match[0]], raw)


def render_reference(
    profile: EnvironmentProfile,
    root: Path,
    locations: Path,
    output: Path,
) -> dict[str, object]:
    """Validate every template before writing any file. Never touch a checkout in place."""
    root = _local_path(root)
    destination = _local_path(output)
    if destination.exists():
        raise FileExistsError
    if not destination.parent.is_dir():
        raise OnboardingRejected("setup_output_parent_required")
    if destination.is_relative_to(root) or any(
        (parent / ".git").exists() for parent in destination.parents
    ):
        raise OnboardingRejected("reference_private_output_required")
    data = _read(locations)
    _closed_json(data)
    inputs = ReferenceLocations.model_validate_json(data)
    values = inputs.substitutions(profile)
    inventory = reference_inventory(root)
    outputs = {}
    matches = 0
    for name, pins in inventory.items():
        raw = _read(root / name)
        if _digest(raw) != pins["template"]:
            raise OnboardingRejected("reference_template_changed")
        payload = _expand(raw, values)
        matches += _digest(payload) == pins["previous"]
        outputs[name] = payload

    destination.mkdir(mode=0o700)
    for name, payload in outputs.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not _local_path(path).is_relative_to(destination):
            raise OnboardingRejected("reference_private_output_required")
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(payload)
    return {
        "status": "LOCAL_REFERENCE_RENDERED",
        "files": len(outputs),
        "unchanged_historical_bytes": matches,
        "deployment_authorized": False,
    }
