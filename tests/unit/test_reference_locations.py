"""Offline migration tests use a private temporary projection and no live identity."""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from reference_fixture import ROOT, SYNTHETIC, inventory, profile
from test_operator_setup import invoke, snapshot
from test_runtime_context import make_settings

from cadence_mcp_bridge.onboarding import OnboardingRejected
from cadence_mcp_bridge.reference_locations import (
    _GUARDS,
    _SLOT,
    reference_inventory,
    render_reference,
)


def test_unbound_helpers_stop_before_importing_adapters_or_opening_files():
    message = "Use operator-setup render-reference"
    guarded = set()
    for name in inventory():
        path = ROOT / name
        if path.suffix == ".json":
            continue
        source = path.read_text(encoding="utf-8")
        assert message in source, name
        if not name.startswith("remote/"):
            continue
        if path.suffix == ".py":
            # Inspect just the portable prefix. Legacy helper bodies can require Python 2.
            prefix, separator, _ = source.partition('if "@VM_WORK_ROOT@".startswith("@"):')
            assert separator and all(
                (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
                or (isinstance(node, ast.ImportFrom) and node.module == "__future__")
                for node in ast.parse(prefix).body
            ), name
            assert source[len(prefix) :].splitlines()[1].strip().startswith("raise RuntimeError(")
        elif path.suffix in {".ocn", ".il"}:
            assert source.startswith('error("Operator locations missing.'), name
        else:
            assert "exit 78" in source.splitlines()[1], name
        guarded.add(path.suffix)
    assert guarded == {"", ".sh", ".py", ".il", ".ocn"}


def test_operator_setup_local_projection(tmp_path, capsys, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("local export cannot dispatch a process"))
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    runtime = make_settings(tmp_path)
    locations = tmp_path / "reference.json"
    locations.write_bytes(SYNTHETIC.model_dump_json().replace("/vm/work", "/srv/project").encode())
    destination = tmp_path / "projection"
    original = snapshot(tmp_path)
    args = [
        "operator-setup",
        "render-reference",
        "--settings",
        str(runtime),
        "--context",
        "context-1",
        "--source-root",
        str(ROOT),
        "--locations",
        str(locations),
        "--output",
        str(destination),
    ]
    result = invoke(args, capsys)
    assert result["status"] == "LOCAL_REFERENCE_RENDERED"
    assert not result["deployment_authorized"] and not result["journal_created"]
    assert result["files"] == len(inventory())
    assert 0 <= result["unchanged_historical_bytes"] < result["files"]
    new = snapshot(destination)
    assert {Path(name).as_posix() for name in new} == set(inventory())
    for payload in new.values():
        assert not _SLOT.search(payload)
        assert not any(guard in payload for guard in _GUARDS)
        assert b"Use operator-setup render-reference" not in payload
    runner = (destination / "remote/bin/cadence-runner").read_bytes()
    assert b"/srv/project/.cadence_mcp/lib/runner-common.sh" in runner
    assert profile().tools.spectre.path.encode() in runner
    assert b"/vm/work/" not in runner
    assert b"operator:operator" in (destination / "scripts/phase_b_role_campaign.py").read_bytes()
    assert b"/vm/models/fixture.scs" in b"".join(new.values())
    assert not (destination / "docs").exists()
    assert invoke(args, capsys, expected=1)["reason"] == "setup_output_exists"
    assert snapshot(destination) == new
    assert {p: (tmp_path / p).read_bytes() for p in original} == original
    assert len(snapshot(tmp_path)) == len(new) + len(original)
    forbidden.assert_not_called()


@pytest.mark.parametrize(
    "key,value",
    [
        ("extra", "unsupported"),
        ("source_view", "/vm/work/Source/Example/layout"),
        ("source_view", "/vm/elsewhere/Source/Example/schematic"),
        ("phase_view", "/vm/work/Source/Other/schematic"),
        ("copy_prefix", "/vm/work/Wrong/Copy"),
        ("model_file", "/vm/input/$model"),
        ("other_library", "/vm/work/Work"),
        ("source_state", "/vm/input/../unbound"),
    ],
)
def test_bad_reference_bindings_fail_before_output(tmp_path, key, value):
    config = tmp_path / "inputs.json"
    config.write_text(json.dumps({**SYNTHETIC.model_dump(), key: value}), encoding="utf-8")
    destination = tmp_path / "projection"
    with pytest.raises(ValueError):
        render_reference(profile(), ROOT, config, destination)
    assert not destination.exists()


def test_require_exact_installation_inventory_and_all_source_hashes(tmp_path):
    root = tmp_path / "source"
    manifest = root / "scripts/reference-templates.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_bytes(b"{}")
    with pytest.raises(OnboardingRejected, match="reference_template_changed"):
        reference_inventory(root)
    manifest.write_bytes((ROOT / manifest.relative_to(root)).read_bytes())
    for name in inventory():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((ROOT / name).read_bytes())
    # The last reviewed input fails after every preceding file validated.
    path.write_bytes(path.read_bytes() + b" ")
    config = tmp_path / "locations.json"
    config.write_bytes(SYNTHETIC.model_dump_json().encode())
    with pytest.raises(OnboardingRejected, match="reference_template_changed"):
        render_reference(profile(), root, config, tmp_path / "private")
    assert not (tmp_path / "private").exists()


def test_private_projection_rejects_git_and_even_unversioned_source_tree(tmp_path):
    config = tmp_path / "locations.json"
    config.write_bytes(SYNTHETIC.model_dump_json().encode())
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    for root in [checkout, ROOT]:
        if root == ROOT:
            (checkout / ".git").write_bytes(b"gitdir: linked")
        with pytest.raises(OnboardingRejected, match="reference_private_output_required"):
            render_reference(profile(), root, config, checkout / "private")
        assert not (checkout / "private").exists()
