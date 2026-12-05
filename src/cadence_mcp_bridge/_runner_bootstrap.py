"""Fixed runner content installer; standalone Python 2.6-compatible stdlib asset."""

# mypy: ignore-errors
import hashlib
import json
import os
import stat
import sys

LEGACY_FILES = ("profile.json", "probe.py", "runner.py", "launcher.py")
FILES = LEGACY_FILES + ("reservations.py",)
LIMIT = 262144
# Independent reviewed package pins; operator manifests authenticate configuration
# and inventory, never confer authority on caller-supplied executable bytes.
REVIEWED_OPERATOR_SHA256 = {
    "probe.py": "5db6297d16bfd4d60471983aa084702697c00cc0f41d8c9c908249e3925d15e2",
    "runner.py": "aa3e40fdbce271940545bc7cd62883cb454d7c6712d229c9aa991434237bf9db",
    "launcher.py": "1fc18429942ad801b4c379f7c7f03be003067eedd518b3b26f6ed46c68a8672f",
    "reservations.py": "7262380c6e7dde4557769507cfa535034e2bc7756727c6d10a3dd0dedfbb96a7",
}
# Still used by exact retained activation and same-asset preflight updates.
REVIEWED_RETAINED_RESERVATIONS_SHA256 = (
    "959712af7bacb06fac9dda204fe4ab9db3a8e51c8e51743805eb5f7d61e5b372"
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def closed(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate_field")
            result[key] = value
        return result

    if len(data) > LIMIT:
        raise ValueError("input_limit")
    # Python2.6 has no object_pairs_hook; generated manifests use exact canonical bytes.
    try:
        value = json.loads(data.decode("ascii"), object_pairs_hook=pairs)
    except TypeError:
        value = json.loads(data.decode("ascii"))
    if canonical(value) != data:
        raise ValueError("noncanonical_document")
    return value


def regular(path):
    if os.path.realpath(path) != os.path.abspath(path):
        raise ValueError("linked_path")
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("unsafe_file")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 18):
        raise ValueError("unsafe_owner_or_mode")
    stream = open(path, "rb")
    try:
        before = os.fstat(stream.fileno())
        if (before.st_dev, before.st_ino) != (info.st_dev, info.st_ino):
            raise ValueError("file_open_drift")
        data = stream.read(LIMIT + 1)
        after = os.lstat(path)
        if len(data) > LIMIT or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            raise ValueError("file_drift_or_size")
        return data
    finally:
        stream.close()


def directory(path):
    path = os.path.abspath(path)
    if os.path.realpath(path) != path or not os.path.isdir(path):
        raise ValueError("unsafe_directory")
    info = os.stat(path)
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 18):
        raise ValueError("unsafe_directory_owner_or_mode")
    return path


def validate(bundle, expected):
    directory(bundle)
    raw = regular(os.path.join(bundle, "manifest.json"))
    if digest(raw) != expected or len(expected) != 64:
        raise ValueError("plan_hash_mismatch")
    manifest = closed(raw)
    if set(manifest) != set(("schema_version", "files", "environment_id", "profile_sha256")):
        raise ValueError("manifest_shape")
    if manifest["schema_version"] not in (1, 2) or type(manifest["schema_version"]) is not int:
        raise ValueError("manifest_version")
    members = LEGACY_FILES if manifest["schema_version"] == 1 else FILES
    if set(manifest["files"]) != set(members) or set(os.listdir(bundle)) != set(
        members + ("manifest.json",)
    ):
        raise ValueError("bundle_inventory")
    contents = {}
    for name in members:
        value = regular(os.path.join(bundle, name))
        entry = manifest["files"][name]
        if set(entry) != set(("sha256", "bytes")) or entry != {
            "sha256": digest(value),
            "bytes": len(value),
        }:
            raise ValueError("asset_drift")
        contents[name] = value
    if digest(contents["profile.json"]) != manifest["profile_sha256"]:
        raise ValueError("profile_drift")
    return manifest, contents, raw


def _check_guard(guard):
    if guard is not None:
        guard()


def exclusive(path, content, mode=384, guard=None):
    _check_guard(guard)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    stream = os.fdopen(descriptor, "wb")
    try:
        _check_guard(guard)
        stream.write(content)
        stream.flush()
        _check_guard(guard)
        os.fsync(stream.fileno())
    finally:
        stream.close()
    _check_guard(guard)


def target_binding(manifest, contents, target):
    profile = json.loads(contents["profile.json"].decode("utf-8"))
    if (
        not isinstance(profile, dict)
        or profile.get("environment_id") != manifest["environment_id"]
        or not isinstance(profile.get("paths"), dict)
        or profile["paths"].get("managed_root") != target
    ):
        raise ValueError("installation_target_binding")


def install(bundle, target, expected):
    # Native installation always binds to the hash-verified operator managed root.
    manifest, contents, raw = validate(bundle, expected)
    target_binding(manifest, contents, os.path.abspath(target))
    return _install_content(bundle, target, expected, False)


def stage_windows(bundle, target, expected):
    # Windows cannot host this Linux runner. This is explicit local content staging,
    # never exposed by the standalone command and never usable on a Linux target.
    if os.name != "nt":
        raise ValueError("windows_local_staging_only")
    result = _install_content(bundle, target, expected, True)
    result["installation_scope"] = "WINDOWS_LOCAL_CONTENT_STAGING_ONLY"
    result["native_installation_verified"] = False
    return result


def _install_content(bundle, target, expected, staging):
    manifest, contents, raw = validate(bundle, expected)
    target = directory(target)
    if staging:
        if os.name != "nt":
            raise ValueError("windows_local_staging_only")
    else:
        target_binding(manifest, contents, target)
    versions = os.path.join(target, "runtime")
    if not os.path.exists(versions):
        os.mkdir(versions, 448)
    directory(versions)
    version = os.path.join(versions, expected)
    if os.path.exists(version):
        validate(version, expected)
        return {
            "status": "EXISTING_EXACT_INSTALL",
            "manifest_sha256": expected,
            "execution_authorized": False,
        }
    os.mkdir(version, 448)
    # A crash leaves a visible incomplete exclusive directory. It is never overwritten/deleted.
    for name in manifest["files"]:
        exclusive(os.path.join(version, name), contents[name])
    exclusive(os.path.join(version, "manifest.json"), raw)
    validate(version, expected)
    return {
        "status": "INSTALL_CONTENT_VERIFIED",
        "manifest_sha256": expected,
        "execution_authorized": False,
    }


def activation(target, expected, previous):
    target = directory(target)
    version = os.path.join(target, "runtime", expected)
    manifest, contents, raw = validate(version, expected)
    target_binding(manifest, contents, target)
    state = os.path.join(target, "active-runner.json")
    if os.path.exists(os.path.join(target, "execution.lock")):
        raise ValueError("active_or_unresolved_jobs")
    current = None
    if os.path.exists(state):
        current = closed(regular(state))
    if current != previous:
        raise ValueError("activation_previous_mismatch")
    # Initial activation is exclusive. Updates append a reviewed immutable record;
    # replacing an active pointer is deliberately unavailable until lifecycle lock provisioning.
    if current is not None:
        raise ValueError("update_requires_lifecycle_gate")
    binary = os.path.join(target, "bin")
    if not os.path.exists(binary):
        os.mkdir(binary, 448)
    directory(binary)
    launcher = regular(os.path.join(version, "launcher.py"))
    exclusive(os.path.join(binary, "cadence-runner"), launcher, 448)
    value = {"schema_version": 1, "manifest_sha256": expected}
    exclusive(state, canonical(value))
    return {
        "status": "ACTIVATION_RECORDED_NOT_QUALIFIED",
        "manifest_sha256": expected,
        "execution_authorized": False,
    }


def deactivate(target, expected):
    target = directory(target)
    version = os.path.join(target, "runtime", expected)
    manifest, contents, raw = validate(version, expected)
    target_binding(manifest, contents, target)
    active = closed(regular(os.path.join(target, "active-runner.json")))
    if active != {"schema_version": 1, "manifest_sha256": expected}:
        raise ValueError("activation_previous_mismatch")
    exclusive(os.path.join(target, "runner-revoked.json"), canonical(active))
    return {"status": "DEACTIVATED_HISTORY_RETAINED", "execution_authorized": False}


class _OperatorLock(int):
    """An integer descriptor with its acquisition namespace retained."""


def _operator_lock_fingerprint(fd):
    fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_gid", "st_nlink", "st_size")
    before = os.fstat(fd)
    if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or
            before.st_uid != os.getuid() or before.st_mode & 18 or before.st_size > 4096):
        raise ValueError("operator_lock_drift")
    offset = os.lseek(fd, 0, os.SEEK_CUR)
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        raw = os.read(fd, 4097)
    finally:
        os.lseek(fd, offset, os.SEEK_SET)
    value = tuple(getattr(before, key) for key in fields)
    if len(raw) != before.st_size or value != tuple(getattr(os.fstat(fd), key) for key in fields):
        raise ValueError("operator_lock_drift")
    # Existing shell contenders truncate empty locks before flock. Timestamps
    # are not identity; actual bounded content and namespace remain bound.
    return value, digest(raw)


def _operator_guard(target, fd):
    if fd is None:
        return  # Content-only host fixtures are not native qualification.
    if not isinstance(fd, _OperatorLock) or fd.target != target:
        raise ValueError("operator_lock_drift")
    fields = ("st_dev", "st_ino", "st_mode", "st_uid", "st_gid")
    for path, expected in fd.ancestors:
        if tuple(getattr(os.lstat(path), key) for key in fields) != expected:
            raise ValueError("operator_lock_drift")
    if _operator_lock_fingerprint(fd) != fd.fingerprint:
        raise ValueError("operator_lock_drift")
    named = os.open(os.path.join(target, "run.lock"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if _operator_lock_fingerprint(named) != fd.fingerprint:
            raise ValueError("operator_lock_drift")
    finally:
        os.close(named)
    for path, expected in fd.ancestors:
        if tuple(getattr(os.lstat(path), key) for key in fields) != expected:
            raise ValueError("operator_lock_drift")
    if _operator_lock_fingerprint(fd) != fd.fingerprint:
        raise ValueError("operator_lock_drift")


def _operator_lock(target):
    # Existing-domain provisioning is separate. Never create a substitute lock.
    if os.name == "nt":
        return None  # Disposable local staging tests only.
    import fcntl

    current, ancestors = target, []
    while True:
        info = os.lstat(current)
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in (0, os.getuid())
            or info.st_mode & 18
        ):
            raise ValueError("operator_ancestor_permissions")
        ancestors.append((current, tuple(getattr(info, key) for key in (
            "st_dev", "st_ino", "st_mode", "st_uid", "st_gid"))))
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    path = os.path.join(target, "run.lock")
    info = os.lstat(path)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.getuid()
        or info.st_mode & 18
    ):
        raise ValueError("operator_lock_permissions")
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    held = os.fstat(fd)
    if (info.st_dev, info.st_ino) != (held.st_dev, held.st_ino):
        os.close(fd)
        raise ValueError("operator_lock_drift")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        os.close(fd)
        raise ValueError("operator_domain_busy")
    try:
        after = os.lstat(path)
        if (
            not stat.S_ISREG(after.st_mode)
            or after.st_nlink != 1
            or after.st_uid != os.getuid()
            or after.st_mode & 18
            or (after.st_dev, after.st_ino) != (held.st_dev, held.st_ino)
        ):
            raise ValueError("operator_lock_drift")
    except Exception:
        os.close(fd)
        raise ValueError("operator_lock_drift")
    result = _OperatorLock(fd)
    result.target, result.ancestors = target, ancestors
    try:
        result.fingerprint = _operator_lock_fingerprint(fd)
        _operator_guard(target, result)
    except Exception:
        os.close(fd)
        raise
    return result


def _operator_state(path):
    value = closed(regular(path))
    if (
        not isinstance(value, dict)
        or set(value) != set(("schema_version", "manifest_sha256"))
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or (os.name != "nt" and os.stat(path).st_mode & 63)
    ):
        raise ValueError("operator_state_shape_or_permissions")
    return value


def reviewed_operator_assets(contents, action):
    for name, expected in REVIEWED_OPERATOR_SHA256.items():
        actual = digest(contents[name].replace(b"\r\n", b"\n"))
        if actual == expected:
            continue
        if name == "reservations.py" and actual in (
            REVIEWED_RETAINED_RESERVATIONS_SHA256,
            "1d19e766bca5a62ce0e0063fc9bcb87e985dc876f8f0a2b173eca64346eff187",
            "a0f12c64c221607b829cfb15ceb6cacaeb6895cb35eb63271bc1f8973da083de",
            "07d6c5383beca4cf6d477c92212dada163adf27656eeebb0f3855c871c730bf4",
            "6e623682ab0c416dc6bc9b5eaf37e152e78781933de038c63d6f6bc19b4c158d",
            "a1f81b11ab37d87a019b356bf752415c12ee8c8c18868635c404d7709ed8481a",
            "ff190692428e48ca9cfde4a341dd6756255b535b28724d1ec3b73788c786c25c",
            "e071f08abae1cebd5dfa2767a729043e63c99b66d43e37f405389f221b3e94d9",
            "63d0c91371fd57283807a428424b0ce4c80d5a59687890fd1beeddedac7e2215",
            "92a6efe13a4a3bbbd2b020c1171aae16c779ddc5c0c1387207492d9e000e4ac4",
            "2233871c00f0764e1608727d998afabeb1c7d4c27779f4a7898a6ba2b1e141f7",
            "e89ae74b9cbb01b326004ca15ed5799f031ede23fc886092aa9d045696e8615e",
            "1d216cc6dd73ae540b2ff134e9343b66b0fd06868cda9999dbbefbfb5126f69f",
            "5c7fffff5090a98baee1d8891379dfea39fc73f960fcea9fbca81e37b1ad7f32",
        ):
            continue
        raise ValueError("operator_" + action + "_" + name.split(".")[0] + "_not_reviewed")


def _file_metadata(info):
    # Reads may update atime; all identity, permission and content metadata stay bound.
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime,
            # Python3.12 Windows stat/fstat disagree on ctime semantics. Named
            # ctime is checked separately; native POSIX binds held ctime too.
            info.st_ctime if os.name != "nt" else None)


def _sync_exact_file(path, data, guard=None, mode=None):
    _check_guard(guard)
    if regular(path) != data:
        raise ValueError("operator_file_durability_drift")
    named = os.lstat(path)
    if mode is not None and os.name != "nt" and stat.S_IMODE(named.st_mode) != mode:
        raise ValueError("operator_file_durability_drift")
    # Windows _commit requires a writable descriptor; no bytes are written.
    flags = os.O_RDWR if os.name == "nt" else os.O_RDONLY
    fd = os.open(path, flags | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) |
                 getattr(os, "O_NONBLOCK", 0))
    try:
        held = os.fstat(fd)
        fingerprint = _file_metadata(named)
        if (not stat.S_ISREG(held.st_mode) or held.st_nlink != 1 or
                (os.name != "nt" and (held.st_uid != os.getuid() or held.st_mode & 18)) or
                fingerprint != _file_metadata(held) or os.read(fd, LIMIT + 1) != data):
            raise ValueError("operator_file_durability_drift")
        after = os.lstat(path)
        if fingerprint != _file_metadata(os.fstat(fd)) or fingerprint != _file_metadata(
                after) or named.st_ctime != after.st_ctime:
            raise ValueError("operator_file_durability_drift")
        _check_guard(guard)
        os.fsync(fd)
        os.lseek(fd, 0, os.SEEK_SET)
        if os.read(fd, LIMIT + 1) != data:
            raise ValueError("operator_file_durability_drift")
        _check_guard(guard)
        after = os.lstat(path)
        if fingerprint != _file_metadata(os.fstat(fd)) or fingerprint != _file_metadata(
                after) or named.st_ctime != after.st_ctime or (
                os.path.realpath(path) != os.path.abspath(path)):
            raise ValueError("operator_file_durability_drift")
    finally:
        os.close(fd)


def _durable_operator_runtime(version, expected, raw, contents, target, guard=None):
    # Repeat for initial, partial and completed retries before any publication.
    # Cached complete bytes may follow a failed file fsync. Repeat each file
    # barrier before directory barriers, without replacing retained inodes.
    _check_guard(guard)
    for name in sorted(contents):
        _sync_exact_file(os.path.join(version, name), contents[name], guard)
    _sync_exact_file(os.path.join(version, "manifest.json"), raw, guard)
    _sync_directory(version)
    _check_guard(guard)
    _sync_directory(os.path.dirname(version))
    _check_guard(guard)
    checked_manifest, checked_contents, checked_raw = validate(version, expected)
    if checked_raw != raw or checked_contents != contents:
        raise ValueError("operator_runtime_durability_drift")
    target_binding(checked_manifest, checked_contents, target)
    _check_guard(guard)


def operator_activation(target, expected):
    target = directory(target)
    fd = _operator_lock(target)
    try:
        def guard():
            _operator_guard(target, fd)
        version = os.path.join(target, "runtime", expected)
        manifest, contents, raw = validate(version, expected)
        target_binding(manifest, contents, target)
        if manifest["schema_version"] != 2:
            raise ValueError("operator_manifest_version")
        reviewed_operator_assets(contents, "activation")
        _durable_operator_runtime(version, expected, raw, contents, target, guard)
        guard()
        if os.path.lexists(os.path.join(target, "execution.lock")):
            raise ValueError("active_or_unresolved_jobs")
        if os.path.lexists(os.path.join(target, "operator-runner-revoked.json")):
            raise ValueError("operator_runner_revoked")
        state = os.path.join(target, "active-operator-runner.json")
        value = {"schema_version": 1, "manifest_sha256": expected}
        if os.path.lexists(state) and _operator_state(state) != value:
            raise ValueError("update_requires_lifecycle_gate")
        binary = os.path.join(target, "bin")
        if not os.path.exists(binary):
            guard()
            os.mkdir(binary, 448)
        directory(binary)
        path = os.path.join(binary, "cadence-operator-runner")
        launcher = contents["launcher.py"]
        # Exact partial initial activation is resumable; unrelated bytes stay untouched.
        if os.path.lexists(path):
            if regular(path) != launcher or (
                os.name != "nt" and stat.S_IMODE(os.stat(path).st_mode) != 448
            ):
                raise ValueError("operator_launcher_collision")
            _sync_exact_file(path, launcher, guard, 448)
        else:
            guard()
            exclusive(path, launcher, 448, guard)
        guard()
        # Persist the launcher entry before publishing an active pointer. Repeat
        # the barrier for an exact launcher/pointer left by an interrupted run.
        _sync_directory(binary)
        existed = os.path.lexists(state)
        if not existed:
            guard()
            _publish_operator_state(state, value, guard)
        _sync_directory(target)
        guard()
        return {
            "status": "EXISTING_EXACT_OPERATOR_ACTIVATION"
            if existed
            else "OPERATOR_ACTIVATION_RECORDED_NOT_QUALIFIED",
            "manifest_sha256": expected,
            "execution_authorized": False,
        }
    finally:
        if fd is not None:
            os.close(fd)


def operator_deactivate(target, expected):
    target = directory(target)
    fd = _operator_lock(target)
    try:
        def guard():
            _operator_guard(target, fd)

        manifest, contents, raw = validate(os.path.join(target, "runtime", expected), expected)
        target_binding(manifest, contents, target)
        active = _operator_state(os.path.join(target, "active-operator-runner.json"))
        if active != {"schema_version": 1, "manifest_sha256": expected}:
            raise ValueError("activation_previous_mismatch")
        revoked = os.path.join(target, "operator-runner-revoked.json")
        if os.path.lexists(revoked):
            if _operator_state(revoked) != active:
                raise ValueError("operator_revocation_drift")
        else:
            _operator_guard(target, fd)
            _publish_operator_state(revoked, active, guard)
        # A durable file alone does not persist its new directory entry. Repeat
        # this barrier for an exact marker left by an interrupted deactivation.
        _sync_directory(target)
        _operator_guard(target, fd)
        return {"status": "OPERATOR_DEACTIVATED_HISTORY_RETAINED", "execution_authorized": False}
    finally:
        if fd is not None:
            os.close(fd)


def _sync_directory(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _publish_operator_state(path, value, guard=None):
    # Only fixed pointer/revocation records, under the existing lifetime flock.
    # Failed private candidates remain evidence; never parse a truncated final file.
    _check_guard(guard)
    raw = canonical(value)
    if len(raw) > 8192:
        raise ValueError("operator_state_size")
    parent = directory(os.path.dirname(path))
    if os.path.lexists(path):
        if _operator_state(path) != value:
            raise ValueError("operator_state_publish_conflict")
        _check_guard(guard)
        return
    name = ".operator-state-" + digest(os.urandom(32))
    candidate = os.path.join(parent, name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if os.name != "nt":
        flags |= os.O_NOFOLLOW
    _check_guard(guard)
    fd = os.open(candidate, flags, 384)
    try:
        offset = 0
        while offset < len(raw):
            _check_guard(guard)
            wrote = os.write(fd, raw[offset:])
            if wrote <= 0:
                raise ValueError("operator_state_short_write")
            offset += wrote
        _check_guard(guard)
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync_directory(parent)
    if regular(candidate) != raw or os.path.lexists(path):
        raise ValueError("operator_state_publish_conflict")
    _check_guard(guard)
    os.rename(candidate, path)
    _sync_directory(parent)
    _check_guard(guard)


def _retain_exact(path, data, mode=384, guard=None):
    _check_guard(guard)
    if os.path.lexists(path):
        if regular(path) != data:
            raise ValueError("operator_update_history_drift")
        # Full bytes can remain after a failed file fsync too. Pin and resync
        # that exact existing inode before its directory durability barrier.
        try:
            _sync_exact_file(path, data, guard, mode)
        except ValueError:
            raise ValueError("operator_update_history_drift")
    else:
        exclusive(path, data, mode, guard)
    # Exact entries can survive a failed directory fsync; recovery repeats it.
    _check_guard(guard)
    _sync_directory(os.path.dirname(path))
    _check_guard(guard)


def _replace_operator_file(source, target):
    if os.name == "nt":
        os.replace(source, target)  # Modern Python disposable staging only.
    else:
        os.rename(source, target)


def operator_preflight_update(target, expected, previous):
    # This is ONLY a same-profile preflight-launcher update. Native worker upgrades
    # require a later lifecycle gate; equal arbitrary runner bytes do not suffice.
    target = directory(target)
    fd = _operator_lock(target)
    try:
        def guard():
            _operator_guard(target, fd)
        old, old_files, old_raw = validate(os.path.join(target, "runtime", previous), previous)
        new, new_files, new_raw = validate(os.path.join(target, "runtime", expected), expected)
        target_binding(old, old_files, target)
        target_binding(new, new_files, target)
        known_preflight = "aa3e40fdbce271940545bc7cd62883cb454d7c6712d229c9aa991434237bf9db"
        if (
            old["schema_version"] != 2
            or new["schema_version"] != 2
            or digest(old_files["runner.py"].replace(b"\r\n", b"\n")) != known_preflight
            or any(old_files[name] != new_files[name] for name in FILES if name != "launcher.py")
            or previous == expected
        ):
            raise ValueError("preflight_only_update_required")
        if os.path.lexists(os.path.join(target, "execution.lock")) or os.path.lexists(
            os.path.join(target, "operator-runner-revoked.json")
        ):
            raise ValueError("active_or_revoked_operator_runner")
        history = os.path.join(target, "operator-activation-history")
        reverse = digest((expected + "-" + previous).encode("ascii"))
        if any(os.path.lexists(os.path.join(history, reverse + suffix))
               for suffix in (".json", ".complete.json")):
            raise ValueError("operator_update_reverse_history")
        reviewed_operator_assets(new_files, "update")
        _durable_operator_runtime(
            os.path.join(target, "runtime", expected), expected, new_raw, new_files, target, guard)
        guard()
        before = {"schema_version": 1, "manifest_sha256": previous}
        after = {"schema_version": 1, "manifest_sha256": expected}
        state = os.path.join(target, "active-operator-runner.json")
        current = _operator_state(state)
        launcher = os.path.join(directory(os.path.join(target, "bin")), "cadence-operator-runner")
        actual = regular(launcher)
        if (
            current not in (before, after)
            or actual not in (old_files["launcher.py"], new_files["launcher.py"])
            or (os.name != "nt" and stat.S_IMODE(os.stat(launcher).st_mode) != 448)
        ):
            raise ValueError("operator_update_state_drift")
        if current == after and actual != new_files["launcher.py"]:
            raise ValueError("operator_update_state_drift")
        if not os.path.exists(history):
            guard()
            os.mkdir(history, 448)
        directory(history)
        _sync_directory(target)
        key = digest((previous + "-" + expected).encode("ascii"))
        record = {
            "schema_version": 1,
            "scope": "PREFLIGHT_ONLY_SAME_PROFILE",
            "previous": before,
            "next": after,
            "old_launcher_sha256": digest(old_files["launcher.py"]),
            "new_launcher_sha256": digest(new_files["launcher.py"]),
        }
        evidence = os.path.join(history, key + ".json")
        # A partial or complete pair is recoverable only with the preexisting exact
        # history. A substituted new pointer cannot create its own authorization.
        if (current == after or actual == new_files["launcher.py"]) and not os.path.lexists(
            evidence
        ):
            raise ValueError("operator_update_history_missing")
        guard()
        _retain_exact(evidence, canonical(record), guard=guard)
        guard()
        if actual != new_files["launcher.py"]:
            pending = os.path.join(target, "bin", "operator-launcher-update.pending")
            guard()
            _retain_exact(pending, new_files["launcher.py"], 448, guard)
            if os.name != "nt" and stat.S_IMODE(os.stat(pending).st_mode) != 448:
                raise ValueError("operator_update_pending_permissions")
            guard()
            _replace_operator_file(pending, launcher)
        # Repeat after an interrupted rename/fsync even when bytes already match.
        _sync_directory(os.path.dirname(launcher))
        guard()
        if current != after:
            pending = os.path.join(target, "operator-pointer-update.pending")
            _retain_exact(pending, canonical(after), guard=guard)
            guard()
            _replace_operator_file(pending, state)
        _sync_directory(target)
        guard()
        _retain_exact(os.path.join(history, key + ".complete.json"), canonical(record), guard=guard)
        guard()
        return {
            "status": "OPERATOR_PREFLIGHT_UPDATE_RECORDED",
            "manifest_sha256": expected,
            "previous_manifest_sha256": previous,
            "execution_authorized": False,
        }
    finally:
        if fd is not None:
            os.close(fd)


def main():
    if len(sys.argv) == 5 and sys.argv[1] == "install":
        result = install(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) == 4 and sys.argv[1] == "verify":
        validate(os.path.join(directory(sys.argv[2]), "runtime", sys.argv[3]), sys.argv[3])
        result = {"status": "INSTALL_CONTENT_VERIFIED", "execution_authorized": False}
    elif len(sys.argv) == 4 and sys.argv[1] == "activate":
        result = activation(sys.argv[2], sys.argv[3], None)
    elif len(sys.argv) == 5 and sys.argv[1] == "update-operator-preflight":
        result = operator_preflight_update(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) == 4 and sys.argv[1] == "activate-operator":
        result = operator_activation(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "deactivate-operator":
        result = operator_deactivate(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "deactivate":
        result = deactivate(sys.argv[2], sys.argv[3])
    else:
        raise ValueError("fixed_install_command_required")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.stderr.write(
            "RUNNER_INSTALL_REJECTED: verify plan, paths, owner, files and activation state\n"
        )
        sys.exit(1)
