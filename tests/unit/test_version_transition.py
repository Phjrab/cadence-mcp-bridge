"""Offline release-harness failures preserve their captured diagnostic evidence."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import zipfile
from copy import deepcopy
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/verify-version-transition.py"
SPEC = importlib.util.spec_from_file_location("verify_version_transition", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
TRANSITION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(TRANSITION)


@pytest.mark.parametrize(
    "stdout,stderr",
    [
        (b"partial stdout\n", b"partial stderr\n"),
        (None, None),
    ],
)
def test_timeout_preserves_partial_output_and_explicit_outcome(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stdout: bytes | None,
    stderr: bytes | None,
) -> None:
    def timeout(command: list[str], **kwargs: object) -> None:
        assert kwargs["timeout"] == 0.5
        raise subprocess.TimeoutExpired(command, 0.5, output=stdout, stderr=stderr)

    monkeypatch.setattr(TRANSITION.subprocess, "run", timeout)
    with pytest.raises(ValueError, match="timed out; retained logs: upgrade-probe"):
        TRANSITION.run(["synthetic-child"], tmp_path, "upgrade-probe", timeout=0.5)
    assert (tmp_path / "upgrade-probe.stdout.log").read_bytes() == (stdout or b"")
    assert (tmp_path / "upgrade-probe.stderr.log").read_bytes() == (stderr or b"")
    assert json.loads((tmp_path / "upgrade-probe.timeout.json").read_bytes()) == {
        "status": "TIMEOUT",
        "timeout_seconds": 0.5,
        "partial_output_preserved": True,
    }


def test_failed_cli_step_keeps_both_streams_without_success_receipt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failed(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert kwargs["env"] == {"SYNTHETIC_ONLY": "1"}
        assert kwargs["timeout"] == 30
        return subprocess.CompletedProcess(command, 7, b"version output", b"version failure")

    monkeypatch.setattr(TRANSITION.subprocess, "run", failed)
    with pytest.raises(ValueError, match="step failed; retained logs: restored-cli-version"):
        TRANSITION.run(
            ["synthetic-child", "--version"],
            tmp_path,
            "restored-cli-version",
            environment={"SYNTHETIC_ONLY": "1"},
            timeout=30,
        )
    assert (tmp_path / "restored-cli-version.stdout.log").read_bytes() == b"version output"
    assert (tmp_path / "restored-cli-version.stderr.log").read_bytes() == b"version failure"
    assert not (tmp_path / "restored-cli-version-receipt.json").exists()


def test_successful_step_returns_captured_result_and_keeps_diagnostics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = subprocess.CompletedProcess(["synthetic-child"], 0, b"2.1.0\n", b"")
    monkeypatch.setattr(TRANSITION.subprocess, "run", lambda *args, **kwargs: result)
    assert TRANSITION.run(["synthetic-child"], tmp_path, "ok") is result
    assert (tmp_path / "ok.stdout.log").read_bytes() == b"2.1.0\n"
    assert (tmp_path / "ok.stderr.log").read_bytes() == b""
    assert not (tmp_path / "ok.timeout.json").exists()


def test_missing_executable_preserves_explicit_start_failure_without_private_filename(
    tmp_path: Path,
) -> None:
    executable = str(tmp_path / "does-not-exist-transition-program")
    with pytest.raises(ValueError, match="could not start; retained logs: missing-executable"):
        TRANSITION.run([executable], tmp_path, "missing-executable")
    receipt = (tmp_path / "missing-executable.launch-error.json").read_text(encoding="utf-8")
    assert executable not in receipt
    assert json.loads(receipt)["status"] == "START_FAILED"
    assert json.loads(receipt)["error_type"] == "FileNotFoundError"
    assert (tmp_path / "missing-executable.stdout.log").read_bytes() == b""
    assert (tmp_path / "missing-executable.stderr.log").read_bytes() == b""


def test_populated_sweep_replay_preserves_failed_unknown_rows_and_child_ids(
    tmp_path: Path,
) -> None:
    state = tmp_path / "state"
    with TRANSITION.ordinary_fixture_owner():
        TRANSITION.create_state(state)
        before = TRANSITION.snapshot(state)
        for _ in range(2):
            TRANSITION.state_replay(state)
            assert TRANSITION.snapshot(state) == before
        with sqlite3.connect(state / "analysis.sqlite3") as connection:
            assert connection.execute("SELECT COUNT(*) FROM admissions").fetchone()[0] == 3
            assert connection.execute("SELECT COUNT(*) FROM native_sweeps_v1").fetchone()[0] == 1
        with sqlite3.connect(state / "sweep.sqlite3") as connection:
            assert connection.execute("SELECT COUNT(*) FROM sweeps").fetchone()[0] == 1


@pytest.mark.parametrize("native", [False, True])
def test_unreadable_populated_sweep_cannot_certify_transition(tmp_path: Path, native: bool) -> None:
    from cadence_mcp_bridge.errors import InvalidInputError

    state = tmp_path / "state"
    with TRANSITION.ordinary_fixture_owner():
        TRANSITION.create_state(state)
        database, table = (
            ("analysis.sqlite3", "native_sweeps_v1") if native else ("sweep.sqlite3", "sweeps")
        )
        with sqlite3.connect(state / database) as connection:
            connection.execute(f"UPDATE {table} SET document='{{}}'")
        with pytest.raises(InvalidInputError):
            TRANSITION.state_replay(state)


def test_current_candidate_has_a_pinned_published_baseline() -> None:
    from cadence_mcp_bridge import __version__

    assert __version__ == TRANSITION.DESIGN_CANDIDATE
    assert ("2.3.0", __version__) in TRANSITION.PUBLISHED_PINS
    assert ("2.2.0", "2.3.0") in TRANSITION.PUBLISHED_PINS


def test_design_transition_only_accepts_exact_guidance_and_restoration():
    old = {name: {"description": "Original", "inputSchema": {}} for name in TRANSITION._LAYOUT}
    old.update({str(i): {"value": i} for i in range(93 - len(old))})
    new = deepcopy(old)
    for name in TRANSITION._LAYOUT:
        new[name]["description"] = (
            "Read cadence://rules/layout and cadence://rules/power-ground first. Original"
        )
    compare = TRANSITION.compare_catalogs
    assert compare([old, new, old, new], "2.4.0") == []
    for key in ("description", "inputSchema"):
        changed = deepcopy(new)
        changed["cadence_layout_plan"][key] = "different"
        with pytest.raises(ValueError, match="published declarations"):
            compare([old, changed, old, changed], "2.4.0")
        with pytest.raises(ValueError, match="rollback or restored"):
            compare([old, new, old, changed], "2.4.0")
    with pytest.raises(ValueError, match="planning declaration"):
        TRANSITION.check_design_declarations(old, new, native=True)


@pytest.mark.parametrize("candidate", ["2.1.0", "2.2.0", "2.3.0"])
def test_transition_compares_every_declaration_and_both_replays(candidate: str) -> None:
    count = 93 if candidate == "2.3.0" else 85
    old = {str(n): {"schema": n} for n in range(count)}
    approved = TRANSITION.ADDITIONS_2_2 if candidate == "2.2.0" else set()
    new = {**old, **{name: {"schema": 1} for name in approved}}
    compare = TRANSITION.compare_catalogs
    assert compare([old, new, old, new], candidate) == sorted(approved)
    changed = {**new, "1": {"schema": 0}}
    with pytest.raises(ValueError, match="published declarations"):
        compare([old, changed, old, changed], candidate)
    with pytest.raises(ValueError, match="rollback or restored"):
        compare([old, new, old, changed], candidate)
    with pytest.raises(ValueError, match="rollback or restored"):
        compare([old, new, {**old, "1": {}}, new], candidate)
    unexpected = {**new, "unknown": {}}
    if approved:
        del unexpected[sorted(approved)[0]]
    with pytest.raises(ValueError, match="unreviewed public"):
        compare([old, unexpected, old, unexpected], candidate)


def test_starter_settings_retain_legacy_context_without_optional_layout_rules(
    tmp_path: Path,
) -> None:
    from cadence_mcp_bridge.runtime_context import load_runtime

    TRANSITION.seed_settings(tmp_path)
    before = TRANSITION.snapshot(tmp_path)
    runtime = tmp_path / "runtime.json"
    (first,) = load_runtime(runtime)
    assert first.binding.context_id == "preserved"
    assert first.binding.layout_rule_pack_path is None
    assert first.context_sha256 == load_runtime(runtime)[0].context_sha256
    assert TRANSITION.snapshot(tmp_path) == before


def test_rollback_rejects_candidate_only_modules_left_in_the_package(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import cadence_mcp_bridge

    base = tmp_path / "cadence_mcp_bridge"
    base.mkdir()
    init = base / "__init__.py"
    init.write_bytes(b"")
    archive = tmp_path / "fixture.whl"
    with zipfile.ZipFile(archive, "w") as wheel:
        wheel.write(init, "cadence_mcp_bridge/__init__.py")
    monkeypatch.setattr(cadence_mcp_bridge, "__file__", str(init))
    monkeypatch.setattr(TRANSITION.sys, "prefix", str(tmp_path))
    monkeypatch.setattr(TRANSITION.sysconfig, "get_path", lambda _: str(tmp_path))
    assert TRANSITION.installed_files(archive) == 1
    (base / "leftover.py").write_bytes(b"")
    with pytest.raises(ValueError, match="untracked package"):
        TRANSITION.installed_files(archive)


@pytest.fixture
def transport_schemas(monkeypatch: pytest.MonkeyPatch) -> tuple[dict, dict]:
    defaults = {"remote_root": "synthetic-root", "runner_path": "synthetic-runner"}
    monkeypatch.setattr(
        TRANSITION,
        "_RETIRED_DEFAULTS",
        {key: hashlib.sha256(value.encode()).hexdigest() for key, value in defaults.items()},
    )
    old = {
        "properties": {
            **{k: {"type": "string", "default": v} for k, v in defaults.items()},
            "keep": {"type": "boolean", "default": False},
        },
        "required": ["keep"],
    }
    new = deepcopy(old)
    for key in defaults:
        new["properties"][key]["default"] = ""
    return old, new


@pytest.mark.parametrize("name", ["remote_root", "runner_path"])
def test_only_both_pinned_transport_defaults_may_be_cleared(transport_schemas, name):
    old, new = transport_schemas
    unchanged = deepcopy((old, new))
    check = TRANSITION.check_config_transition
    check(old, new)
    assert (old, new) == unchanged
    for value in (None, False, 0, "other", old["properties"][name]["default"]):
        changed = deepcopy(new)
        changed["properties"][name]["default"] = value
        with pytest.raises(ValueError, match="config"):
            check(old, changed)
    del new["properties"][name]["default"]
    with pytest.raises(ValueError, match="config"):
        check(old, new)
    old["properties"][name]["default"] = "unapproved"
    with pytest.raises(ValueError, match="published config"):
        check(old, unchanged[1])


def test_transport_change_cannot_hide_other_schema_changes(transport_schemas):
    old, new = transport_schemas
    for field in ("remote_root", "runner_path", "keep"):
        changed = deepcopy(new)
        changed["properties"][field]["type"] = "integer"
        with pytest.raises(ValueError, match="config"):
            TRANSITION.check_config_transition(old, changed)
    for props in (
        {**new["properties"], "extra": {}},
        {**new["properties"], "keep": {"type": "boolean", "default": 0}},
        {},
    ):
        with pytest.raises(ValueError, match="config"):
            TRANSITION.check_config_transition(old, {**new, "properties": props})
    with pytest.raises(ValueError, match="config"):
        TRANSITION.check_config_transition(old, {**new, "required": []})


def test_candidate_may_add_commands_and_choices_but_must_keep_old_settings_and_arguments(
    transport_schemas,
) -> None:
    from argparse import ArgumentParser

    old_parser = ArgumentParser()
    new_parser = ArgumentParser()
    old_parser.add_argument("--kind", choices=("old",))
    new_parser.add_argument("--kind", choices=("old", "new"))
    new_parser.add_subparsers().add_parser("added")
    old = {
        "context_sha256": "a" * 64,
        "config": transport_schemas[0],
        "native": {"inspect": {}},
        "cli": TRANSITION.cli_surface(old_parser),
    }
    new = {**old, "config": transport_schemas[1], "cli": TRANSITION.cli_surface(new_parser)}
    compare = TRANSITION.compare_surfaces
    result = compare([old, new, old, new])
    assert result["settings_schema_and_context_digest_equal"] is False
    assert result["settings_schema_equal_except_retired_defaults"] is True
    assert result["context_digest_equal"] is True
    assert result["settings_defaults_cleared"] == ["remote_root", "runner_path"]
    assert result["preserved_parser_nodes"] == 1
    assert result["candidate_parser_nodes"] == 2
    for key in ("context_sha256", "config", "native", "cli"):
        changed = {**new, key: None if key != "cli" else {}}
        with pytest.raises(ValueError):
            compare([old, changed, old, changed])
        with pytest.raises(ValueError, match="replay"):
            compare([old, new, old, changed])
    new_parser.add_argument("--replacement", required=True)
    added = {**new, "cli": TRANSITION.cli_surface(new_parser)}
    with pytest.raises(ValueError, match="required"):
        compare([old, added, old, added])
    new["cli"][""]["--kind"]["choices"] = ["new"]
    with pytest.raises(ValueError, match="argument changed"):
        compare([old, new, old, new])
