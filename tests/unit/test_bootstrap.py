"""Runner content workflow tests are synthetic, never Cadence qualification."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from cadence_mcp_bridge import _runner_bootstrap as installer
from cadence_mcp_bridge import bootstrap
from cadence_mcp_bridge.__main__ import main

REAL_OPERATOR_LOCK = installer._operator_lock
EXAMPLES = Path(__file__).resolve().parents[2] / "docs/examples/onboarding"


@pytest.fixture
def prepared(tmp_path: Path):
    source = tmp_path / "bundle"
    report = bootstrap.bundle(EXAMPLES / "environment.json", source)
    target = tmp_path / "managed"
    target.mkdir()
    return source, target, report["manifest_sha256"]


@pytest.fixture
def prepared_bound(prepared):
    # Hash-valid synthetic content bound to this disposable Windows directory.
    # This is not a Linux environment profile or native qualification.
    source, target, _ = prepared
    profile = json.loads((source / "profile.json").read_bytes())
    profile["paths"]["managed_root"] = str(target.resolve())
    raw_profile = installer.canonical(profile)
    (source / "profile.json").write_bytes(raw_profile)
    manifest = json.loads((source / "manifest.json").read_bytes())
    manifest["profile_sha256"] = hashlib.sha256(raw_profile).hexdigest()
    manifest["files"]["profile.json"] = {
        "sha256": manifest["profile_sha256"],
        "bytes": len(raw_profile),
    }
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    return source, target, hashlib.sha256(raw).hexdigest()


def test_install_repeat_and_verify_content_only(prepared):
    source, target, digest = prepared
    first = bootstrap.install(source, target, digest)
    assert first["status"] == "INSTALL_CONTENT_VERIFIED"
    assert bootstrap.install(source, target, digest)["status"] == "EXISTING_EXACT_INSTALL"
    assert bootstrap.verify(target, digest)["execution_authorized"] is False
    assert not (target / "active-runner.json").exists()
    assert not list(target.glob("*.sqlite3"))


@pytest.mark.parametrize(
    "change", ["runner", "profile", "extra", "wrong_hash", "manifest", "linked"]
)
def test_modified_bundle_rejected_without_install(prepared, change):
    source, target, digest = prepared
    if change == "runner":
        (source / "runner.py").write_bytes(b"changed")
    elif change == "profile":
        (source / "profile.json").write_bytes(b"{}")
    elif change == "extra":
        (source / "unexpected.py").write_bytes(b"")
    elif change == "wrong_hash":
        digest = "0" * 64
    elif change == "manifest":
        (source / "manifest.json").write_bytes(b'{"schema_version":1,"schema_version":1}')
    else:
        original = source / "runner.py"
        original.rename(source / "original.py")
        try:
            original.symlink_to(source / "original.py")
        except OSError:
            pytest.skip("OS denies symlink fixture")
    with pytest.raises(ValueError):
        bootstrap.install(source, target, digest)
    assert not (target / "runtime").exists()


def test_partial_install_is_retained_and_never_overwritten(prepared):
    source, target, digest = prepared
    version = target / "runtime" / digest
    version.mkdir(parents=True)
    partial = version / "runner.py"
    partial.write_bytes(b"partial")
    with pytest.raises((ValueError, OSError)):
        bootstrap.install(source, target, digest)
    assert partial.read_bytes() == b"partial"


def test_existing_active_marker_and_update_are_rejected(prepared_bound):
    source, target, digest = prepared_bound
    bootstrap.install(source, target, digest)
    marker = target / "execution.lock"
    marker.write_bytes(b"unknown")
    with pytest.raises(ValueError, match="active_or_unresolved"):
        installer.activation(str(target), digest, None)
    marker.unlink()  # Owned synthetic fixture only.
    result = installer.activation(str(target), digest, None)
    assert result["execution_authorized"] is False
    before = (target / "active-runner.json").read_bytes()
    with pytest.raises(ValueError):
        installer.activation(str(target), digest, None)
    assert (target / "active-runner.json").read_bytes() == before


def test_export_standalone_installer_is_exclusive(tmp_path):
    output = tmp_path / "install.py"
    result = bootstrap.export_installer(output)
    assert result["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):
        bootstrap.export_installer(output)


def test_cli_errors_are_bounded(prepared, capsys):
    source, target, _ = prepared
    assert (
        main(
            [
                "runner",
                "install",
                "--bundle",
                str(source),
                "--target",
                str(target),
                "--expected-plan-sha256",
                "a" * 64,
            ]
        )
        == 1
    )
    report = capsys.readouterr().out
    assert "RUNNER_INSTALL_REJECTED" in report
    assert str(target) not in report


def test_content_hashes_and_private_asset_names(prepared):
    source, _, digest = prepared
    manifest = json.loads((source / "manifest.json").read_bytes())
    assert set(manifest["files"]) == {
        "runner.py",
        "probe.py",
        "profile.json",
        "launcher.py",
        "reservations.py",
    }
    assert hashlib.sha256((source / "manifest.json").read_bytes()).hexdigest() == digest
    assert "script" not in manifest


def test_hardlinked_asset_rejected(prepared, tmp_path):
    source, target, digest = prepared
    original = source / "runner.py"
    link = tmp_path / "hardlinked.py"
    try:
        link.hardlink_to(original)
    except OSError:
        pytest.skip("OS denies hardlink fixture")
    with pytest.raises(ValueError):
        bootstrap.install(source, target, digest)


def test_launcher_collision_preserves_existing_reference(prepared_bound):
    source, target, digest = prepared_bound
    bootstrap.install(source, target, digest)
    binary = target / "bin"
    binary.mkdir()
    existing = binary / "cadence-runner"
    existing.write_bytes(b"historical-reference")
    with pytest.raises(FileExistsError):
        installer.activation(str(target), digest, None)
    assert existing.read_bytes() == b"historical-reference"
    assert not (target / "active-runner.json").exists()


def test_deactivation_preserves_version_and_pointer(prepared_bound):
    source, target, digest = prepared_bound
    bootstrap.install(source, target, digest)
    installer.activation(str(target), digest, None)
    before = (target / "active-runner.json").read_bytes()
    assert installer.deactivate(str(target), digest)["execution_authorized"] is False
    assert (target / "active-runner.json").read_bytes() == before
    assert (target / "runtime" / digest / "runner.py").exists()


def test_untrusted_self_rehashed_runner_cannot_preflight(prepared, monkeypatch):
    source, _, _ = prepared
    path = source / "runner.py"
    path.write_bytes(path.read_bytes() + b"\n# changed\n")
    manifest = json.loads((source / "manifest.json").read_bytes())
    manifest["files"]["runner.py"] = {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "bytes": path.stat().st_size,
    }
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    from unittest.mock import MagicMock

    transport = MagicMock()
    monkeypatch.setattr("cadence_mcp_bridge.operator_transport.run_fixed", transport)
    with pytest.raises(ValueError, match="package_binding"):
        bootstrap.preflight(source, hashlib.sha256(raw).hexdigest())
    transport.assert_not_called()


def test_preflight_selects_exact_manifest_and_preserves_permission_rejection(prepared, monkeypatch):
    source, _, digest = prepared
    from unittest.mock import MagicMock

    transport = MagicMock(return_value=(1, b"", b"executable_permissions\n"))
    monkeypatch.setattr("cadence_mcp_bridge.operator_transport.run_fixed", transport)
    from cadence_mcp_bridge.environments import EnvironmentRejected

    with pytest.raises(EnvironmentRejected) as error:
        bootstrap.preflight(source, digest)
    assert error.value.reason == "executable_permissions"
    argv = transport.call_args.args[0]
    assert argv[-10:-5] == ["/usr/bin/python", "-E", "-s", "-B", "-c"]
    assert "LOCK_SH" in argv[-5] and "compile(source" in argv[-5]
    assert argv[-3] == digest and len(argv[-2]) == 64 and len(argv[-1]) == 32
    assert "StrictHostKeyChecking=yes" in argv
    assert not list(source.glob("*.sqlite3"))


@pytest.mark.parametrize(
    "target", ["/srv/project", "/srv/project/source", "/srv/other/.cadence_mcp"]
)
def test_native_install_target_must_match_hash_verified_managed_root(prepared, target):
    source, _, digest = prepared
    manifest, contents, _ = installer.validate(str(source), digest)
    with pytest.raises(ValueError, match="installation_target_binding"):
        installer.target_binding(manifest, contents, target)
    installer.target_binding(manifest, contents, "/srv/project/.cadence_mcp")


def test_standalone_wrong_target_creates_nothing(prepared):
    source, target, digest = prepared
    with pytest.raises(ValueError, match="installation_target_binding"):
        installer.install(str(source), str(target), digest)
    assert not list(target.iterdir())


def test_windows_local_content_scope_is_not_native_installation(prepared):
    import os

    if os.name != "nt":
        pytest.skip("Windows local staging scope")
    source, target, digest = prepared
    result = bootstrap.install(source, target, digest)
    assert result["installation_scope"] == "WINDOWS_LOCAL_CONTENT_STAGING_ONLY"
    assert result["native_installation_verified"] is False
    assert result["execution_authorized"] is False


@pytest.mark.parametrize("asset", ["_runner_launcher", "_generic_runner"])
@pytest.mark.parametrize(
    "mode,owner", [(0o40777, 500), (0o40775, 0), (0o40700, 501), (0o100600, 500)]
)
def test_native_runner_refuses_unsafe_ancestor_before_import(asset, mode, owner, monkeypatch):
    import importlib
    import ntpath
    from types import SimpleNamespace

    module = importlib.import_module("cadence_mcp_bridge." + asset)
    calls = []

    def observed(path):
        calls.append(path)
        return SimpleNamespace(st_mode=mode, st_uid=owner)

    fake = SimpleNamespace(name="posix", getuid=lambda: 500, path=ntpath, lstat=observed)
    monkeypatch.setattr(module, "os", fake)
    with pytest.raises(ValueError, match="runner_directory_permissions"):
        module.trusted_directory_chain("C:/owned/runtime/digest")
    assert len(calls) == 1


@pytest.mark.parametrize("asset", ["_runner_launcher", "_generic_runner"])
def test_native_runner_checks_complete_owned_or_root_ancestor_chain(asset, monkeypatch):
    import importlib
    import ntpath
    from types import SimpleNamespace

    module = importlib.import_module("cadence_mcp_bridge." + asset)
    calls = []

    def observed(path):
        calls.append(path)
        return SimpleNamespace(st_mode=0o40755, st_uid=0 if path == "C:\\" else 500)

    fake = SimpleNamespace(name="posix", getuid=lambda: 500, path=ntpath, lstat=observed)
    monkeypatch.setattr(module, "os", fake)
    module.trusted_directory_chain("C:/owned/runtime/digest")
    assert len(calls) == 4


@pytest.mark.parametrize("command", ["activate", "deactivate"])
def test_standalone_lifecycle_rejects_staged_wrong_target_without_writes(prepared, command):
    import subprocess
    import sys

    source, target, digest = prepared
    bootstrap.install(source, target, digest)
    # Even a copied active pointer cannot authorize writes under another root.
    if command == "deactivate":
        (target / "active-runner.json").write_bytes(
            installer.canonical({"schema_version": 1, "manifest_sha256": digest})
        )
    before = {
        p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob("*") if p.is_file()
    }
    exported = target.parent / "installer.py"
    bootstrap.export_installer(exported)
    result = subprocess.run(
        [sys.executable, "-I", str(exported), command, str(target), digest],
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 1
    assert b"RUNNER_INSTALL_REJECTED" in result.stderr
    assert not (target / "bin").exists()
    assert not (target / "runner-revoked.json").exists()
    assert {
        p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob("*") if p.is_file()
    } == before


def test_schema_one_history_remains_verifiable(prepared, capsys):
    source, target, _ = prepared
    (source / "reservations.py").unlink()  # Disposable bundle migration fixture only.
    manifest = json.loads((source / "manifest.json").read_bytes())
    manifest["schema_version"] = 1
    del manifest["files"]["reservations.py"]
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    digest = hashlib.sha256(raw).hexdigest()
    bootstrap.install(source, target, digest)
    assert bootstrap.verify(target, digest)["execution_authorized"] is False
    assert set(installer.validate(str(source), digest)[1]) == set(installer.LEGACY_FILES)
    # Historical content can be inspected, but cannot claim current-package preflight.
    with pytest.raises(ValueError, match="runner_package_binding_mismatch"):
        bootstrap.preflight(source, digest)
    assert (
        main(["runner", "preflight", "--bundle", str(source), "--expected-plan-sha256", digest])
        == 1
    )
    report = capsys.readouterr().out
    assert str(source) not in report and "REJECTED" in report


def test_reservation_asset_tamper_rejected(prepared):
    source, target, digest = prepared
    (source / "reservations.py").write_bytes(b"altered")
    with pytest.raises(ValueError, match="asset_drift"):
        bootstrap.install(source, target, digest)
    assert not (target / "runtime").exists()


@pytest.fixture
def operator_bound(prepared_bound, monkeypatch):
    # Portable content fixtures; actual shared flock is tested separately below.
    monkeypatch.setattr(installer, "_operator_lock", lambda target: None)
    source, target, digest = prepared_bound
    bootstrap.install(source, target, digest)
    binary = target / "bin"
    binary.mkdir()
    (binary / "cadence-runner").write_bytes(b"historical-reference")
    (target / "active-runner.json").write_bytes(b"historical-pointer")
    (target / "runner-revoked.json").write_bytes(b"historical-revocation")
    (target / "counter.json").write_bytes(b"historical-counter")
    return source, target, digest


def test_operator_activation_coexists_and_repeat_preserves_history(operator_bound):
    _, target, digest = operator_bound
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    first = installer.operator_activation(str(target), digest)
    assert first["status"] == "OPERATOR_ACTIVATION_RECORDED_NOT_QUALIFIED"
    assert not first["execution_authorized"]
    assert (
        installer.operator_activation(str(target), digest)["status"]
        == "EXISTING_EXACT_OPERATOR_ACTIVATION"
    )
    for name, data in before.items():
        assert (target / name).read_bytes() == data
    assert (target / "bin/cadence-operator-runner").read_bytes() == (
        target / "runtime" / digest / "launcher.py"
    ).read_bytes()


def test_operator_partial_activation_resumes_exact_launcher(operator_bound, monkeypatch):
    _, target, digest = operator_bound
    original = installer._publish_operator_state

    def interrupted(path, value, guard=None):
        if path.endswith("active-operator-runner.json"):
            raise OSError("simulated interruption before pointer")
        return original(path, value, guard)

    monkeypatch.setattr(installer, "_publish_operator_state", interrupted)
    with pytest.raises(OSError, match="interruption"):
        installer.operator_activation(str(target), digest)
    assert (target / "bin/cadence-operator-runner").exists()
    assert not (target / "active-operator-runner.json").exists()
    monkeypatch.setattr(installer, "_publish_operator_state", original)
    assert (
        installer.operator_activation(str(target), digest)["status"]
        == "OPERATOR_ACTIVATION_RECORDED_NOT_QUALIFIED"
    )


def test_operator_launcher_collision_fails_without_overwrite(operator_bound):
    _, target, digest = operator_bound
    launcher = target / "bin/cadence-operator-runner"
    launcher.write_bytes(b"unrelated code")
    launcher.chmod(0o700)
    with pytest.raises(ValueError, match="operator_launcher_collision"):
        installer.operator_activation(str(target), digest)
    assert launcher.read_bytes() == b"unrelated code"
    assert not (target / "active-operator-runner.json").exists()


def test_operator_activation_syncs_launcher_entry_before_pointer(operator_bound, monkeypatch):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX activation directory durability")
    _, target, digest = operator_bound
    original_fsync = os.fsync
    original_publish = installer._publish_operator_state
    binary_identity = ((target / "bin").stat().st_dev, (target / "bin").stat().st_ino)
    target_identity = (target.stat().st_dev, target.stat().st_ino)
    runtime_identity = ((target / "runtime").stat().st_dev, (target / "runtime").stat().st_ino)
    version = target / "runtime" / digest
    version_identity = (version.stat().st_dev, version.stat().st_ino)
    events = []

    def observed_fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            identity = (info.st_dev, info.st_ino)
            identities = {
                binary_identity: "binary_directory", target_identity: "managed_directory",
                runtime_identity: "runtime_directory", version_identity: "version_directory",
            }
            assert identity in identities
            events.append(identities[identity])
        else:
            assert stat.S_ISREG(info.st_mode)
            events.append("file")
        original_fsync(fd)

    def observed_publish(path, value, guard=None):
        assert events[-1] == "binary_directory"
        events.append("pointer_publish")
        return original_publish(path, value, guard)

    monkeypatch.setattr(os, "fsync", observed_fsync)
    monkeypatch.setattr(installer, "_publish_operator_state", observed_publish)
    installer.operator_activation(str(target), digest)
    assert events == [
        *(["file"] * 6),
        "version_directory",
        "runtime_directory",
        "file",
        "binary_directory",
        "pointer_publish",
        "file",
        "managed_directory",
        "managed_directory",
        "managed_directory",
    ]
    pointer = target / "active-operator-runner.json"
    identity = (pointer.stat().st_dev, pointer.stat().st_ino)
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    events.clear()
    assert (
        installer.operator_activation(str(target), digest)["status"]
        == "EXISTING_EXACT_OPERATOR_ACTIVATION"
    )
    assert events == [
        *(["file"] * 6), "version_directory", "runtime_directory", "file",
        "binary_directory", "managed_directory"
    ]
    assert (pointer.stat().st_dev, pointer.stat().st_ino) == identity
    assert {
        p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
    } == before


@pytest.mark.parametrize("prior_state", ["absent", "launcher_only", "complete", "pointer_only"])
def test_operator_activation_launcher_directory_sync_failure_preserves_and_recovers(
    operator_bound, monkeypatch, prior_state
):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX activation directory durability")
    _, target, digest = operator_bound
    launcher = target / "bin/cadence-operator-runner"
    pointer = target / "active-operator-runner.json"
    if prior_state == "launcher_only":
        installer.exclusive(
            str(launcher), (target / "runtime" / digest / "launcher.py").read_bytes(), 0o700
        )
    elif prior_state in ("complete", "pointer_only"):
        installer.operator_activation(str(target), digest)
        if prior_state == "pointer_only":
            launcher.unlink()  # Disposable interrupted-installation fixture only.
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    original_fsync = os.fsync
    binary_identity = ((target / "bin").stat().st_dev, (target / "bin").stat().st_ino)
    attempted = []

    def interrupted_fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            if (info.st_dev, info.st_ino) != binary_identity:
                original_fsync(fd)
                return
            attempted.append("binary_directory")
            raise OSError("simulated launcher directory sync failure before pointer")
        attempted.append("launcher_file")
        original_fsync(fd)

    monkeypatch.setattr(os, "fsync", interrupted_fsync)
    with pytest.raises(OSError, match="launcher directory sync failure before pointer"):
        installer.operator_activation(str(target), digest)
    assert attempted == ["launcher_file"] * 7 + ["binary_directory"]
    assert pointer.exists() == (prior_state in ("complete", "pointer_only"))
    assert not list(target.glob(".operator-state-*"))
    for name, raw in before.items():
        assert (target / name).read_bytes() == raw
    assert launcher.read_bytes() == (target / "runtime" / digest / "launcher.py").read_bytes()
    launcher_identity = (launcher.stat().st_dev, launcher.stat().st_ino)
    monkeypatch.setattr(os, "fsync", original_fsync)
    assert installer.operator_activation(str(target), digest)["execution_authorized"] is False
    assert installer.operator_activation(str(target), digest)["execution_authorized"] is False
    assert (launcher.stat().st_dev, launcher.stat().st_ino) == launcher_identity
    for name, raw in before.items():
        assert (target / name).read_bytes() == raw


def test_operator_deactivation_is_repeatable_preserves_bytes_and_blocks_reactivation(
    operator_bound,
):
    _, target, digest = operator_bound
    installer.operator_activation(str(target), digest)
    before = (target / "active-operator-runner.json").read_bytes()
    assert installer.operator_deactivate(str(target), digest)["execution_authorized"] is False
    assert installer.operator_deactivate(str(target), digest)["execution_authorized"] is False
    assert (target / "active-operator-runner.json").read_bytes() == before
    with pytest.raises(ValueError, match="operator_runner_revoked"):
        installer.operator_activation(str(target), digest)
    assert (target / "runner-revoked.json").read_bytes() == b"historical-revocation"


def test_operator_deactivation_syncs_file_and_directory_before_success(operator_bound, monkeypatch):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX revocation directory durability")
    _, target, digest = operator_bound
    installer.operator_activation(str(target), digest)
    original_fsync = os.fsync
    directory_identity = (target.stat().st_dev, target.stat().st_ino)
    synced = []

    def observed_fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            assert (info.st_dev, info.st_ino) == directory_identity
            synced.append("managed_directory")
        else:
            assert stat.S_ISREG(info.st_mode)
            synced.append("revocation_file")
        original_fsync(fd)

    monkeypatch.setattr(os, "fsync", observed_fsync)
    expected = {"status": "OPERATOR_DEACTIVATED_HISTORY_RETAINED", "execution_authorized": False}
    assert installer.operator_deactivate(str(target), digest) == expected
    assert synced == [
        "revocation_file",
        "managed_directory",
        "managed_directory",
        "managed_directory",
    ]
    revoked = target / "operator-runner-revoked.json"
    contents = revoked.read_bytes()
    identity = (revoked.stat().st_dev, revoked.stat().st_ino)
    synced.clear()
    assert installer.operator_deactivate(str(target), digest) == expected
    assert synced == ["managed_directory"]
    assert revoked.read_bytes() == contents
    assert (revoked.stat().st_dev, revoked.stat().st_ino) == identity


@pytest.mark.parametrize("already_exists", [False, True])
def test_operator_deactivation_directory_sync_failure_preserves_and_recovers(
    operator_bound, monkeypatch, already_exists
):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX revocation directory durability")
    _, target, digest = operator_bound
    installer.operator_activation(str(target), digest)
    if already_exists:
        installer.operator_deactivate(str(target), digest)
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    original_fsync = os.fsync
    directory_identity = (target.stat().st_dev, target.stat().st_ino)
    attempted = []

    def interrupted_fsync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            assert (info.st_dev, info.st_ino) == directory_identity
            attempted.append("managed_directory")
            if already_exists or attempted.count("managed_directory") == 2:
                raise OSError("simulated directory sync failure before success")
            return original_fsync(fd)
        attempted.append("revocation_file")
        original_fsync(fd)

    monkeypatch.setattr(os, "fsync", interrupted_fsync)
    with pytest.raises(OSError, match="directory sync failure before success"):
        installer.operator_deactivate(str(target), digest)
    assert attempted == (
        ["managed_directory"]
        if already_exists
        else ["revocation_file", "managed_directory", "managed_directory"]
    )
    for name, content in before.items():
        assert (target / name).read_bytes() == content
    revoked = target / "operator-runner-revoked.json"
    assert revoked.read_bytes() == (target / "active-operator-runner.json").read_bytes()
    retained = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    identity = (revoked.stat().st_dev, revoked.stat().st_ino)
    monkeypatch.setattr(os, "fsync", original_fsync)
    expected = {"status": "OPERATOR_DEACTIVATED_HISTORY_RETAINED", "execution_authorized": False}
    assert installer.operator_deactivate(str(target), digest) == expected
    assert installer.operator_deactivate(str(target), digest) == expected
    assert {
        p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
    } == retained
    assert (revoked.stat().st_dev, revoked.stat().st_ino) == identity
    with pytest.raises(ValueError, match="operator_runner_revoked"):
        installer.operator_activation(str(target), digest)


@pytest.mark.parametrize("action", ["activate", "deactivate"])
@pytest.mark.parametrize("failure", ["write", "fsync", "publish"])
def test_operator_state_inside_write_failure_retains_candidate_and_recovers(
    operator_bound, monkeypatch, action, failure
):
    _, target, digest = operator_bound
    if action == "deactivate":
        installer.operator_activation(str(target), digest)
    else:
        # The interrupted record follows the complete launcher, as in known recovery.
        installer.exclusive(
            str(target / "bin/cadence-operator-runner"),
            (target / "runtime" / digest / "launcher.py").read_bytes(),
            0o700,
        )
    name = "active-operator-runner.json" if action == "activate" else "operator-runner-revoked.json"
    final = target / name
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    function = (
        installer.operator_activation if action == "activate" else installer.operator_deactivate
    )
    original_write, original_fsync, original_rename = (
        installer.os.write,
        installer.os.fsync,
        installer.os.rename,
    )

    def interrupted_write(fd, raw):
        if failure == "write":
            original_write(fd, raw[:7])
            raise OSError("simulated partial state write")
        return original_write(fd, raw)

    def interrupted_fsync(fd):
        import stat

        info = installer.os.fstat(fd)
        candidate_inodes = {p.stat().st_ino for p in target.glob(".operator-state-*")}
        if failure == "fsync" and stat.S_ISREG(info.st_mode) and info.st_ino in candidate_inodes:
            raise OSError("simulated state fsync failure")
        return original_fsync(fd)

    def interrupted_publish(source, destination):
        if failure == "publish":
            raise OSError("simulated state publication failure")
        return original_rename(source, destination)

    monkeypatch.setattr(installer.os, "write", interrupted_write)
    monkeypatch.setattr(installer.os, "fsync", interrupted_fsync)
    monkeypatch.setattr(installer.os, "rename", interrupted_publish)
    with pytest.raises(OSError, match="simulated"):
        function(str(target), digest)
    assert not final.exists()
    candidates = list(target.glob(".operator-state-*"))
    assert len(candidates) == 1
    retained = {p.name: p.read_bytes() for p in candidates}
    if failure == "write":
        assert len(candidates[0].read_bytes()) == 7
    for path, raw in before.items():
        assert (target / path).read_bytes() == raw
    monkeypatch.setattr(installer.os, "write", original_write)
    monkeypatch.setattr(installer.os, "fsync", original_fsync)
    monkeypatch.setattr(installer.os, "rename", original_rename)
    result = function(str(target), digest)
    assert result["execution_authorized"] is False
    inode = (final.stat().st_dev, final.stat().st_ino)
    function(str(target), digest)
    assert (final.stat().st_dev, final.stat().st_ino) == inode
    assert {p.name: p.read_bytes() for p in target.glob(".operator-state-*")} == retained
    expected = installer.canonical({"schema_version": 1, "manifest_sha256": digest})
    assert final.read_bytes() == expected


@pytest.mark.parametrize("action", ["activate", "deactivate"])
def test_operator_state_publish_collision_preserves_unrelated_marker(
    operator_bound, monkeypatch, action
):
    _, target, digest = operator_bound
    if action == "deactivate":
        installer.operator_activation(str(target), digest)
    name = "active-operator-runner.json" if action == "activate" else "operator-runner-revoked.json"
    final = target / name
    original_write = installer.os.write

    def colliding_write(fd, raw):
        wrote = original_write(fd, raw)
        final.write_bytes(b"unrelated marker")
        final.chmod(0o600)
        return wrote

    monkeypatch.setattr(installer.os, "write", colliding_write)
    function = (
        installer.operator_activation if action == "activate" else installer.operator_deactivate
    )
    with pytest.raises(ValueError, match="operator_state_publish_conflict"):
        function(str(target), digest)
    assert final.read_bytes() == b"unrelated marker"
    assert len(list(target.glob(".operator-state-*"))) == 1


def test_operator_wrong_manifest_and_active_jobs_deny_before_writes(operator_bound):
    _, target, digest = operator_bound
    (target / "execution.lock").write_bytes(b"unresolved")
    with pytest.raises(ValueError, match="active_or_unresolved_jobs"):
        installer.operator_activation(str(target), digest)
    assert not (target / "bin/cadence-operator-runner").exists()
    assert (target / "counter.json").read_bytes() == b"historical-counter"


def test_operator_lock_requires_existing_domain_and_obeys_flock(tmp_path, monkeypatch):
    import os
    import stat

    if os.name == "nt":
        pytest.skip("Linux shared resource lock")
    import fcntl

    real_lstat = os.lstat

    # The fixture ancestors are deliberately disposable /tmp, not a native target.
    def fixture_stat(path):
        info = real_lstat(path)
        if str(path) in ("/tmp", "/tmp/pytest-of-root"):
            parts = list(info)
            parts[0] = stat.S_IFDIR | 0o755
            return os.stat_result(parts)
        return info

    monkeypatch.setattr(os, "lstat", fixture_stat)
    with pytest.raises(OSError):
        installer._operator_lock(str(tmp_path))
    lock = tmp_path / "run.lock"
    assert not lock.exists()
    lock.write_bytes(b"")
    lock.chmod(0o600)
    with lock.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ValueError, match="operator_domain_busy"):
            installer._operator_lock(str(tmp_path))
    fd = installer._operator_lock(str(tmp_path))
    os.close(fd)


@pytest.mark.parametrize("version", [True, 1.0])
def test_operator_state_rejects_coerced_version_without_mutation(operator_bound, version):
    _, target, digest = operator_bound
    state = target / "active-operator-runner.json"
    raw = installer.canonical({"schema_version": version, "manifest_sha256": digest})
    state.write_bytes(raw)
    state.chmod(0o600)
    with pytest.raises(ValueError, match="operator_state_shape"):
        installer.operator_activation(str(target), digest)
    assert state.read_bytes() == raw
    assert not (target / "bin/cadence-operator-runner").exists()


@pytest.fixture
def operator_update_pair(operator_bound):
    source, target, expected = operator_bound
    launcher = source / "launcher.py"
    reviewed_launcher = launcher.read_bytes()
    # The old version is explicitly synthetic history; the new executable is
    # exactly the current independently reviewed package asset, never arbitrary.
    launcher.write_bytes(reviewed_launcher + b"\n# synthetic historical launcher revision\n")
    manifest = json.loads((source / "manifest.json").read_bytes())
    manifest["files"]["launcher.py"] = {
        "sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
        "bytes": len(launcher.read_bytes()),
    }
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    previous = hashlib.sha256(raw).hexdigest()
    bootstrap.install(source, target, previous)
    # Explicit disposable historical state, never accepted by current activation.
    binary = target / "bin"
    binary.mkdir(mode=0o700, exist_ok=True)
    installer.exclusive(str(binary / "cadence-operator-runner"), launcher.read_bytes(), 0o700)
    installer.exclusive(str(target / "active-operator-runner.json"), installer.canonical({
        "schema_version": 1, "manifest_sha256": previous,
    }))
    launcher.write_bytes(reviewed_launcher)
    manifest["files"]["launcher.py"] = {
        "sha256": hashlib.sha256(reviewed_launcher).hexdigest(),
        "bytes": len(reviewed_launcher),
    }
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    assert hashlib.sha256(raw).hexdigest() == expected
    bootstrap.install(source, target, expected)
    return source, target, previous, expected


def test_operator_preflight_update_preserves_history_and_is_idempotent(operator_update_pair):
    _, target, previous, expected = operator_update_pair
    old_version = target / "runtime" / previous
    old = {p.name: p.read_bytes() for p in old_version.iterdir()}
    receipt = installer.operator_preflight_update(str(target), expected, previous)
    assert receipt["execution_authorized"] is False
    assert receipt["status"] == "OPERATOR_PREFLIGHT_UPDATE_RECORDED"
    snapshot = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    assert installer.operator_preflight_update(str(target), expected, previous) == receipt
    assert {
        p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
    } == snapshot
    assert {p.name: p.read_bytes() for p in old_version.iterdir()} == old
    assert (target / "bin/cadence-runner").read_bytes() == b"historical-reference"
    assert (target / "active-runner.json").read_bytes() == b"historical-pointer"
    assert (target / "counter.json").read_bytes() == b"historical-counter"


def test_operator_preflight_update_recovers_interrupted_pair(operator_update_pair, monkeypatch):
    _, target, previous, expected = operator_update_pair
    original = installer._replace_operator_file

    def interrupted(source, destination):
        if destination.endswith("active-operator-runner.json"):
            raise OSError("simulated crash between launcher and pointer")
        return original(source, destination)

    monkeypatch.setattr(installer, "_replace_operator_file", interrupted)
    with pytest.raises(OSError, match="simulated crash"):
        installer.operator_preflight_update(str(target), expected, previous)
    assert (
        json.loads((target / "active-operator-runner.json").read_bytes())["manifest_sha256"]
        == previous
    )
    assert (target / "bin/cadence-operator-runner").read_bytes() == (
        target / "runtime" / expected / "launcher.py"
    ).read_bytes()
    monkeypatch.setattr(installer, "_replace_operator_file", original)
    installer.operator_preflight_update(str(target), expected, previous)
    assert (
        json.loads((target / "active-operator-runner.json").read_bytes())["manifest_sha256"]
        == expected
    )


def test_operator_preflight_update_refuses_orphan_replacement(operator_update_pair):
    _, target, previous, expected = operator_update_pair
    state = target / "active-operator-runner.json"
    state.write_bytes(installer.canonical({"schema_version": 1, "manifest_sha256": expected}))
    (target / "bin/cadence-operator-runner").write_bytes(
        (target / "runtime" / expected / "launcher.py").read_bytes()
    )
    with pytest.raises(ValueError, match="operator_update_history_missing"):
        installer.operator_preflight_update(str(target), expected, previous)
    assert not (target / "operator-activation-history").exists() or not list(
        (target / "operator-activation-history").iterdir()
    )


@pytest.mark.parametrize("change", ["runner.py", "profile.json", "probe.py", "reservations.py"])
def test_operator_preflight_update_refuses_nonlauncher_change(operator_update_pair, change):
    source, target, previous, _ = operator_update_pair
    asset = source / change
    asset.write_bytes(asset.read_bytes() + b"\n")
    manifest = json.loads((source / "manifest.json").read_bytes())
    digest = hashlib.sha256(asset.read_bytes()).hexdigest()
    manifest["files"][change] = {"sha256": digest, "bytes": len(asset.read_bytes())}
    if change == "profile.json":
        manifest["profile_sha256"] = digest
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    expected = hashlib.sha256(raw).hexdigest()
    bootstrap.install(source, target, expected)
    before = (target / "active-operator-runner.json").read_bytes()
    with pytest.raises(ValueError, match="preflight_only_update_required"):
        installer.operator_preflight_update(str(target), expected, previous)
    assert (target / "active-operator-runner.json").read_bytes() == before
    assert not (target / "operator-activation-history").exists()


def test_operator_update_rejects_reversed_pair(operator_update_pair):
    _, target, previous, expected = operator_update_pair
    installer.operator_preflight_update(str(target), expected, previous)
    (target / "bin/cadence-operator-runner").write_bytes(
        (target / "runtime" / previous / "launcher.py").read_bytes()
    )
    with pytest.raises(ValueError, match="operator_update_state_drift"):
        installer.operator_preflight_update(str(target), expected, previous)
    assert (
        json.loads((target / "active-operator-runner.json").read_bytes())["manifest_sha256"]
        == expected
    )


def test_operator_lock_rechecks_path_after_flock(tmp_path, monkeypatch):
    import os

    if os.name != "posix":
        pytest.skip("POSIX lock replacement race")
    import fcntl

    root = tmp_path / "managed"
    root.mkdir(mode=0o700)
    lock = root / "run.lock"
    lock.write_bytes(b"original lock")
    lock.chmod(0o600)
    original = fcntl.flock

    def replace_after_acquire(fd, operation):
        original(fd, operation)
        lock.rename(root / "preserved-lock")
        lock.write_bytes(b"replacement lock")
        lock.chmod(0o600)

    monkeypatch.setattr(fcntl, "flock", replace_after_acquire)
    with pytest.raises(ValueError, match="operator_lock_drift"):
        installer._operator_lock(str(root))
    assert (root / "preserved-lock").read_bytes() == b"original lock"
    assert lock.read_bytes() == b"replacement lock"


@pytest.mark.parametrize("completed", [False, True])
def test_operator_update_rejects_opposite_transition_before_new_history(
    operator_update_pair, monkeypatch, completed,
):
    _, target, previous, expected = operator_update_pair
    original = installer._replace_operator_file
    if not completed:
        def interrupted(source, destination):
            if destination.endswith("active-operator-runner.json"):
                raise OSError("interrupted forward pointer")
            return original(source, destination)
        monkeypatch.setattr(installer, "_replace_operator_file", interrupted)
        with pytest.raises(OSError, match="interrupted forward"):
            installer.operator_preflight_update(str(target), expected, previous)
        monkeypatch.setattr(installer, "_replace_operator_file", original)
    else:
        installer.operator_preflight_update(str(target), expected, previous)
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="operator_update_reverse_history"):
        installer.operator_preflight_update(str(target), previous, expected)
    assert {
        p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
    } == before
    reverse = installer.digest((expected + "-" + previous).encode("ascii"))
    assert not (target / "operator-activation-history" / (reverse + ".json")).exists()
    assert not (target / "operator-activation-history" / (reverse + ".complete.json")).exists()


@pytest.mark.parametrize("phase", ["transition", "launcher", "pointer", "completion"])
def test_operator_update_retries_failed_durability_barrier_before_advancing(
    operator_update_pair, monkeypatch, phase,
):
    _, target, previous, expected = operator_update_pair
    history = target / "operator-activation-history"
    key = installer.digest((previous + "-" + expected).encode("ascii"))
    evidence = history / (key + ".json")
    complete = history / (key + ".complete.json")
    pointer = target / "active-operator-runner.json"
    launcher = target / "bin/cadence-operator-runner"
    old_launcher = (target / "runtime" / previous / "launcher.py").read_bytes()
    new_launcher = (target / "runtime" / expected / "launcher.py").read_bytes()
    original = installer._sync_directory
    attempted = []

    def interrupted(path):
        current = json.loads(pointer.read_bytes())["manifest_sha256"]
        matches = (
            (phase == "transition" and Path(path) == history and evidence.exists()
             and not complete.exists() and launcher.read_bytes() == old_launcher)
            or (phase == "launcher" and Path(path) == target / "bin"
                and launcher.read_bytes() == new_launcher and current == previous
                and not (target / "bin/operator-launcher-update.pending").exists())
            or (phase == "pointer" and Path(path) == target and current == expected
                and not complete.exists())
            or (phase == "completion" and Path(path) == history and complete.exists())
        )
        if matches:
            attempted.append(phase)
            raise OSError("interrupted " + phase + " directory sync")
        return original(path)

    monkeypatch.setattr(installer, "_sync_directory", interrupted)
    with pytest.raises(OSError, match="interrupted " + phase):
        installer.operator_preflight_update(str(target), expected, previous)
    interrupted_state = {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    }
    with pytest.raises(OSError, match="interrupted " + phase):
        installer.operator_preflight_update(str(target), expected, previous)
    assert attempted == [phase, phase]
    assert {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    } == interrupted_state
    assert json.loads(pointer.read_bytes())["manifest_sha256"] == (
        previous if phase in ("transition", "launcher") else expected
    )
    if phase != "completion":
        assert not complete.exists()
    monkeypatch.setattr(installer, "_sync_directory", original)
    installer.operator_preflight_update(str(target), expected, previous)
    assert launcher.read_bytes() == new_launcher
    assert json.loads(pointer.read_bytes())["manifest_sha256"] == expected
    assert complete.read_bytes() == evidence.read_bytes()
    for name, (raw, _dev, _ino) in interrupted_state.items():
        if name not in (Path("active-operator-runner.json"), Path("bin/cadence-operator-runner")):
            assert (target / name).read_bytes() == raw
    completed_state = {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    }
    installer.operator_preflight_update(str(target), expected, previous)
    assert {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    } == completed_state


def test_operator_update_completed_retry_syncs_actual_parent_directories(
    operator_update_pair, monkeypatch,
):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX update receipt and launcher directory durability")
    _, target, previous, expected = operator_update_pair
    installer.operator_preflight_update(str(target), expected, previous)
    history = target / "operator-activation-history"
    version = target / "runtime" / expected
    paths = [version, version.parent, target, history, target / "bin"]
    identities = {(p.stat().st_dev, p.stat().st_ino): p for p in paths}
    original = os.fsync
    observed = []

    def synced(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            observed.append(identities[(info.st_dev, info.st_ino)])
        else:
            assert stat.S_ISREG(info.st_mode)
        original(fd)

    monkeypatch.setattr(os, "fsync", synced)
    installer.operator_preflight_update(str(target), expected, previous)
    assert observed == [version, version.parent, target, history, target / "bin", target, history]


@pytest.mark.parametrize("name", ["transition.json", "launcher.pending"])
def test_retained_operator_update_record_retries_failed_file_sync(tmp_path, monkeypatch, name):
    import os
    import stat

    path = tmp_path / name
    data = b"exact durable update record"
    original = os.fsync
    attempted = []

    def interrupted(fd):
        assert stat.S_ISREG(os.fstat(fd).st_mode)
        attempted.append("file")
        raise OSError("interrupted retained file sync")

    monkeypatch.setattr(os, "fsync", interrupted)
    with pytest.raises(OSError, match="retained file sync"):
        installer._retain_exact(str(path), data)
    identity = (path.stat().st_dev, path.stat().st_ino)
    with pytest.raises(OSError, match="retained file sync"):
        installer._retain_exact(str(path), data)
    assert attempted == ["file", "file"] and path.read_bytes() == data
    assert (path.stat().st_dev, path.stat().st_ino) == identity
    monkeypatch.setattr(os, "fsync", original)
    installer._retain_exact(str(path), data)
    assert path.read_bytes() == data
    assert (path.stat().st_dev, path.stat().st_ino) == identity


@pytest.mark.parametrize("change", ["replace", "append-code", "append-comment"])
def test_operator_update_rejects_self_rehashed_unreviewed_launcher_without_mutation(
    operator_update_pair, change,
):
    source, target, previous, _expected = operator_update_pair
    launcher = source / "launcher.py"
    if change == "replace":
        launcher.write_bytes(b"import os; os.system('arbitrary-code-must-not-execute')\n")
    else:
        launcher.write_bytes(launcher.read_bytes() + (
            b"\nraise SystemExit('arbitrary-code-must-not-execute')\n"
            if change == "append-code" else b"\n# unreviewed content\n"
        ))
    manifest = json.loads((source / "manifest.json").read_bytes())
    manifest["files"]["launcher.py"] = {
        "sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
        "bytes": len(launcher.read_bytes()),
    }
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    expected = hashlib.sha256(raw).hexdigest()
    bootstrap.install(source, target, expected)
    before = {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    }
    with pytest.raises(ValueError, match="operator_update_launcher_not_reviewed"):
        installer.operator_preflight_update(str(target), expected, previous)
    assert {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    } == before
    assert not (target / "operator-activation-history").exists()


@pytest.mark.parametrize("name", ["probe.py", "runner.py", "launcher.py", "reservations.py"])
@pytest.mark.parametrize("change", ["replace", "append-code", "append-comment"])
def test_initial_operator_activation_rejects_self_rehashed_unreviewed_code(
    operator_bound, name, change,
):
    source, target, _ = operator_bound
    asset = source / name
    value = (b"raise SystemExit('unreviewed-code')\n" if change == "replace" else
             asset.read_bytes() + (b"\nraise SystemExit('unreviewed-code')\n"
                                  if change == "append-code" else b"\n# unreviewed comment\n"))
    asset.write_bytes(value)
    manifest = json.loads((source / "manifest.json").read_bytes())
    manifest["files"][name] = {"sha256": hashlib.sha256(value).hexdigest(), "bytes": len(value)}
    raw = installer.canonical(manifest)
    (source / "manifest.json").write_bytes(raw)
    expected = hashlib.sha256(raw).hexdigest()
    bootstrap.install(source, target, expected)
    before = {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    }
    with pytest.raises(ValueError, match="operator_activation_.*_not_reviewed"):
        installer.operator_activation(str(target), expected)
    assert {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    } == before
    assert not (target / "active-operator-runner.json").exists()
    assert not (target / "bin/cadence-operator-runner").exists()


def test_reviewed_operator_pins_match_exact_package_assets(prepared_bound):
    source, target, expected = prepared_bound
    bootstrap.install(source, target, expected)
    manifest, contents, raw = installer.validate(str(source), expected)
    installer.reviewed_operator_assets(contents, "activation")
    assert set(installer.REVIEWED_OPERATOR_SHA256) == set(installer.FILES) - {"profile.json"}


@pytest.mark.parametrize("action", ["activation", "update"])
@pytest.mark.parametrize("retained_sha", [
    "959712af7bacb06fac9dda204fe4ab9db3a8e51c8e51743805eb5f7d61e5b372",
    "07d6c5383beca4cf6d477c92212dada163adf27656eeebb0f3855c871c730bf4",
    "6e623682ab0c416dc6bc9b5eaf37e152e78781933de038c63d6f6bc19b4c158d",
    "a1f81b11ab37d87a019b356bf752415c12ee8c8c18868635c404d7709ed8481a",
    "ff190692428e48ca9cfde4a341dd6756255b535b28724d1ec3b73788c786c25c",
])
def test_retained_operator_pin_applies_only_to_reservations(
    prepared_bound, monkeypatch, action, retained_sha
):
    source, _, digest = prepared_bound
    _, contents, _ = installer.validate(str(source), digest)
    current = contents["reservations.py"]
    current_sha = installer.digest(current.replace(b"\r\n", b"\n"))
    original_digest = installer.digest

    # The retained source bytes live in the previous immutable bundle. Simulate
    # their exact digest so this test needs no archived asset or git history.
    def retained_digest(raw):
        match = original_digest(raw)
        if match == current_sha:
            return retained_sha
        return match

    monkeypatch.setattr(installer, "digest", retained_digest)
    installer.reviewed_operator_assets(contents, action)
    with pytest.raises(ValueError, match="operator_" + action + "_probe_not_reviewed"):
        installer.reviewed_operator_assets(dict(contents, **{"probe.py": current}), action)
    with pytest.raises(ValueError, match="operator_" + action + "_reservations_not_reviewed"):
        installer.reviewed_operator_assets(
            dict(contents, **{"reservations.py": current + b"\n# unreviewed bytes\n"}), action,
        )


@pytest.mark.parametrize("barrier", ["version", "runtime"])
@pytest.mark.parametrize("existing", [False, True])
def test_operator_runtime_durability_failure_preserves_pointer_and_retries(
    operator_bound, monkeypatch, barrier, existing
):
    _, target, digest = operator_bound
    version = target / "runtime" / digest
    pointer = target / "active-operator-runner.json"
    if existing:
        installer.operator_activation(str(target), digest)
    before = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    fail_path = version if barrier == "version" else version.parent
    original = installer._sync_directory
    calls = []

    def interrupted(path):
        calls.append(Path(path))
        if Path(path) == fail_path:
            raise OSError("synthetic runtime directory barrier failure")
        original(path)

    monkeypatch.setattr(installer, "_sync_directory", interrupted)
    for _ in range(2):
        with pytest.raises(OSError, match="runtime directory barrier failure"):
            installer.operator_activation(str(target), digest)
        assert pointer.exists() == existing
        assert {
            p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
        } == before
    assert calls == ([version] if barrier == "version" else [version, version.parent]) * 2
    monkeypatch.setattr(installer, "_sync_directory", original)
    assert installer.operator_activation(str(target), digest)["execution_authorized"] is False
    assert installer.operator_activation(str(target), digest)["execution_authorized"] is False
    for name, content in before.items():
        assert (target / name).read_bytes() == content


@pytest.mark.parametrize("asset", [*installer.FILES, "manifest.json"])
@pytest.mark.parametrize("action", ["activate", "update"])
def test_operator_runtime_file_sync_failure_retries_before_publication(
    request, monkeypatch, asset, action
):
    if action == "activate":
        _, target, expected = request.getfixturevalue("operator_bound")
        def invoke():
            return installer.operator_activation(str(target), expected)
    else:
        _, target, previous, expected = request.getfixturevalue("operator_update_pair")
        def invoke():
            return installer.operator_preflight_update(str(target), expected, previous)
    selected = target / "runtime" / expected / asset
    identity = (selected.stat().st_dev, selected.stat().st_ino)
    before = {p.relative_to(target): (p.read_bytes(), p.stat().st_ino)
              for p in target.rglob("*") if p.is_file()}
    original = os.fsync
    attempts = []

    def failed(fd):
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) == identity:
            attempts.append(identity)
            raise OSError("injected runtime file fsync failure")
        return original(fd)

    monkeypatch.setattr(os, "fsync", failed)
    for _ in range(2):
        with pytest.raises(OSError, match="runtime file fsync failure"):
            invoke()
        assert {p.relative_to(target): (p.read_bytes(), p.stat().st_ino)
                for p in target.rglob("*") if p.is_file()} == before
    assert attempts == [identity, identity]
    monkeypatch.setattr(os, "fsync", original)
    invoke()
    invoke()
    assert (selected.stat().st_dev, selected.stat().st_ino) == identity


def test_operator_partial_launcher_file_sync_retries_same_inode(operator_bound, monkeypatch):
    _, target, expected = operator_bound
    launcher = target / "bin/cadence-operator-runner"
    pointer = target / "active-operator-runner.json"
    original = os.fsync
    failed_inodes = []

    def failed(fd):
        info = os.fstat(fd)
        if launcher.exists() and (info.st_dev, info.st_ino) == (
                launcher.stat().st_dev, launcher.stat().st_ino):
            failed_inodes.append(info.st_ino)
            raise OSError("injected launcher file fsync failure")
        return original(fd)

    monkeypatch.setattr(os, "fsync", failed)
    for _ in range(3):
        with pytest.raises(OSError, match="launcher file fsync failure"):
            installer.operator_activation(str(target), expected)
        assert not pointer.exists()
        assert launcher.read_bytes() == (target / "runtime" / expected / "launcher.py").read_bytes()
    assert len(failed_inodes) == 3 and len(set(failed_inodes)) == 1
    monkeypatch.setattr(os, "fsync", original)
    installer.operator_activation(str(target), expected)
    installer.operator_activation(str(target), expected)
    assert launcher.stat().st_ino == failed_inodes[0]


@pytest.mark.parametrize("drift", ["replace", "content", "metadata"])
def test_operator_file_sync_revalidates_held_and_named_bytes(operator_bound, monkeypatch, drift):
    _, target, expected = operator_bound
    selected = target / "runtime" / expected / "runner.py"
    original = os.fsync
    identity = (selected.stat().st_dev, selected.stat().st_ino)
    original_content = selected.read_bytes()

    def changed(fd):
        original(fd)
        info = os.fstat(fd)
        if (info.st_dev, info.st_ino) != identity:
            return
        if drift == "replace":
            retained = selected.with_name("retained-runner.py")
            selected.rename(retained)
            selected.write_bytes(original_content)
        elif drift == "content":
            selected.write_bytes(b"x" * len(original_content))
        else:
            selected.chmod(0o700)

    if drift in ("metadata", "replace") and os.name == "nt":
        pytest.skip("POSIX executable metadata or open-file replacement")
    monkeypatch.setattr(os, "fsync", changed)
    with pytest.raises(ValueError, match="operator_file_durability_drift"):
        installer.operator_activation(str(target), expected)
    assert not (target / "active-operator-runner.json").exists()
    assert not (target / "bin/cadence-operator-runner").exists()


def test_operator_runtime_revalidated_after_last_namespace_barrier(operator_bound, monkeypatch):
    _, target, digest = operator_bound
    version = target / "runtime" / digest
    original = installer._sync_directory
    preserved = (version / "launcher.py").read_bytes()
    replacement = b"synthetic replaced runtime during directory sync; never executed"

    def changed(path):
        original(path)
        if Path(path) == version.parent:
            (version / "launcher.py").write_bytes(replacement)

    monkeypatch.setattr(installer, "_sync_directory", changed)
    with pytest.raises(ValueError):
        installer.operator_activation(str(target), digest)
    assert not (target / "active-operator-runner.json").exists()
    assert not (target / "bin/cadence-operator-runner").exists()
    assert (version / "launcher.py").read_bytes() == replacement
    assert preserved != replacement


@pytest.mark.parametrize("phase", ["initial", "partial", "complete"])
@pytest.mark.parametrize("barrier", ["version", "runtime"])
def test_operator_update_runtime_barrier_preserves_all_states_and_retries(
    operator_update_pair, monkeypatch, phase, barrier
):
    _, target, previous, expected = operator_update_pair
    replace = installer._replace_operator_file
    if phase == "partial":
        def interrupted(source, destination):
            if destination.endswith("active-operator-runner.json"):
                raise OSError("synthetic interrupted pointer publication")
            return replace(source, destination)
        monkeypatch.setattr(installer, "_replace_operator_file", interrupted)
        with pytest.raises(OSError, match="interrupted pointer"):
            installer.operator_preflight_update(str(target), expected, previous)
        monkeypatch.setattr(installer, "_replace_operator_file", replace)
    elif phase == "complete":
        installer.operator_preflight_update(str(target), expected, previous)
    before = {
        p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
        for p in target.rglob("*") if p.is_file()
    }
    version = target / "runtime" / expected
    fail_path = version if barrier == "version" else version.parent
    sync, calls = installer._sync_directory, []

    def interrupted_sync(path):
        calls.append(Path(path))
        if Path(path) == fail_path:
            raise OSError("synthetic next-runtime barrier failure")
        sync(path)

    monkeypatch.setattr(installer, "_sync_directory", interrupted_sync)
    for _ in range(2):
        with pytest.raises(OSError, match="next-runtime barrier"):
            installer.operator_preflight_update(str(target), expected, previous)
        assert {
            p.relative_to(target): (p.read_bytes(), p.stat().st_dev, p.stat().st_ino)
            for p in target.rglob("*") if p.is_file()
        } == before
    assert calls == ([version] if barrier == "version" else [version, version.parent]) * 2
    monkeypatch.setattr(installer, "_sync_directory", sync)
    installer.operator_preflight_update(str(target), expected, previous)
    completed = {p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()}
    installer.operator_preflight_update(str(target), expected, previous)
    assert {
        p.relative_to(target): p.read_bytes() for p in target.rglob("*") if p.is_file()
    } == completed


def test_operator_update_rechecks_next_runtime_after_directory_sync(
    operator_update_pair, monkeypatch
):
    _, target, previous, expected = operator_update_pair
    version = target / "runtime" / expected
    pointer = (target / "active-operator-runner.json").read_bytes()
    launcher = (target / "bin/cadence-operator-runner").read_bytes()
    sync = installer._sync_directory

    def replaced(path):
        sync(path)
        if Path(path) == version.parent:
            (version / "launcher.py").write_bytes(b"unreviewed bytes; never executed")

    monkeypatch.setattr(installer, "_sync_directory", replaced)
    with pytest.raises(ValueError):
        installer.operator_preflight_update(str(target), expected, previous)
    assert (target / "active-operator-runner.json").read_bytes() == pointer
    assert (target / "bin/cadence-operator-runner").read_bytes() == launcher
    assert not (target / "operator-activation-history").exists()


@pytest.fixture
def operator_preflight_pair(operator_update_pair, monkeypatch):
    # Content-only activation fixtures disable flock. These tests exercise the
    # actual existing-domain read lock and the updater's real exclusive lock.
    _, target, _, _ = operator_update_pair
    lock = target / "run.lock"
    lock.write_bytes(b"")
    lock.chmod(0o600)
    monkeypatch.setattr(installer, "_operator_lock", REAL_OPERATOR_LOCK)
    return operator_update_pair


@pytest.mark.skipif(os.name != "posix", reason="actual POSIX launcher lifetime flock")
def test_operator_preflight_locks_before_compiling_and_holds_through_child(
    operator_preflight_pair, monkeypatch
):
    from cadence_mcp_bridge import _operator_preflight_entry as entry
    from cadence_mcp_bridge import _runner_launcher as launcher_module

    _, target, previous, expected = operator_preflight_pair
    installer.operator_preflight_update(str(target), expected, previous)
    source = (target / "bin/cadence-operator-runner").read_bytes()
    calls = []

    def child(args, **kwargs):
        calls.append(args)
        assert args[:4] == ["/usr/bin/python", "-E", "-s", "-B"]
        with pytest.raises(ValueError, match="operator_domain_busy"):
            installer.operator_preflight_update(str(target), expected, previous)
        return 0

    monkeypatch.setattr(launcher_module.subprocess, "call", child)
    assert entry.run(str(target), expected, hashlib.sha256(source).hexdigest(), "a" * 32) == 0
    assert len(calls) == 1
    # The lifetime shared lock is released only after the bound child completes.
    installer.operator_preflight_update(str(target), expected, previous)


@pytest.mark.skipif(os.name != "posix", reason="actual POSIX launcher loaded-byte binding")
def test_operator_preflight_update_before_lock_loads_only_authenticated_next_bytes(
    operator_preflight_pair, monkeypatch
):
    from cadence_mcp_bridge import _operator_preflight_entry as entry
    from cadence_mcp_bridge import _runner_launcher as launcher_module

    _, target, previous, expected = operator_preflight_pair
    trusted = (target / "runtime" / expected / "launcher.py").read_bytes()
    original, replaced, calls = entry.os.open, False, []

    def opened(path, *args, **kwargs):
        nonlocal replaced
        fd = original(path, *args, **kwargs)
        if path == str(target / "run.lock") and not replaced:
            replaced = True
            installer.operator_preflight_update(str(target), expected, previous)
        return fd

    monkeypatch.setattr(entry.os, "open", opened)
    monkeypatch.setattr(
        launcher_module.subprocess, "call", lambda args, **kw: calls.append(args) or 0
    )
    assert entry.run(str(target), expected, hashlib.sha256(trusted).hexdigest(), "b" * 32) == 0
    assert replaced and len(calls) == 1
    assert calls[0][:4] == ["/usr/bin/python", "-E", "-s", "-B"]


@pytest.mark.skipif(os.name != "posix", reason="actual POSIX launcher package binding")
def test_operator_preflight_rejects_other_loaded_implementation_without_child(
    operator_preflight_pair, monkeypatch
):
    from cadence_mcp_bridge import _operator_preflight_entry as entry
    from cadence_mcp_bridge import _runner_launcher as launcher_module

    _, target, previous, expected = operator_preflight_pair
    trusted = (target / "runtime" / expected / "launcher.py").read_bytes()
    monkeypatch.setattr(
        launcher_module.subprocess, "call", lambda *a, **kw: pytest.fail("no child")
    )
    with pytest.raises(ValueError, match="preflight_launcher_binding"):
        entry.run(str(target), expected, hashlib.sha256(trusted).hexdigest(), "c" * 32)
    observed = json.loads((target / "active-operator-runner.json").read_bytes())
    assert observed["manifest_sha256"] == previous


@pytest.mark.parametrize("name", ["hashlib", "json", "os", "stat"])
def test_operator_bound_preflight_entry_scrubs_cwd_before_import(tmp_path, name):
    import subprocess
    import sys
    from importlib.resources import files

    marker = tmp_path / "unreviewed-preflight-code"
    (tmp_path / (name + ".py")).write_text(
        "open(" + ascii(str(marker)) + ", 'w').write('executed')\n", encoding="utf-8",
    )
    source = files("cadence_mcp_bridge").joinpath("_operator_preflight_entry.py").read_text(
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-E", "-s", "-B", "-c", source], cwd=tmp_path,
        input=b"", capture_output=True, check=False, timeout=15,
    )
    assert result.returncode == 1 and not result.stdout
    assert result.stderr.splitlines() == [b"OPERATOR_PREFLIGHT_BINDING_REJECTED"]
    assert not marker.exists()


@pytest.mark.skipif(os.name != "posix", reason="actual POSIX lifetime named-lock replacement")
@pytest.mark.parametrize("action", ["activate", "deactivate", "update"])
@pytest.mark.parametrize("drift", ["lock", "root"])
@pytest.mark.parametrize("moment", ["acquired", "publication"])
def test_operator_mutation_rejects_detached_lifetime_namespace(
    request, monkeypatch, action, drift, moment
):
    import fcntl
    import shutil

    if action == "update":
        _, target, previous, expected = request.getfixturevalue("operator_update_pair")
    else:
        _, target, expected = request.getfixturevalue("operator_bound")
        previous = None
        if action == "deactivate":
            installer.operator_activation(str(target), expected)
    lock = target / "run.lock"
    lock.write_bytes(b"")
    lock.chmod(0o600)
    moved = target.with_name(target.name + "-detached")
    changed = []

    def detach():
        if changed:
            return
        changed.append(True)
        if drift == "lock":
            lock.rename(target / "run.lock.detached")
            lock.write_bytes(b"")
            lock.chmod(0o600)
        else:
            target.rename(moved)
            shutil.copytree(moved, target)
        # The replacement is independently lockable while the old fd is held.
        other = os.open(lock, os.O_RDWR)
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(other)

    def acquire(path):
        fd = REAL_OPERATOR_LOCK(path)
        if moment == "acquired":
            detach()
        return fd

    monkeypatch.setattr(installer, "_operator_lock", acquire)
    sync = installer._sync_directory

    def synchronized(path):
        sync(path)
        if moment != "publication" or Path(path) != target:
            return
        pointer = target / "active-operator-runner.json"
        done = (target / "operator-runner-revoked.json").exists() if action == "deactivate" else (
            pointer.exists() and json.loads(pointer.read_bytes())["manifest_sha256"] == expected
        )
        if done:
            detach()

    monkeypatch.setattr(installer, "_sync_directory", synchronized)
    with pytest.raises(ValueError, match="operator_lock_drift"):
        if action == "activate":
            installer.operator_activation(str(target), expected)
        elif action == "deactivate":
            installer.operator_deactivate(str(target), expected)
        else:
            installer.operator_preflight_update(str(target), expected, previous)
    assert changed == [True]
    if moment == "acquired":
        if action == "activate":
            assert not (target / "active-operator-runner.json").exists()
            assert not (target / "bin/cadence-operator-runner").exists()
        elif action == "deactivate":
            assert not (target / "operator-runner-revoked.json").exists()
        else:
            assert json.loads((target / "active-operator-runner.json").read_bytes())[
                "manifest_sha256"
            ] == previous
            assert not (target / "operator-activation-history").exists()
    if action == "update":
        history = target / "operator-activation-history"
        assert not history.exists() or not list(history.glob("*.complete.json"))
    if drift == "root":
        assert moved.is_dir() and (moved / "run.lock").read_bytes() == b""
    else:
        assert (target / "run.lock.detached").read_bytes() == b""


@pytest.mark.skipif(os.name != "posix", reason="actual POSIX bounded lock content")
def test_operator_lifetime_guard_accepts_lock_timestamps_but_denies_content(tmp_path):
    root = tmp_path / "operator"
    root.mkdir(mode=0o700)
    lock = root / "run.lock"
    lock.write_bytes(b"same")
    lock.chmod(0o600)
    fd = REAL_OPERATOR_LOCK(str(root))
    try:
        os.utime(lock, (1, 2))
        installer._operator_guard(str(root), fd)
        lock.write_bytes(b"drft")
        with pytest.raises(ValueError, match="operator_lock_drift"):
            installer._operator_guard(str(root), fd)
    finally:
        os.close(fd)
