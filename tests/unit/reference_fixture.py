"""Local-only fixture locations. No access to the paths represented by strings."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import runpy
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

from cadence_mcp_bridge.environments import EnvironmentProfile
from cadence_mcp_bridge.reference_locations import ReferenceLocations, _expand, reference_inventory

ROOT = Path(__file__).resolve().parents[2]
WORK = "/vm/work"
SYNTHETIC = ReferenceLocations(
    schema_version=1,
    model_file="/vm/models/fixture.scs",
    technology_library="/vm/tech/Fixture",
    source_netlist="/vm/input/sample",
    source_state="/vm/input/state",
    simulation_directory="/vm/run/fixture",
    source_view=WORK + "/Source/Example/schematic",
    phase_view=WORK + "/Work/Phase/schematic",
    copy_prefix=WORK + "/Work/Copy",
    other_library=WORK + "/Other",
)


@cache
def profile() -> EnvironmentProfile:
    raw = (ROOT / "docs/examples/onboarding/environment.json").read_text(encoding="utf-8")
    return EnvironmentProfile.model_validate_json(raw.replace("/srv/project", WORK))


@cache
def inventory() -> dict[str, dict[str, str]]:
    return reference_inventory(ROOT)


def render(raw: bytes) -> bytes:
    return _expand(raw.replace(b"\r\n", b"\n"), SYNTHETIC.substitutions(profile()))


def historical_digest(path: Path) -> str:
    """Require the exact template *and* its archived pre-conversion identity."""
    digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    entry = inventory().get(path.relative_to(ROOT).as_posix())
    if entry is None:
        return digest
    assert digest == entry["template"]
    return entry["previous"]


def wp14_digest(path: Path) -> str:
    """Verify reviewed public bytes before comparing an archived WP14 identity."""
    name = path.relative_to(ROOT).as_posix()
    if name.startswith("docs/") and path.name.startswith("WP14_"):
        checker = runpy.run_path(str(ROOT / "scripts/check-operator-locations.py"))
        policy = checker["POLICY"].read_bytes()
        public, _ = checker["public_policy"](policy, checker["REDACTIONS"].read_bytes())
        if name in public:
            assert historical_digest(path) == public[name]
            return json.loads(policy)["records"][name]
    return historical_digest(path)


def assert_historical_policy(
    policy: dict[str, Any],
    current: dict[str, Any],
    root: Path,
) -> None:
    assert current["files"] == {
        name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in policy["files"]
    }
    original = {name: historical_digest(root / name) for name in policy["files"]}
    assert policy == {**current, "files": original}


def fixture_bytes(script: Path) -> bytes:
    """Only use synthetic locations, including when helpers are loaded by a test directly."""
    raw = script.read_bytes().replace(b"\r\n", b"\n")
    relative = script.relative_to(ROOT)
    entry = inventory().get(relative.as_posix())
    if entry is None:
        # Pinned helpers may also import pure calculation modules without any locations.
        assert relative.parts[:2] == ("remote", "phase-campaign")
        assert script.suffix == ".py" and render(raw) == raw
        return raw
    assert hashlib.sha256(raw).hexdigest() == entry["template"]
    return render(raw)


def exec_synthetic_helper(module: ModuleType) -> None:
    assert module.__file__
    source = Path(module.__file__)
    exec(compile(fixture_bytes(source), str(source), "exec", dont_inherit=True), module.__dict__)


def helper_copy(script: Path, directory: Path) -> Path:
    target = directory / script.name
    with target.open("xb") as stream:
        stream.write(fixture_bytes(script))
    return target


def load_fixture(
    script: Path, path: Path, replacements: dict[str, str] | None = None
) -> ModuleType:
    """Import an isolated, locally rendered copy using only synthetic pins."""
    data = render(script.read_bytes())
    for old, new in (replacements or {}).items():
        assert old.encode() in data
        data = data.replace(old.encode(), new.encode())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    spec = importlib.util.spec_from_file_location("test_" + path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
