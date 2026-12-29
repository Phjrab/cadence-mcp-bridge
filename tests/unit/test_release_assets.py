from __future__ import annotations

import tomllib
from pathlib import Path

from cadence_mcp_bridge import __version__

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_package_verifier_is_bounded_and_checks_uninstall() -> None:
    source = (PROJECT_ROOT / "scripts" / "verify-package.ps1").read_text(encoding="utf-8")

    assert "GetTempPath" in source
    assert "StartsWith($temporaryBase" in source
    assert "uv build" in source
    assert "uv pip install" in source
    assert "uv pip uninstall" in source
    assert "find_spec('cadence_mcp_bridge') is None" in source
    assert "Remove-Item -LiteralPath $resolvedTemporaryRoot -Recurse -Force" in source


def test_release_candidate_versions_are_consistent() -> None:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((PROJECT_ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = next(p for p in lock["package"] if p["name"] == "cadence-mcp-bridge")
    assert project["project"]["version"] == locked["version"] == __version__


def test_candidate_documents_and_setup_links() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    folder = PROJECT_ROOT / "docs" / "releases" / __version__
    for name in ("INSTALL.md", "RELEASE_NOTES.md", "QUALIFICATION.md"):
        document = folder / name
        assert document.relative_to(PROJECT_ROOT).as_posix() in readme
        assert __version__ in document.read_text(encoding="utf-8").splitlines()[0]
    install = (folder / "INSTALL.md").read_text(encoding="utf-8")
    assert f"locked-runtime-{__version__}.txt" in install
    assert f"cadence_mcp_bridge-{__version__}-py3-none-any.whl" in install
    assert "experimental_personal_vm = false" in install
    assert "## Rollback" in install
    assert "docs/PERSONAL_VM.md" in readme and "docs/EXPERIMENTAL_DRAWING_PLAN.md" in readme


def test_final_release_notes_replace_the_draft() -> None:
    final_notes = PROJECT_ROOT / "docs" / "RELEASE_NOTES_v1.0.0.md"
    draft_notes = PROJECT_ROOT / "docs" / "RELEASE_NOTES_v1.0.0_DRAFT.md"

    assert final_notes.is_file()
    assert not draft_notes.exists()
    notes = final_notes.read_text(encoding="utf-8")
    assert "Release Candidate" in notes
    assert "not yet published" in notes


def test_design_write_verifier_requires_the_exact_confirmation() -> None:
    source = (PROJECT_ROOT / "scripts" / "verify-design-write.ps1").read_text(encoding="utf-8")
    cli = (PROJECT_ROOT / "src" / "cadence_mcp_bridge" / "write_validation_cli.py").read_text(
        encoding="utf-8"
    )

    assert 'ValidateSet("APPROVE_MCP_WRITE_VALIDATED_V2")' in source
    assert "cadence_design_write_plan" in cli
    assert "cadence_execute_design_write_validation" in cli
    assert 'if not plan.get("ready")' in cli
