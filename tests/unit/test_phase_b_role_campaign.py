"""Checks for the bounded role discovery extension to AUTO-PHASE-01."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest
from phase_fixture import phase_parent
from reference_fixture import WORK, historical_digest, load_fixture, render

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
phase_b = importlib.import_module("phase_b_role_campaign")


def test_manifest_matches_reviewed_bytes_and_original_campaign() -> None:
    policy = json.loads(phase_b.POLICY.read_text(encoding="utf-8"))
    parent = json.loads(phase_b.parent.POLICY.read_bytes())
    public_digest = phase_b._sha(phase_b._canonical(parent))
    assert policy["parent_policy_sha256"] == phase_parent(phase_b.parent.POLICY, public_digest)
    for name, path in phase_b.LOCAL_FILES.items():
        assert historical_digest(path) == policy["files"][name]
    assert policy["operation_ids"] == list(phase_b.OPERATIONS.values())
    manifest = phase_b._manifest_bytes(policy)
    assert b"\r" not in manifest
    assert manifest.count(b"\n") == len(phase_b.LOCAL_FILES)


def _render_campaign(tmp_path: Path) -> ModuleType:
    policy = json.loads(phase_b.POLICY.read_bytes())
    parent = json.loads(phase_b.parent.POLICY.read_bytes())
    public_digest = phase_b._sha(phase_b._canonical(parent))
    assert policy["parent_policy_sha256"] == phase_parent(phase_b.parent.POLICY, public_digest)
    # Rebind only the isolated fixture to the parent mocked by the caller.
    policy["parent_policy_sha256"] = public_digest
    policy["remote_root"] = WORK + "/.cadence_mcp"
    replacements = {}
    for name, path in phase_b.LOCAL_FILES.items():
        target = tmp_path / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(render(path.read_bytes()))
        original = policy["files"][name]
        assert original == historical_digest(path)
        replacements[original] = policy["files"][name] = phase_b._sha(target.read_bytes())
    script = Path(phase_b.__file__)
    local = load_fixture(script, tmp_path / script.relative_to(ROOT), replacements)
    local.POLICY.parent.mkdir(parents=True)
    local.POLICY.write_text(json.dumps(policy), encoding="utf-8")
    return local


def test_expired_historical_clock_allows_new_delegated_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    phase_b = _render_campaign(tmp_path)
    parent_digest = phase_b._sha(
        phase_b._canonical(json.loads(phase_b.parent.POLICY.read_text(encoding="utf-8")))
    )
    (tmp_path / "started-at.json").write_text(
        json.dumps(
            {
                "at": (datetime.now(UTC) - timedelta(hours=12)).isoformat(),
                "policy_sha256": parent_digest,
            }
        ),
        encoding="utf-8",
    )
    policy = json.loads(phase_b.POLICY.read_text(encoding="utf-8"))
    digest = phase_b._sha(phase_b._canonical(policy))
    delegation = tmp_path / "phase-b-delegation.json"
    delegation.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "campaign_id": "AUTO-PHASE-01",
                "parent_policy_sha256": parent_digest,
                "policy_sha256": digest,
                "user_delegation": "explicit-in-current-task",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(phase_b.parent, "_load_authority", lambda: parent_digest)
    monkeypatch.setattr(phase_b.parent, "_state_root", lambda: tmp_path)
    monkeypatch.setattr(phase_b, "DELEGATION", delegation)
    calls = iter((b"same-head\n", b"same-head\n", b""))
    monkeypatch.setattr(
        phase_b,
        "_command",
        lambda _argv: subprocess.CompletedProcess(_argv, 0, next(calls), b""),
    )
    observed_policy, observed_digest, observed_root = phase_b._authority()
    assert observed_policy == policy
    assert observed_digest == digest
    assert observed_root == tmp_path


def test_recovery_rejects_unexpected_stage_file(monkeypatch: pytest.MonkeyPatch) -> None:
    policy = json.loads(phase_b.POLICY.read_text(encoding="utf-8"))

    def fake_ssh(command: str, *, timeout: int = 60) -> bytes:
        del command, timeout
        return b"run.sh\nwp14_role_discovery.py\nwp14-role-discovery.il\nmanifest.sha256\nextra\n"

    monkeypatch.setattr(phase_b, "_ssh", fake_ssh)
    with pytest.raises(phase_b.PhaseBError, match="staging file set changed"):
        phase_b._verify_version_files(phase_b.REMOTE_STAGE, policy)


def test_duplicate_operation_is_blocked_without_budget_reset(tmp_path: Path) -> None:
    record = phase_b._reserve(tmp_path, "read", "digest")
    assert record.exists()
    with pytest.raises(phase_b.PhaseBError, match="already reserved"):
        phase_b._reserve(tmp_path, "read", "digest")
    assert not (tmp_path / "started-at.json").exists()


def test_remote_preflight_enforces_source_lock_and_new_disk_floor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    phase_b = _render_campaign(tmp_path)
    policy = json.loads(phase_b.POLICY.read_text(encoding="utf-8"))
    lines = (
        "operator\ncadence\n/vm/work/.cadence_mcp\noperator:operator\n"
        "/dev/sda1 60920424 32597684 25233980 57% /\n"
        + policy["installed_preflight_helper_sha256"]
        + "  /vm/work/.cadence_mcp/py26/ade_profile_introspection.py\n"
    ).encode()
    snapshot = {
        "locks": {"source": 0, "state": 0},
        "source_tree": {"sha256": policy["source_fingerprint_sha256"]},
    }

    def fake_ssh(command: str, *, timeout: int = 60) -> bytes:
        del timeout
        return lines if command.startswith("set -e; id -un") else json.dumps(snapshot).encode()

    monkeypatch.setattr(phase_b, "_ssh", fake_ssh)
    phase_b._remote_preflight(policy)
    snapshot["locks"]["source"] = 1
    with pytest.raises(phase_b.PhaseBError, match="source or ADE state lock"):
        phase_b._remote_preflight(policy)
    snapshot["locks"]["source"] = 0
    lines = lines.replace(b"25233980", b"1000000")
    with pytest.raises(phase_b.PhaseBError, match="free-space floor"):
        phase_b._remote_preflight(policy)
