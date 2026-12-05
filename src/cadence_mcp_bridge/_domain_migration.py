"""Fixed existing-ledger migration. Python2.6; no grant, fresh ledger or dispatch."""

# mypy: ignore-errors
import sys

if __name__ == "__main__":
    if not sys.flags.ignore_environment or not sys.flags.no_user_site:
        sys.stderr.write("OPERATOR_DOMAIN_MIGRATION_ISOLATED_PYTHON_REQUIRED\n")
        sys.exit(1)
    # The fixed shell launcher supplies -E -s BEFORE interpreter startup. This
    # guard only rejects unsupported direct invocation; it cannot stop a startup
    # hook that ran before this script. Drop scriptdir/empty entries before the
    # first filesystem-backed stdlib import; staging files are never import code.
    if sys.path:
        del sys.path[0]
    sys.path[:] = [entry for entry in sys.path if entry]
import os

if not __package__:
    _asset_directory = os.path.normcase(os.path.realpath(os.path.dirname(__file__)))
    sys.path[:] = [entry for entry in sys.path
                   if os.path.normcase(os.path.realpath(entry or os.curdir)) != _asset_directory]
import hashlib
import json
import stat

LIMIT = 262144
MEMBERS = ("domain-operator.sh", "migration.py", "reservations.py", "installer.py", "probe.py")
_VALIDATED_HELPERS = None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def digest(value):
    return hashlib.sha256(value).hexdigest()


def closed(data):
    if len(data) > LIMIT:
        raise ValueError("migration_input_limit")
    result = json.loads(data.decode("ascii"))
    if canonical(result) != data:
        raise ValueError("migration_canonical_document_required")
    return result


def helpers():
    if not __package__:
        if _VALIDATED_HELPERS is None:
            raise ValueError("migration_helpers_not_validated")
        return _VALIDATED_HELPERS
    from cadence_mcp_bridge import _shared_reservations as accounting
    from cadence_mcp_bridge import _runner_bootstrap as installer
    from cadence_mcp_bridge import _environment_probe as probe
    return accounting, installer, probe


def load_validated_helpers(values, directory):
    # Compile only bytes retained by ALL manifest checks, never import a filename
    # again or reuse a caller-poisoned sys.modules helper. Fixed private names.
    # Direct script invocation adds its directory to sys.path. Remove all aliases
    # before ANY imports so new same-UID bundle files cannot shadow stdlib helpers.
    bundle_path = os.path.normcase(os.path.realpath(directory))
    sys.path[:] = [entry for entry in sys.path
                   if os.path.normcase(os.path.realpath(entry or os.curdir)) != bundle_path]
    import types

    global _VALIDATED_HELPERS
    _VALIDATED_HELPERS = None
    modules = []
    for name in ("reservations.py", "installer.py", "probe.py"):
        module = types.ModuleType(name[:-3])
        module.__file__ = directory + "/" + name
        module.__package__ = ""
        eval(compile(values[name], module.__file__, "exec"), module.__dict__)
        modules.append(module)
    _VALIDATED_HELPERS = tuple(modules)


def validate_assets(expected):
    global _VALIDATED_HELPERS
    _VALIDATED_HELPERS = None
    # Verify ALL fixed source files before any helper import; no caller code/name.
    directory = os.path.dirname(os.path.abspath(__file__))
    if os.path.realpath(directory) != directory or len(expected) != 64:
        raise ValueError("migration_asset_location")
    info = os.stat(directory)
    if info.st_uid != os.getuid() or info.st_mode & 18:
        raise ValueError("migration_asset_directory_trust")
    ancestor = directory
    while True:
        observed = os.lstat(ancestor)
        if (
            not stat.S_ISDIR(observed.st_mode)
            or observed.st_uid not in (0, os.getuid())
            or observed.st_mode & 18
        ):
            raise ValueError("migration_asset_ancestor_trust")
        parent = os.path.dirname(ancestor)
        if parent == ancestor:
            break
        ancestor = parent
    values = {}
    for name in MEMBERS + ("manifest.json",):
        path = directory + "/" + name
        info = os.lstat(path)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or os.path.realpath(path) != path
            or info.st_uid != os.getuid()
            or info.st_mode & 18
        ):
            raise ValueError("migration_asset_trust")
        stream = open(path, "rb")
        try:
            before = os.fstat(stream.fileno())
            if (before.st_dev, before.st_ino) != (info.st_dev, info.st_ino):
                raise ValueError("migration_asset_open_drift")
            values[name] = stream.read(LIMIT + 1)
        finally:
            stream.close()
        if len(values[name]) > LIMIT:
            raise ValueError("migration_asset_limit")
    if digest(values["manifest.json"]) != expected:
        raise ValueError("migration_asset_binding")
    manifest = closed(values["manifest.json"])
    if (
        set(manifest) != set(("schema_version", "kind", "files"))
        or type(manifest["schema_version"]) is not int
        or manifest["schema_version"] != 1
        or manifest["kind"] != "EXISTING_DOMAIN_OPERATOR_HELPER"
        or set(manifest["files"]) != set(MEMBERS)
        or set(os.listdir(directory)) != set(MEMBERS + ("manifest.json",))
    ):
        raise ValueError("migration_asset_inventory")
    for name in MEMBERS:
        if manifest["files"][name] != {"sha256": digest(values[name]), "bytes": len(values[name])}:
            raise ValueError("migration_asset_content_drift")
    executing = globals().get("_EXECUTING_MIGRATION_SHA256")
    if executing is not None and digest(values["migration.py"]) != executing:
        raise ValueError("migration_executing_source_drift")
    load_validated_helpers(values, directory)
    return expected


def identity(value):
    import pwd

    actual = os.uname()
    host = value["host"]
    if (actual[0], actual[1], actual[4], pwd.getpwuid(os.getuid()).pw_name) != (
        host["os"],
        host["hostname"],
        host["architecture"],
        host["user"],
    ):
        raise ValueError("migration_host_identity")


def profile(value, result_limit=None):
    accounting, installer, probe = helpers()
    value = probe.validate_profile(value)
    identity(value)
    limits = value["limits"]
    if (
        limits["spectre_attempts"] != accounting.CEILING_COUNT
        or limits["result_reserved_bytes"] !=
        (accounting.CEILING_BYTES if result_limit is None else result_limit)
    ):
        raise ValueError("existing_legacy_policy_required")
    root = value["paths"]["managed_root"]
    if (
        value["paths"]["job_root"] != root + "/" + accounting.JOBS
        or value["paths"]["result_root"] != root + "/" + accounting.JOBS
    ):
        raise ValueError("existing_legacy_job_root_required")
    installer.directory(root)
    return root


def file_metadata(value):
    accounting, installer, probe = helpers()
    info = accounting.safe(value)
    return {
        "device": info.st_dev,
        "inode": info.st_ino,
        "uid": info.st_uid,
        "gid": info.st_gid,
        "mode": stat.S_IMODE(info.st_mode),
        "bytes": info.st_size,
        "mtime": "%.9f" % info.st_mtime,
    }


def job_directory_entries(path):
    """Stream names without allocating a potentially unbounded listdir result."""
    if os.name == "nt":
        # Windows host tests use supported modern Python; the real VM path is
        # the fixed Linux dirent64 reader below, compatible with Python2.6.
        with os.scandir(path) as entries:
            for entry in entries:
                yield entry.name
        return
    import ctypes
    accounting, _, _ = helpers()
    before = accounting.safe(path, True)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.fdopendir.argtypes, libc.fdopendir.restype = [ctypes.c_int], ctypes.c_void_p
    libc.readdir64.argtypes, libc.readdir64.restype = [ctypes.c_void_p], ctypes.c_void_p
    libc.closedir.argtypes, libc.closedir.restype = [ctypes.c_void_p], ctypes.c_int
    stream = None
    try:
        if accounting.identity(os.fstat(fd)) != accounting.identity(before):
            raise ValueError("migration_directory_drift")
        stream = libc.fdopendir(fd)
        if not stream:
            raise OSError(ctypes.get_errno(), "migration_directory_stream")
        while True:
            ctypes.set_errno(0)
            entry = libc.readdir64(stream)
            if not entry:
                if ctypes.get_errno():
                    raise OSError(ctypes.get_errno(), "migration_directory_stream")
                break
            length = ctypes.c_ushort.from_address(entry + 16).value
            if not 20 <= length <= 280:
                raise ValueError("migration_directory_record")
            raw = ctypes.string_at(entry + 19, length - 19).split(b"\x00", 1)[0]
            if raw not in (b".", b".."):
                yield raw.decode("ascii")
        if (accounting.identity(os.fstat(fd)) != accounting.identity(before) or
                accounting.identity(accounting.safe(path, True)) != accounting.identity(before)):
            raise ValueError("migration_directory_drift")
    finally:
        if stream:
            libc.closedir(stream)
        else:
            os.close(fd)


def bounded_directory_names(path, maximum, rejection):
    names, total = [], 0
    entries = job_directory_entries(path)
    try:
        for name in entries:
            total += len(name)
            if len(names) >= maximum or total > LIMIT:
                raise ValueError(rejection)
            names.append(name)
    finally:
        entries.close()
    return sorted(names)


def bounded_job_names(path):
    return bounded_directory_names(path, 2048, "migration_inventory_limit")


def bounded_registry_names(path):
    # The identity namespace can contain only manifest and legacy seal. Consume
    # at most the third entry before rejecting, including corrupted registries.
    return bounded_directory_names(path, 2, "migration_registry_inventory_limit")


def snapshot(root):
    accounting, installer, probe = helpers()
    counter_path = root + "/" + accounting.LEDGER
    accounting.safe(os.path.dirname(counter_path), True)
    if os.path.lexists(counter_path + ".ade-tmp"):
        raise ValueError("migration_ambiguous_counter")
    counter = accounting.read(counter_path)
    accounting.counter_shape(counter)
    if counter["result_reserved_bytes"] != accounting.expected_bytes(counter["count"], []):
        raise ValueError("migration_legacy_counter_conservation")
    data = installer.regular(counter_path)
    jobs = root + "/" + accounting.JOBS
    accounting.safe(jobs, True)
    if os.path.lexists(jobs + "/active") or os.path.lexists(root + "/execution.lock"):
        raise ValueError("migration_active_or_unresolved")
    names = bounded_job_names(jobs)
    records, slots = [], set()
    for name in names:
        if name == "control.lock":
            accounting.safe(jobs + "/" + name)
            continue
        if not accounting.matches(accounting.ID, name):
            raise ValueError("migration_job_identity")
        accounting.safe(jobs + "/" + name, True)
        work = jobs + "/" + name + "/work"
        record = {"operation_id": name, "marker_sha256": None, "marker_metadata": None}
        if os.path.lexists(work):
            accounting.safe(work, True)
            if any(
                os.path.lexists(work + "/" + leaf)
                for leaf in ("reservation-intent.json", "reservation-receipt.json")
            ):
                raise ValueError("migration_already_has_generic_records")
            marker = work + "/attempt-reserved"
            if os.path.lexists(marker):
                value = accounting.read(marker)
                accounting.marker_shape(value)
                if (
                    value["count"] > counter["count"]
                    or value["count"] in slots
                    or value["result_reserved_bytes"]
                    != accounting.expected_bytes(value["count"], [])
                ):
                    raise ValueError("migration_legacy_marker_conservation")
                slots.add(value["count"])
                record["marker_sha256"] = digest(installer.regular(marker))
                record["marker_metadata"] = file_metadata(marker)
        records.append(record)
    if len(records) > 2048:
        raise ValueError("migration_inventory_limit")
    lock = accounting.safe(root + "/run.lock")
    return {
        "baseline": counter,
        "ledger_sha256": digest(data),
        "ledger_inode": accounting.identity(accounting.safe(counter_path)),
        "ledger_metadata": file_metadata(counter_path),
        "native_jobs": records,
        "lock_inode": accounting.identity(lock),
        "lock_sha256": digest(installer.regular(root + "/run.lock")),
    }


def anchor_for(value, root, current):
    accounting, installer, probe = helpers()
    anchor = {
        "schema_version": 1,
        "root_sha256": digest(root.encode("utf-8")),
        "resource_domain_sha256": digest(
            canonical(
                {
                    "hostname": value["host"]["hostname"].lower().rstrip("."),
                    "architecture": value["host"]["architecture"],
                }
            )
        ),
        "ledger_ref": accounting.LEDGER,
        "baseline": current["baseline"],
        "legacy_operation_ids": sorted(record["operation_id"] for record in current["native_jobs"]),
    }

    if len(accounting.canonical(anchor)) > accounting.LIMIT:
        raise ValueError("migration_anchor_size_limit")
    return anchor


def plan(value, assets_sha256, seal=False):
    accounting, installer, probe = helpers()
    root = profile(value)
    fd = installer._operator_lock(root)
    try:
        current = snapshot(root)
        if seal:
            prior = prior_anchor(value, root, current)
        elif os.path.lexists(root + "/" + accounting.REGISTRY):
            raise ValueError("migration_already_present_use_established_provider")
        result = {
            "schema_version": 1,
            "recipe_id": "repair-existing-legacy-classification-v1"
            if seal
            else "existing-legacy-domain-v1",
            "helper_manifest_sha256": assets_sha256,
            "profile": value,
            "profile_sha256": digest(canonical(value)),
            "snapshot": current,
            "anchor": anchor_for(value, root, current),
            "authority": "PLAN_IS_NOT_OPERATOR_APPROVAL",
        }
        if seal:
            result["prior_anchor_sha256"] = digest(canonical(prior))
        response = {
            "plan": result,
            "plan_sha256": digest(canonical(result)),
            "execution_authorized": False,
            "ledger_initialized": False,
        }
        if len(canonical(response)) > LIMIT:
            raise ValueError("migration_plan_size_limit")
        if seal and len(accounting.canonical({
                "schema_version": 1, "prior_anchor_sha256": result["prior_anchor_sha256"],
                "anchor": result["anchor"], "plan_sha256": "0" * 64})) > accounting.LIMIT:
            raise ValueError("migration_seal_size_limit")
        return response
    finally:
        if fd is not None:
            os.close(fd)


def prior_anchor(value, root, current):
    accounting, installer, probe = helpers()
    registry = root + "/" + accounting.REGISTRY
    accounting.safe(registry, True)
    if set(bounded_registry_names(registry)) not in (
        set(("manifest.json",)),
        set(("manifest.json", "legacy-seal.json")),
    ):
        raise ValueError("migration_seal_not_prereservation_state")
    prior = accounting.read(registry + "/manifest.json")
    expected = anchor_for(value, root, current)
    expected["legacy_operation_ids"] = []
    if canonical(prior) != canonical(expected):
        raise ValueError("migration_seal_prior_anchor_or_consumption_drift")
    return prior


def apply(request, assets_sha256):
    accounting, installer, probe = helpers()
    if (
        not isinstance(request, dict)
        or set(request) != set(("plan", "expected_plan_sha256", "operator_authority"))
        or not accounting.matches(accounting.HASH, request["expected_plan_sha256"])
        or not isinstance(request["operator_authority"], accounting.STRING_TYPES)
        or not 1 <= len(request["operator_authority"]) <= 512
        or any(ord(c) < 32 for c in request["operator_authority"])
    ):
        raise ValueError("migration_request_shape")
    value = request["plan"]
    seal = (
        isinstance(value, dict)
        and value.get("recipe_id") == "repair-existing-legacy-classification-v1"
    )
    if (
        not isinstance(value, dict)
        or set(value)
        != set(
            (
                "schema_version",
                "recipe_id",
                "profile",
                "profile_sha256",
                "snapshot",
                "anchor",
                "authority",
                "helper_manifest_sha256",
            )
        )
        | (set(("prior_anchor_sha256",)) if seal else set())
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or value["recipe_id"]
        not in ("existing-legacy-domain-v1", "repair-existing-legacy-classification-v1")
        or value["helper_manifest_sha256"] != assets_sha256
        or value["authority"] != "PLAN_IS_NOT_OPERATOR_APPROVAL"
        or digest(canonical(value)) != request["expected_plan_sha256"]
        or digest(canonical(value["profile"])) != value["profile_sha256"]
    ):
        raise ValueError("migration_plan_binding")
    root = profile(value["profile"])
    fd = installer._operator_lock(root)
    try:
        current = snapshot(root)
        anchor = anchor_for(value["profile"], root, current)
        if canonical(current) != canonical(value["snapshot"]) or canonical(anchor) != canonical(
            value["anchor"]
        ):
            raise ValueError("migration_snapshot_drift")
        receipts = root + "/operator-domain-migration"
        registry = root + "/" + accounting.REGISTRY
        key = request["expected_plan_sha256"]
        intent = receipts + "/" + key + ".intent.json"
        if seal:
            prior = prior_anchor(value["profile"], root, current)
            if digest(canonical(prior)) != value["prior_anchor_sha256"]:
                raise ValueError("migration_seal_prior_binding")
        if os.path.lexists(registry) and not seal:
            accounting.safe(registry, True)
            if bounded_registry_names(registry) not in ([], ["manifest.json"]):
                raise ValueError("migration_registry_conflict")
            if not os.path.lexists(intent):
                raise ValueError("migration_unrecorded_partial_state")
        if not os.path.lexists(receipts):
            os.mkdir(receipts, 448)
            accounting.sync_directory(root)
        accounting.safe(receipts, True)

        def retain(path, record):
            if os.path.lexists(path):
                if canonical(accounting.read(path)) != canonical(record):
                    raise ValueError("migration_retained_record_conflict")
                return False
            accounting.write_new(path, record)
            return True

        # Existing read() has an8KiB record bound; keep large plan in a bounded
        # hash-indexed receipt instead. The actual human instruction is authority.
        request_record = {
            "schema_version": 1,
            "plan_sha256": key,
            "helper_manifest_sha256": assets_sha256,
            "snapshot_sha256": digest(canonical(current)),
            "operator_authority": request["operator_authority"],
        }
        retain(intent, request_record)
        if not os.path.lexists(registry):
            os.mkdir(registry, 448)
            accounting.sync_directory(root)
        accounting.safe(registry, True)
        if seal:
            created = retain(
                registry + "/legacy-seal.json",
                {
                    "schema_version": 1,
                    "prior_anchor_sha256": value["prior_anchor_sha256"],
                    "anchor": anchor,
                    "plan_sha256": key,
                },
            )
        else:
            created = retain(registry + "/manifest.json", anchor)
        if canonical(snapshot(root)) != canonical(current):
            raise ValueError("migration_post_snapshot_drift")
        result = {
            "schema_version": 1,
            "plan_sha256": key,
            "identity_manifest_sha256": digest(canonical(anchor)),
            "snapshot_sha256": digest(canonical(current)),
            "ledger_sha256": current["ledger_sha256"],
            "status": "EXISTING_DOMAIN_ANCHORED_NOT_EXECUTION_AUTHORITY",
            "execution_authorized": False,
            "ledger_initialized": False,
            "ledger_modified": False,
            "reservation_cost": 0,
        }
        retain(receipts + "/" + key + ".complete.json", result)
        result["anchor_created"] = created
        return result
    finally:
        if fd is not None:
            os.close(fd)


def result_limit_plan(value, assets_sha256):
    """Fixed current-VM 10-to-16GiB transition, without a new ledger or grant."""
    accounting, installer, probe = helpers()
    root = profile(value)
    fd = installer._operator_lock(root)
    try:
        current = snapshot(root)
        index = accounting.read(os.path.expanduser("~/.cadence_mcp-domain/manifest.json"))
        binding = {
            "root_sha256": digest(root.encode("utf-8")),
            "resource_domain_sha256": digest(
                canonical(
                    {
                        "hostname": value["host"]["hostname"].lower().rstrip("."),
                        "architecture": value["host"]["architecture"],
                    }
                )
            ),
            "ledger_ref": accounting.LEDGER,
            "identity_manifest_sha256": index["identity_manifest_sha256"],
        }
        if (
            index["root"] != root
            or index["resource_domain_sha256"] != binding["resource_domain_sha256"]
        ):
            raise ValueError("result_limit_registered_domain")
        anchor = accounting.identity_manifest(root, binding)
        if anchor["schema_version"] != 1:
            raise ValueError("result_limit_retained_domain_only")
        accounting.state(root, binding)
        value = {
            "schema_version": 6,
            "recipe_id": "retained-result-limit-16gib-v6",
            "profile": value,
            "profile_sha256": digest(canonical(value)),
            "snapshot": current,
            "anchor": anchor,
            "authority": "PLAN_IS_NOT_OPERATOR_APPROVAL",
            "helper_manifest_sha256": assets_sha256,
            "policy_sha256": accounting.RESULT_POLICY_SHA,
        }
        return {
            "plan": value,
            "plan_sha256": digest(canonical(value)),
            "execution_authorized": False,
            "ledger_initialized": False,
        }
    finally:
        if fd is not None:
            os.close(fd)


def apply_result_limit(request, assets_sha256):
    accounting, installer, probe = helpers()
    if (
        not isinstance(request, dict)
        or set(request) != set(("plan", "expected_plan_sha256", "operator_authority"))
        or not isinstance(request["operator_authority"], accounting.STRING_TYPES)
        or not 1 <= len(request["operator_authority"]) <= 512
        or any(ord(c) < 32 for c in request["operator_authority"])
    ):
        raise ValueError("result_limit_operator_authority")
    value = request["plan"]
    if (
        not isinstance(value, dict)
        or set(value)
        != set(
            (
                "schema_version",
                "recipe_id",
                "profile",
                "profile_sha256",
                "snapshot",
                "anchor",
                "authority",
                "helper_manifest_sha256",
                "policy_sha256",
            )
        )
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 6
        or value["recipe_id"] != "retained-result-limit-16gib-v6"
        or value["helper_manifest_sha256"] != assets_sha256
        or value["policy_sha256"] != accounting.RESULT_POLICY_SHA
        or value["authority"] != "PLAN_IS_NOT_OPERATOR_APPROVAL"
        or digest(canonical(value)) != request["expected_plan_sha256"]
        or digest(canonical(value["profile"])) != value["profile_sha256"]
    ):
        raise ValueError("result_limit_plan_binding")
    root = profile(value["profile"])
    fd = installer._operator_lock(root)
    try:
        current = snapshot(root)
        if canonical(current) != canonical(value["snapshot"]):
            raise ValueError("result_limit_snapshot_drift")
        binding = dict(
            (k, value["anchor"][k]) for k in ("root_sha256", "resource_domain_sha256", "ledger_ref")
        )
        binding["identity_manifest_sha256"] = digest(canonical(value["anchor"]))
        anchor = accounting.identity_manifest(root, binding)
        # Recheck the original home-domain registration, not caller-selected aliases.
        index = accounting.read(os.path.expanduser("~/.cadence_mcp-domain/manifest.json"))
        if (
            index["root"] != root
            or index["identity_manifest_sha256"] != binding["identity_manifest_sha256"]
            or index["resource_domain_sha256"] != binding["resource_domain_sha256"]
        ):
            raise ValueError("result_limit_registered_domain")
        accounting.state(root, binding)
        document = {
            "schema_version": 6,
            "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_16GIB",
            "root_sha256": anchor["root_sha256"],
            "resource_domain_sha256": anchor["resource_domain_sha256"],
            "identity_manifest_sha256": binding["identity_manifest_sha256"],
            "policy_sha256": accounting.RESULT_POLICY_SHA,
            "baseline": current["baseline"],
            "plan_sha256": request["expected_plan_sha256"],
            "operator_authority": request["operator_authority"],
        }
        path = root + "/" + accounting.REGISTRY + "/" + accounting.RESULT_POLICY_FILE
        created = not os.path.lexists(path)
        if created:
            # Keep incomplete candidates outside the strict reservation registry.
            # The existing operator lock protects this complete-record publication.
            candidate = root + "/.result-policy-v6-" + digest(os.urandom(32))
            raw = canonical(document)
            installer.exclusive(candidate, raw)
            accounting.sync_directory(root)
            if installer.regular(candidate) != raw or os.path.lexists(path):
                raise ValueError("result_limit_publish_conflict")
            os.rename(candidate, path)
            # Persist destination entry before source removal across directories.
            accounting.sync_directory(os.path.dirname(path))
            accounting.sync_directory(root)
        elif canonical(accounting.read(path)) != canonical(document):
            raise ValueError("result_limit_retained_conflict")
        # Recovery also repeats the durability barriers if rename already happened.
        installer._retain_exact(path, canonical(document))
        policy = accounting.effective_policy(root, anchor)
        accounting.state(root, binding)
        if canonical(snapshot(root)) != canonical(current):
            raise ValueError("result_limit_post_snapshot_drift")
        return {
            "status": "RETAINED_RESULT_LIMIT_APPLIED_NO_LEDGER_CHANGE",
            "created": created,
            "policy_sha256": accounting.RESULT_POLICY_SHA,
            "plan_sha256": request["expected_plan_sha256"],
            "ledger_sha256": current["ledger_sha256"],
            "result_ceiling_bytes": policy["result_ceiling_bytes"],
            "execution_authorized": False,
            "ledger_modified": False,
            "ledger_initialized": False,
            "reservation_cost": 0,
        }
    finally:
        if fd is not None:
            os.close(fd)


def retained_v7_quiet(root):
    if any(os.path.lexists(os.path.join(root, name)) for name in (
        "execution.lock", "jobs/active", "native-mcp-v1-jobs/active",
        "native-grel-v1-jobs/active", "sim-mcp-v2-jobs/active",
        "ade-pvt-qual-v1-jobs/active", "bias-headroom-v1-jobs/active",
    )):
        raise ValueError("migration_active_or_unresolved")
    if os.name != "posix":
        return  # Disposable host fixtures only. The native entry requires POSIX.
    import subprocess

    process = subprocess.Popen(
        ["/bin/ps", "-C", "spectre,ocean,virtuoso", "-o", "comm="],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, close_fds=True,
    )
    out, errors = process.communicate()
    if process.returncode != 1 or out.strip() or errors:
        raise ValueError("migration_active_or_unresolved")


def retained_successor_snapshot(value, root, lock, version):
    accounting, installer, _ = helpers()
    installer._operator_guard(root, lock)
    retained_v7_quiet(root)
    index_path = os.path.expanduser("~/.cadence_mcp-domain/manifest.json")
    accounting.safe(os.path.dirname(index_path), True)
    index = accounting.read(index_path)
    domain = digest(canonical({
        "hostname": value["host"]["hostname"].lower().rstrip("."),
        "architecture": value["host"]["architecture"],
    }))
    if (
        not isinstance(index, dict)
        or set(index) != set((
            "schema_version", "root", "resource_domain_sha256",
            "identity_manifest_sha256", "plan_sha256",
        ))
        or type(index["schema_version"]) is not int
        or index["schema_version"] != 1
        or index["root"] != root
        or index["resource_domain_sha256"] != domain
        or not all(accounting.matches(accounting.HASH, index[key]) for key in (
            "identity_manifest_sha256", "plan_sha256",
        ))
    ):
        raise ValueError("result_limit_registered_domain")
    binding = {
        "root_sha256": digest(root.encode("utf-8")),
        "resource_domain_sha256": domain,
        "identity_manifest_sha256": index["identity_manifest_sha256"],
        "ledger_ref": accounting.LEDGER,
    }
    anchor = accounting.identity_manifest(root, binding)
    if anchor["schema_version"] != 1:
        raise ValueError("result_limit_retained_domain_only")
    state, records = accounting.state(root, binding)
    _, _, _, baseline, prior_file, _ = accounting.RETAINED_SUCCESSORS[version]
    if state != baseline:
        raise ValueError("result_limit_v%d_baseline_drift" % version)
    if any(receipt is None for _, receipt in records):
        raise ValueError("migration_active_or_unresolved")
    registry = os.path.join(root, accounting.REGISTRY)
    accounting.safe(registry, True)
    prior = os.path.join(registry, prior_file)
    pointer_path = os.path.join(root, "active-native-provider.json")
    pointer = accounting.read(pointer_path)
    if (
        not isinstance(pointer, dict)
        or set(pointer) != set(("schema_version", "manifest_sha256"))
        or type(pointer["schema_version"]) is not int
        or pointer["schema_version"] != 1
        or not accounting.matches(accounting.HASH, pointer["manifest_sha256"])
    ):
        raise ValueError("result_limit_native_predecessor")
    history = os.path.join(root, "native-provider-history", pointer["manifest_sha256"] + ".json")
    accounting.safe(os.path.dirname(history), True)
    if any(os.path.lexists(path) for path in (
        os.path.join(root, "native-provider-revoked.json"), history[:-5] + ".revoked.json",
    )):
        raise ValueError("result_limit_native_predecessor")
    history_document = accounting.read(history)
    if (
        not isinstance(history_document, dict)
        or set(history_document) != set((
            "schema_version", "manifest_sha256", "identity_manifest_sha256", "operator_authority",
        ))
        or type(history_document["schema_version"]) is not int
        or history_document["schema_version"] != 1
        or history_document["manifest_sha256"] != pointer["manifest_sha256"]
        or history_document["identity_manifest_sha256"] != binding["identity_manifest_sha256"]
        or not isinstance(history_document["operator_authority"], accounting.STRING_TYPES)
        or not 1 <= len(history_document["operator_authority"]) <= 512
        or any(ord(c) < 32 for c in history_document["operator_authority"])
    ):
        raise ValueError("result_limit_native_predecessor")
    jobs = os.path.join(root, accounting.JOBS)
    ledger_path = os.path.join(root, accounting.LEDGER)
    lock_path = os.path.join(root, "run.lock")
    controls = [
        index_path, os.path.join(registry, "manifest.json"), prior, pointer_path, history,
    ]
    if version >= 8:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_FILE))
    if version >= 9:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V7_FILE))
    if version >= 10:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V8_FILE))
    if version >= 11:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V9_FILE))
    if version >= 12:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V10_FILE))
    if version >= 13:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V11_FILE))
    if version >= 14:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V12_FILE))
    if version >= 16:
        # Also attest the two intervening receipts in the v16 plan snapshot.
        controls.extend(os.path.join(registry, name) for name in (
            accounting.RESULT_POLICY_V13_FILE, accounting.RESULT_POLICY_V14_FILE,
        ))
    if version >= 17:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V15_FILE))
    if version >= 18:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V16_FILE))
    if version >= 19:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V17_FILE))
    if version >= 20:
        controls.append(os.path.join(registry, accounting.RESULT_POLICY_V18_FILE))
    seal = os.path.join(registry, "legacy-seal.json")
    if os.path.lexists(seal):
        controls.append(seal)
    reservations = []
    for name in bounded_job_names(jobs):
        if name == "control.lock":
            continue  # Existing active-job sentinel checked independently.
        work = os.path.join(jobs, name, "work")
        leaves = []
        if os.path.lexists(work):
            accounting.safe(work, True)
            for leaf in ("attempt-reserved", "reservation-intent.json", "reservation-receipt.json"):
                path = os.path.join(work, leaf)
                if os.path.lexists(path):
                    leaves.append((leaf, digest(accounting.read_bytes(path))))
            if os.path.lexists(os.path.join(registry, name + ".json")):
                leaves.append(("registry", digest(accounting.read_bytes(os.path.join(
                    registry, name + ".json"
                )))))
        reservations.append((name, leaves))
    result = {
        "baseline": state,
        "ledger_sha256": digest(accounting.read_bytes(ledger_path)),
        "ledger_metadata": file_metadata(ledger_path),
        "lock_inode": accounting.identity(accounting.safe(lock_path)),
        "lock_sha256": digest(installer.regular(lock_path)),
        "controls_sha256": digest(canonical([
            (path, file_metadata(path), digest(accounting.read_bytes(path))) for path in controls
        ])),
        "reservations_sha256": digest(canonical(reservations)),
        "transaction_count": len(records),
        "native_predecessor": pointer["manifest_sha256"],
        "prior_receipt_sha256": digest(accounting.read_bytes(prior)),
    }
    retained_v7_quiet(root)
    installer._operator_guard(root, lock)
    return binding, result


def result_limit_v7_plan(value, assets_sha256):
    return retained_successor_plan(value, assets_sha256, 7)


def retained_successor_plan(value, assets_sha256, version):
    accounting, installer, _ = helpers()
    filename, policy_sha, _, _, _, previous_limit = accounting.RETAINED_SUCCESSORS[version]
    root = profile(value, previous_limit)
    lock = installer._operator_lock(root)
    try:
        successor = os.path.join(root, accounting.REGISTRY, filename)
        if os.path.lexists(successor):
            raise ValueError("result_limit_v%d_use_original_plan" % version)
        binding, current = retained_successor_snapshot(value, root, lock, version)
        plan = {
            "schema_version": version,
            "recipe_id": "retained-result-limit-v%d" % version,
            "profile": value,
            "profile_sha256": digest(canonical(value)),
            "binding": binding,
            "snapshot": current,
            "authority": "PLAN_IS_NOT_OPERATOR_APPROVAL",
            "helper_manifest_sha256": assets_sha256,
            "policy_sha256": policy_sha,
        }
        return {
            "plan": plan,
            "plan_sha256": digest(canonical(plan)),
            "execution_authorized": False,
            "ledger_initialized": False,
        }
    finally:
        if lock is not None:
            os.close(lock)


def apply_result_limit_v7(request, assets_sha256):
    return apply_retained_successor(request, assets_sha256, 7)


def apply_retained_successor(request, assets_sha256, version):
    accounting, installer, _ = helpers()
    if (
        not isinstance(request, dict)
        or set(request) != set(("plan", "expected_plan_sha256", "operator_authority"))
        or not isinstance(request["operator_authority"], accounting.STRING_TYPES)
        or not 1 <= len(request["operator_authority"]) <= 512
        or any(ord(c) < 32 for c in request["operator_authority"])
    ):
        raise ValueError("result_limit_operator_authority")
    filename, policy_sha, ceiling, _, _, previous_limit = accounting.RETAINED_SUCCESSORS[version]
    plan = request["plan"]
    if (
        not isinstance(plan, dict)
        or set(plan) != set((
            "schema_version", "recipe_id", "profile", "profile_sha256", "binding", "snapshot",
            "authority", "helper_manifest_sha256", "policy_sha256",
        ))
        or type(plan["schema_version"]) is not int
        or plan["schema_version"] != version
        or plan["recipe_id"] != "retained-result-limit-v%d" % version
        or plan["helper_manifest_sha256"] != assets_sha256
        or plan["policy_sha256"] != policy_sha
        or plan["authority"] != "PLAN_IS_NOT_OPERATOR_APPROVAL"
        or digest(canonical(plan)) != request["expected_plan_sha256"]
        or digest(canonical(plan["profile"])) != plan["profile_sha256"]
    ):
        raise ValueError("result_limit_plan_binding")
    root = profile(plan["profile"], previous_limit)
    lock = installer._operator_lock(root)
    try:
        def guard():
            actual = retained_successor_snapshot(plan["profile"], root, lock, version)
            if canonical(actual) != canonical((plan["binding"], plan["snapshot"])):
                raise ValueError("result_limit_snapshot_drift")

        guard()
        binding, current = plan["binding"], plan["snapshot"]
        document = {
            "schema_version": version,
            "kind": "EXPLICIT_RETAINED_RESULT_LIMIT_V%d" % version,
            "root_sha256": binding["root_sha256"],
            "resource_domain_sha256": binding["resource_domain_sha256"],
            "identity_manifest_sha256": binding["identity_manifest_sha256"],
            "prior_receipt_sha256": current["prior_receipt_sha256"],
            "policy_sha256": policy_sha,
            "baseline": current["baseline"],
            "plan_sha256": request["expected_plan_sha256"],
            "operator_authority": request["operator_authority"],
        }
        path = os.path.join(root, accounting.REGISTRY, filename)
        raw = canonical(document)
        created = not os.path.lexists(path)
        if created:
            candidate = os.path.join(root, ".result-policy-v%d-" % version + digest(os.urandom(32)))
            installer.exclusive(candidate, raw)
            accounting.sync_directory(root)
            guard()
            if installer.regular(candidate) != raw or os.path.lexists(path):
                raise ValueError("result_limit_publish_conflict")
            os.rename(candidate, path)
            accounting.sync_directory(os.path.dirname(path))
            accounting.sync_directory(root)
        elif accounting.read_bytes(path) != raw:
            raise ValueError("result_limit_retained_conflict")
        # Re-establish durability after interruption at the same receipt.
        accounting.sync_directory(root)
        installer._sync_exact_file(
            path, raw, guard=lambda: installer._operator_guard(root, lock), mode=384,
        )
        accounting.sync_directory(os.path.dirname(path))
        guard()
        anchor = accounting.identity_manifest(root, binding)
        if accounting.effective_policy(root, anchor)["result_ceiling_bytes"] != (
            ceiling
        ):
            raise ValueError("result_limit_v%d_post_policy" % version)
        return {
            "status": "RETAINED_RESULT_LIMIT_V%d_APPLIED_NO_LEDGER_CHANGE" % version,
            "created": created,
            "policy_sha256": policy_sha,
            "policy_receipt_sha256": digest(raw),
            "plan_sha256": request["expected_plan_sha256"],
            "ledger_sha256": current["ledger_sha256"],
            "result_ceiling_bytes": ceiling,
            "execution_authorized": False,
            "ledger_modified": False,
            "ledger_initialized": False,
            "reservation_cost": 0,
        }
    finally:
        if lock is not None:
            os.close(lock)


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in (
        "inventory-existing",
        "apply-existing",
        "inventory-legacy-seal",
        "seal-existing",
        "plan-result-limit-v6",
        "apply-result-limit-v6",
        "plan-result-limit-v7",
        "apply-result-limit-v7",
        "plan-result-limit-v8",
        "apply-result-limit-v8",
        "plan-result-limit-v9",
        "apply-result-limit-v9",
        "plan-result-limit-v10",
        "apply-result-limit-v10",
        "plan-result-limit-v11",
        "apply-result-limit-v11",
        "plan-result-limit-v12",
        "apply-result-limit-v12",
        "plan-result-limit-v13",
        "apply-result-limit-v13",
        "plan-result-limit-v14",
        "plan-result-limit-v15",
        "plan-result-limit-v16",
        "plan-result-limit-v17",
        "plan-result-limit-v18",
        "plan-result-limit-v19",
        "plan-result-limit-v20",
        "apply-result-limit-v14",
        "apply-result-limit-v15",
        "apply-result-limit-v16",
        "apply-result-limit-v17",
        "apply-result-limit-v18",
        "apply-result-limit-v19",
        "apply-result-limit-v20",
    ):
        raise ValueError("fixed_existing_migration_command_required")
    if os.name != "posix":
        raise ValueError("native_linux_required")
    assets = validate_assets(sys.argv[2])
    data = closed(sys.stdin.read(LIMIT + 1).encode("ascii"))
    if sys.argv[1] == "plan-result-limit-v6":
        result = result_limit_plan(data, assets)
    elif sys.argv[1] == "apply-result-limit-v6":
        result = apply_result_limit(data, assets)
    elif sys.argv[1] == "plan-result-limit-v7":
        result = result_limit_v7_plan(data, assets)
    elif sys.argv[1] == "apply-result-limit-v7":
        result = apply_result_limit_v7(data, assets)
    elif sys.argv[1] == "plan-result-limit-v8":
        result = retained_successor_plan(data, assets, 8)
    elif sys.argv[1] == "apply-result-limit-v8":
        result = apply_retained_successor(data, assets, 8)
    elif sys.argv[1] == "plan-result-limit-v9":
        result = retained_successor_plan(data, assets, 9)
    elif sys.argv[1] == "apply-result-limit-v9":
        result = apply_retained_successor(data, assets, 9)
    elif sys.argv[1] == "plan-result-limit-v10":
        result = retained_successor_plan(data, assets, 10)
    elif sys.argv[1] == "apply-result-limit-v10":
        result = apply_retained_successor(data, assets, 10)
    elif sys.argv[1] == "plan-result-limit-v11":
        result = retained_successor_plan(data, assets, 11)
    elif sys.argv[1] == "apply-result-limit-v11":
        result = apply_retained_successor(data, assets, 11)
    elif sys.argv[1] == "plan-result-limit-v12":
        result = retained_successor_plan(data, assets, 12)
    elif sys.argv[1] == "apply-result-limit-v12":
        result = apply_retained_successor(data, assets, 12)
    elif sys.argv[1] == "plan-result-limit-v13":
        result = retained_successor_plan(data, assets, 13)
    elif sys.argv[1] == "apply-result-limit-v13":
        result = apply_retained_successor(data, assets, 13)
    elif sys.argv[1] == "plan-result-limit-v14":
        result = retained_successor_plan(data, assets, 14)
    elif sys.argv[1] == "apply-result-limit-v14":
        result = apply_retained_successor(data, assets, 14)
    elif sys.argv[1] == "plan-result-limit-v15":
        result = retained_successor_plan(data, assets, 15)
    elif sys.argv[1] == "apply-result-limit-v15":
        result = apply_retained_successor(data, assets, 15)
    elif sys.argv[1] == "plan-result-limit-v16":
        result = retained_successor_plan(data, assets, 16)
    elif sys.argv[1] == "apply-result-limit-v16":
        result = apply_retained_successor(data, assets, 16)
    elif sys.argv[1] == "plan-result-limit-v17":
        result = retained_successor_plan(data, assets, 17)
    elif sys.argv[1] == "apply-result-limit-v17":
        result = apply_retained_successor(data, assets, 17)
    elif sys.argv[1] == "plan-result-limit-v18":
        result = retained_successor_plan(data, assets, 18)
    elif sys.argv[1] == "apply-result-limit-v18":
        result = apply_retained_successor(data, assets, 18)
    elif sys.argv[1] == "plan-result-limit-v19":
        result = retained_successor_plan(data, assets, 19)
    elif sys.argv[1] == "apply-result-limit-v19":
        result = apply_retained_successor(data, assets, 19)
    elif sys.argv[1] == "plan-result-limit-v20":
        result = retained_successor_plan(data, assets, 20)
    elif sys.argv[1] == "apply-result-limit-v20":
        result = apply_retained_successor(data, assets, 20)
    elif sys.argv[1] in ("inventory-existing", "inventory-legacy-seal"):
        result = plan(data, assets, sys.argv[1] == "inventory-legacy-seal")
    else:
        if (data["plan"].get("recipe_id") == "repair-existing-legacy-classification-v1") != (
            sys.argv[1] == "seal-existing"
        ):
            raise ValueError("migration_recipe_action_conflict")
        result = apply(data, assets)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as failure:
        reason = str(failure)
        allowed = (
            "migration_active_or_unresolved",
            "migration_snapshot_drift",
            "migration_already_present_use_established_provider",
        )
        sys.stderr.write(
            (reason if reason in allowed else "OPERATOR_DOMAIN_MIGRATION_REJECTED") + "\n"
        )
        sys.exit(1)
