"""Internal existing-ledger transactions; no authority, dispatch or CLI.

The production provider must independently attest the OS operator, installation,
grant and job admission before calling reserve. This asset alone cannot authorize
execution. Windows locking is disposable-file test support, not native qualification.
"""

# mypy: ignore-errors
import hashlib
import json
import os
import re
import stat
import time

try:
    STRING_TYPES = (basestring,)
except NameError:
    STRING_TYPES = (str,)

try:
    INTEGER_TYPES = (int, long)
except NameError:
    INTEGER_TYPES = (int,)

LEDGER = "sim-mcp-v2-jobs/counter.json"
LEDGER_REF = "shared-ledger"  # Public logical reference; never a caller-selected file.
JOBS = "native-mcp-v1-jobs"
REGISTRY = "reservation-identity"
CEILING_COUNT = 500
CEILING_BYTES = 10737418240  # Historical retained default; not raised globally.
MAX_POLICY_BYTES = 17179869184  # Supported explicit policy bound, not authority.
RESULT_POLICY_FILE = "result-policy-v6.json"
RESULT_POLICY_SHA = "1625e131118a0c0b4ff466c567d8a79bcb050dbf798505c23685e7b5604adac0"
RESULT_POLICY_V7_FILE = "result-policy-v7.json"
RESULT_POLICY_V7_BYTES = 17381195776
RESULT_POLICY_V7_SHA = "fe0b7682fdc0fa97fd06baf18efcb74dafc8c3aa9e699ea2689ddd068c289a67"
RESULT_POLICY_V7_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 138, "result_reserved_bytes": 17063477248,
}
RESULT_POLICY_V8_FILE = "result-policy-v8.json"
RESULT_POLICY_V8_BYTES = 17632854016
RESULT_POLICY_V8_SHA = "939d57d3f038c90d3b3401315c15f8a76fb2c3c6b96410b4dfcf2db5b67c9ad5"
RESULT_POLICY_V8_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 140, "result_reserved_bytes": 17331912704,
}
RESULT_POLICY_V9_FILE = "result-policy-v9.json"
RESULT_POLICY_V9_BYTES = 17767071744
RESULT_POLICY_V9_SHA = "4325facb94d3d26982950ebecfa22eb2594270de1cd7168a923d0cf27553ad19"
RESULT_POLICY_V9_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 142, "result_reserved_bytes": 17600348160,
}
RESULT_POLICY_V10_FILE = "result-policy-v10.json"
RESULT_POLICY_V10_BYTES = 18169724928
RESULT_POLICY_V10_SHA = "f2f546514a2b2986de399a22f4c18cf05600c4391473ff0fb5a4d481e696da66"
RESULT_POLICY_V10_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 143, "result_reserved_bytes": 17734565888,
}
RESULT_POLICY_V11_FILE = "result-policy-v11.json"
RESULT_POLICY_V11_BYTES = 18183356416
RESULT_POLICY_V11_SHA = "5c3bb0fabbad36eb98923851b2a6eaf0f131affad715c8ce6fc2a14ad0f41f74"
RESULT_POLICY_V11_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 147, "result_reserved_bytes": 18141413376,
}
RESULT_POLICY_V12_FILE = "result-policy-v12.json"
RESULT_POLICY_V12_BYTES = 18200133632
RESULT_POLICY_V12_SHA = "971001fb558dd65c6bcd966eda109615f8d545cb8e3e4f27f54539da8f87cb93"
RESULT_POLICY_V12_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 148, "result_reserved_bytes": 18145607680,
}
RESULT_POLICY_V13_FILE = "result-policy-v13.json"
RESULT_POLICY_V13_BYTES = 18222153728
RESULT_POLICY_V13_SHA = "147b7dc8c204db61c8c90f926bb032ef03030de164083be02eb9f9598e8237af"
RESULT_POLICY_V13_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 151, "result_reserved_bytes": 18158190592,
}
RESULT_POLICY_V14_FILE = "result-policy-v14.json"
RESULT_POLICY_V14_BYTES = 18289262592
RESULT_POLICY_V14_SHA = "cd83b00635b60375ec71c5d2f7b0c553b9f4ca738a8bab0def246997ff4373d1"
RESULT_POLICY_V14_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 155, "result_reserved_bytes": 18174967808,
}
RESULT_POLICY_V15_FILE = "result-policy-v15.json"
RESULT_POLICY_V15_BYTES = 18293456896
RESULT_POLICY_V15_SHA = "e49c3dee5562d448dacc15476759bfdd4abd49ab57e360093144c6b24d10fe48"
RESULT_POLICY_V15_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 177, "result_reserved_bytes": 18289262592,
}
RESULT_POLICY_V16_FILE = "result-policy-v16.json"
RESULT_POLICY_V16_BYTES = 18302894080
RESULT_POLICY_V16_SHA = "cb165cf359d6cad39136f494f126c4629ee8bd3d76f935710b7567d534748108"
RESULT_POLICY_V16_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 178, "result_reserved_bytes": 18293456896,
}
# Reservations are spent in order. Native grants and electrical qualification
# remain separate from these accounting slots.
RESULT_POLICY_V16_SEQUENCE = (
    ("01de6a0b-90f0-40fa-a670-ca4ebd041474", 4194304),
    ("07b76d92-0c7b-4858-a557-a3fbb72a5258", 5242880),
)
RESULT_POLICY_V17_FILE = "result-policy-v17.json"
RESULT_POLICY_V17_BYTES = 18312331264
RESULT_POLICY_V17_SHA = "6a8f95edf16d0d1f12d6300d1fab112d8da5cdbe0af7d1945b47342b2e2f7f05"
RESULT_POLICY_V17_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 180, "result_reserved_bytes": 18302894080,
}
# Reservations are spent in order. Native grants and electrical qualification
# remain separate from these accounting slots.
RESULT_POLICY_V17_SEQUENCE = (
    ("636e506a-bcae-47cb-a907-6ff5f5040ffb", 4194304),
    ("87ad8103-f56f-4087-98e8-7059786caa72", 5242880),
)
RESULT_POLICY_V18_FILE = "result-policy-v18.json"
RESULT_POLICY_V18_BYTES = 18316525568
RESULT_POLICY_V18_SHA = "3085b86a3023e3e1f4a53478710572c45072cc0d00e446199626bcb17638a942"
RESULT_POLICY_V18_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 181, "result_reserved_bytes": 18307088384,
}
# Reservations are spent in order. Native grants and electrical qualification
# remain separate from these accounting slots.
RESULT_POLICY_V18_SEQUENCE = (
    ("b6852c70-711c-4dc7-9823-9f383e7a84de", 4194304),
    ("5f7dec8e-0ab4-4a64-8769-e6e9aa796e0e", 5242880),
)
RESULT_POLICY_V19_FILE = "result-policy-v19.json"
RESULT_POLICY_V19_BYTES = 18337497088
RESULT_POLICY_V19_SHA = "b679d4a8e79bea283d2e5816c3ae4bdd4ef94a84dab1474be2fc00f3ebaca7de"
RESULT_POLICY_V19_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 182, "result_reserved_bytes": 18311282688,
}
# The final inherited slot still requires a separate qualified ADC grant.
RESULT_POLICY_V19_SEQUENCE = (
    ("48bcbc2e-0448-4646-9b7e-b2c4523032ec", 4194304),
    ("a6a8e03e-f480-4622-b259-8d5c692c4171", 4194304),
    ("50fd6929-cc3f-4a64-b967-4ba0af841ae7", 4194304),
    ("4ff3dc31-fdc1-4db5-9ddb-90fb4b3b8eb7", 4194304),
    ("02fd5ba2-b4ab-4b94-9fd9-2d95fbc3faa6", 4194304),
    ("5f7dec8e-0ab4-4a64-8769-e6e9aa796e0e", 5242880),
)
RESULT_POLICY_V20_FILE = "result-policy-v20.json"
RESULT_POLICY_V20_BYTES = 18341691392
RESULT_POLICY_V20_SHA = "afa7fd05f6235c4cf49ec5fc11e0f99707087ef93edd9906c10b7b11e65a7c6e"
RESULT_POLICY_V20_BASELINE = {
    "campaign_id": "AUTO-PHASE-01", "count": 187, "result_reserved_bytes": 18332254208,
}
RESULT_POLICY_V20_SEQUENCE = (
    ("4d4fc27f-d9be-4b47-b77a-909678dcdd58", 4194304),
    ("5f7dec8e-0ab4-4a64-8769-e6e9aa796e0e", 5242880),
)
RETAINED_SUCCESSORS = {
    7: (RESULT_POLICY_V7_FILE, RESULT_POLICY_V7_SHA, RESULT_POLICY_V7_BYTES,
        RESULT_POLICY_V7_BASELINE, RESULT_POLICY_FILE, MAX_POLICY_BYTES),
    8: (RESULT_POLICY_V8_FILE, RESULT_POLICY_V8_SHA, RESULT_POLICY_V8_BYTES,
        RESULT_POLICY_V8_BASELINE, RESULT_POLICY_V7_FILE, RESULT_POLICY_V7_BYTES),
    9: (RESULT_POLICY_V9_FILE, RESULT_POLICY_V9_SHA, RESULT_POLICY_V9_BYTES,
        RESULT_POLICY_V9_BASELINE, RESULT_POLICY_V8_FILE, RESULT_POLICY_V8_BYTES),
    10: (RESULT_POLICY_V10_FILE, RESULT_POLICY_V10_SHA, RESULT_POLICY_V10_BYTES,
         RESULT_POLICY_V10_BASELINE, RESULT_POLICY_V9_FILE, RESULT_POLICY_V9_BYTES),
    11: (RESULT_POLICY_V11_FILE, RESULT_POLICY_V11_SHA, RESULT_POLICY_V11_BYTES,
         RESULT_POLICY_V11_BASELINE, RESULT_POLICY_V10_FILE, RESULT_POLICY_V10_BYTES),
    12: (RESULT_POLICY_V12_FILE, RESULT_POLICY_V12_SHA, RESULT_POLICY_V12_BYTES,
         RESULT_POLICY_V12_BASELINE, RESULT_POLICY_V11_FILE, RESULT_POLICY_V11_BYTES),
    13: (RESULT_POLICY_V13_FILE, RESULT_POLICY_V13_SHA, RESULT_POLICY_V13_BYTES,
         RESULT_POLICY_V13_BASELINE, RESULT_POLICY_V12_FILE, RESULT_POLICY_V12_BYTES),
    14: (RESULT_POLICY_V14_FILE, RESULT_POLICY_V14_SHA, RESULT_POLICY_V14_BYTES,
         RESULT_POLICY_V14_BASELINE, RESULT_POLICY_V13_FILE, RESULT_POLICY_V13_BYTES),
    15: (RESULT_POLICY_V15_FILE, RESULT_POLICY_V15_SHA, RESULT_POLICY_V15_BYTES,
         RESULT_POLICY_V15_BASELINE, RESULT_POLICY_V14_FILE, RESULT_POLICY_V14_BYTES),
    16: (RESULT_POLICY_V16_FILE, RESULT_POLICY_V16_SHA, RESULT_POLICY_V16_BYTES,
         RESULT_POLICY_V16_BASELINE, RESULT_POLICY_V15_FILE, RESULT_POLICY_V15_BYTES),
    17: (RESULT_POLICY_V17_FILE, RESULT_POLICY_V17_SHA, RESULT_POLICY_V17_BYTES,
         RESULT_POLICY_V17_BASELINE, RESULT_POLICY_V16_FILE, RESULT_POLICY_V16_BYTES),
    18: (RESULT_POLICY_V18_FILE, RESULT_POLICY_V18_SHA, RESULT_POLICY_V18_BYTES,
         RESULT_POLICY_V18_BASELINE, RESULT_POLICY_V17_FILE, RESULT_POLICY_V17_BYTES),
    19: (RESULT_POLICY_V19_FILE, RESULT_POLICY_V19_SHA, RESULT_POLICY_V19_BYTES,
         RESULT_POLICY_V19_BASELINE, RESULT_POLICY_V18_FILE, RESULT_POLICY_V18_BYTES),
    20: (RESULT_POLICY_V20_FILE, RESULT_POLICY_V20_SHA, RESULT_POLICY_V20_BYTES,
         RESULT_POLICY_V20_BASELINE, RESULT_POLICY_V19_FILE, RESULT_POLICY_V19_BYTES),
}
LEGACY_BASE_COUNT = 21
LEGACY_BASE_BYTES = 1611661312
LEGACY_RESERVATION = 134217728
LIMIT = 8192
ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
BINDING = (
    "root_sha256",
    "resource_domain_sha256",
    "ledger_ref",
    "grant_sha256",
    "runner_sha256",
    "plan_sha256",
    "execution_input_sha256",
    "identity_manifest_sha256",
    "expires_at",
    "max_attempts",
    "max_reserved_bytes",
    "reserve_bytes",
    "disk_floor_bytes",
)
GRANT_FIELDS = tuple(
    x for x in BINDING if x not in ("plan_sha256", "execution_input_sha256", "reserve_bytes")
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def matches(pattern, value):
    match = pattern.match(value) if isinstance(value, STRING_TYPES) else None
    return match is not None and match.end() == len(value)


def check_binding(root, value):
    if not isinstance(value, dict) or set(value) != set(BINDING):
        raise ValueError("reservation_binding_shape")
    for key in BINDING[:8]:
        if key != "ledger_ref" and not matches(HASH, value[key]):
            raise ValueError("reservation_binding_hash")
    if value["ledger_ref"] != LEDGER or value["root_sha256"] != digest(root.encode("utf-8")):
        raise ValueError("reservation_domain_binding")
    for key in BINDING[8:]:
        if type(value[key]) not in INTEGER_TYPES:
            raise ValueError("reservation_binding_integer")
    if not (
        0 < value["expires_at"] < 4102444800
        and 1 <= value["max_attempts"] <= 500
        and 1 <= value["reserve_bytes"] <= value["max_reserved_bytes"] <= MAX_POLICY_BYTES
        and 0 <= value["disk_floor_bytes"] <= MAX_POLICY_BYTES
    ):
        raise ValueError("reservation_binding_bounds")


def identity(info):
    return info.st_dev, info.st_ino


def safe(path, directory=False):
    info = os.lstat(path)
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (
        not kind
        or os.path.realpath(path) != os.path.abspath(path)
        or getattr(info, "st_file_attributes", 0) & 1024
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("reservation_unsafe_path")
    if os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 18):
        raise ValueError("reservation_unsafe_owner_or_mode")
    return info


def read_bytes(path):
    before = safe(path)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    stream = os.fdopen(fd, "rb")
    try:
        if identity(os.fstat(fd)) != identity(before):
            raise ValueError("reservation_open_drift")
        raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT or identity(safe(path)) != identity(before):
            raise ValueError("reservation_file_drift")
        return raw
    finally:
        stream.close()


def read(path):
    raw = read_bytes(path)
    value = json.loads(raw.decode("ascii"))
    # Python2.6 lacks object_pairs_hook. Two exact legacy/new serializations
    # reject duplicate keys and undocumented representations.
    if raw not in (canonical(value), json.dumps(value, sort_keys=True).encode("ascii")):
        raise ValueError("reservation_noncanonical")
    return value


def sync_directory(path):
    if os.name == "nt":
        return  # Windows tests cannot establish POSIX directory durability.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new(path, value):
    safe(os.path.dirname(path), True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 384)
    stream = os.fdopen(fd, "wb")
    try:
        stream.write(canonical(value))
        stream.flush()
        os.fsync(fd)
    finally:
        stream.close()
    sync_directory(os.path.dirname(path))


def shape(value, minimum_count, minimum_bytes, maximum_bytes=MAX_POLICY_BYTES):
    if (
        not isinstance(value, dict)
        or set(value) != set(("campaign_id", "count", "result_reserved_bytes"))
        or value["campaign_id"] != "AUTO-PHASE-01"
        or type(value["count"]) not in INTEGER_TYPES
        or type(value["result_reserved_bytes"]) not in INTEGER_TYPES
        or not minimum_count <= value["count"] <= CEILING_COUNT
        or not minimum_bytes <= value["result_reserved_bytes"] <= maximum_bytes
    ):
        raise ValueError("reservation_counter_integrity")


def fresh_shape(value, manifest, marker=False):
    policy = manifest["policy"]
    if (
        not isinstance(value, dict)
        or set(value) != set(("campaign_id", "count", "result_reserved_bytes"))
        or value["campaign_id"] != policy["campaign_id"]
        or type(value["count"]) not in INTEGER_TYPES
        or type(value["result_reserved_bytes"]) not in INTEGER_TYPES
        or not (1 if marker else 0) <= value["count"] <= policy["attempt_ceiling"]
        or not (1 if marker else 0)
        <= value["result_reserved_bytes"]
        <= policy["result_ceiling_bytes"]
    ):
        raise ValueError("reservation_fresh_counter_integrity")


def counter_shape(value, manifest=None):
    if manifest is not None and manifest["schema_version"] == 2:
        return fresh_shape(value, manifest)
    # Current cumulative policy floor; never accept rollback to the old baseline.
    # A retained journal parses immutable historical counters without consulting
    # today's policy. Live state separately enforces the effective ceiling.
    shape(value, 32, 3088056320,
          RESULT_POLICY_V20_BYTES if manifest is not None else MAX_POLICY_BYTES)


def marker_shape(value, manifest=None):
    if manifest is not None and manifest["schema_version"] == 2:
        return fresh_shape(value, manifest, True)
    # Retained native-v1 jobs predate the current policy. Preserve their markers
    # starting at the first post-reservation22 /1,745,879,040 values. The
    # unincremented policy baseline is never a valid attempt-reserved marker.
    shape(value, 22, 1745879040,
          RESULT_POLICY_V20_BYTES if manifest is not None else MAX_POLICY_BYTES)


def open_lock(root):
    safe(root, True)
    if os.name != "nt":
        parent = os.path.dirname(root)
        while True:
            info = os.lstat(parent)
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid not in (0, os.getuid())
                or info.st_mode & 18
            ):
                raise ValueError("reservation_untrusted_ancestor")
            next_parent = os.path.dirname(parent)
            if next_parent == parent:
                break
            parent = next_parent
    for name in ("sim-mcp-v2-jobs", JOBS, REGISTRY):
        safe(os.path.join(root, name), True)
    path = os.path.join(root, "run.lock")
    before = safe(path)
    fd = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
    try:
        if identity(os.fstat(fd)) != identity(before):
            raise ValueError("reservation_lock_drift")
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if identity(safe(path)) != identity(before):
            raise ValueError("reservation_lock_drift")
        return fd
    except Exception:
        os.close(fd)
        raise


def paths(root, operation_id):
    if not matches(ID, operation_id):
        raise ValueError("reservation_operation_id")
    record = os.path.join(root, JOBS, operation_id)
    safe(record, True)
    work = os.path.join(record, "work")
    safe(work, True)
    return work


def transaction(work, root, operation_id, counter, manifest=None):
    intent_path = os.path.join(work, "reservation-intent.json")
    receipt_path = os.path.join(work, "reservation-receipt.json")
    has_intent, has_receipt = os.path.lexists(intent_path), os.path.lexists(receipt_path)
    if not has_intent:
        if has_receipt:
            raise ValueError("reservation_receipt_without_intent")
        return None
    intent = read(intent_path)
    if (
        not isinstance(intent, dict)
        or set(intent) != set(("schema_version", "operation_id", "binding", "before", "after"))
        or type(intent["schema_version"]) is not int
        or intent["schema_version"] != 1
        or intent["operation_id"] != operation_id
    ):
        raise ValueError("reservation_intent_identity")
    check_binding(root, intent["binding"])
    before, after = intent["before"], intent["after"]
    counter_shape(before, manifest)
    counter_shape(after, manifest)
    if (
        after["count"] != before["count"] + 1
        or after["result_reserved_bytes"]
        != before["result_reserved_bytes"] + intent["binding"]["reserve_bytes"]
    ):
        raise ValueError("reservation_intent_delta")
    marker = read(os.path.join(work, "attempt-reserved"))
    if marker != after:
        raise ValueError("reservation_marker_binding")
    if (
        after["count"] > counter["count"]
        or after["result_reserved_bytes"] > counter["result_reserved_bytes"]
    ):
        raise ValueError("reservation_unreconciled_counter")
    receipt = None
    if has_receipt:
        receipt = read(receipt_path)
        if canonical(receipt) != canonical(receipt_for(intent)):
            raise ValueError("reservation_receipt_binding")
    return intent, receipt


def receipt_for(intent):
    return {
        "schema_version": 1,
        "operation_id": intent["operation_id"],
        "intent_sha256": digest(canonical(intent)),
        "after": intent["after"],
        "status": "RESERVATION_COMMITTED_NOT_DISPATCHED",
    }


def identity_manifest(root, binding):
    # Operator-provisioned immutable migration anchor, never created by this asset.
    value = read(os.path.join(root, REGISTRY, "manifest.json"))
    seal_path = os.path.join(root, REGISTRY, "legacy-seal.json")
    if os.path.lexists(seal_path):
        seal = read(seal_path)
        if (
            not isinstance(seal, dict)
            or set(seal) != set(("schema_version", "prior_anchor_sha256", "anchor", "plan_sha256"))
            or type(seal["schema_version"]) is not int
            or seal["schema_version"] != 1
            or not matches(HASH, seal["plan_sha256"])
            or seal["prior_anchor_sha256"] != digest(canonical(value))
            or not isinstance(seal["anchor"], dict)
            or value.get("legacy_operation_ids") != []
            or dict(seal["anchor"], legacy_operation_ids=[]) != value
        ):
            raise ValueError("reservation_legacy_classification_seal")
        value = seal["anchor"]
    if (
        not isinstance(value, dict)
        or set(value)
        != set(
            (
                "schema_version",
                "root_sha256",
                "resource_domain_sha256",
                "ledger_ref",
                "baseline",
                "legacy_operation_ids",
            )
        )
        | (set(("policy",)) if value.get("schema_version") == 2 else set())
        or type(value["schema_version"]) is not int
        or value["schema_version"] not in (1, 2)
        or value["root_sha256"] != binding["root_sha256"]
        or value["resource_domain_sha256"] != binding["resource_domain_sha256"]
        or value["ledger_ref"] != LEDGER
        or digest(canonical(value)) != binding["identity_manifest_sha256"]
    ):
        raise ValueError("reservation_identity_manifest_binding")
    if value["schema_version"] == 2:
        policy = value["policy"]
        if (
            not isinstance(policy, dict)
            or set(policy) != set(("campaign_id", "attempt_ceiling", "result_ceiling_bytes"))
            or not isinstance(policy["campaign_id"], STRING_TYPES)
            or not matches(ID, policy["campaign_id"])
            or type(policy["attempt_ceiling"]) not in INTEGER_TYPES
            or type(policy["result_ceiling_bytes"]) not in INTEGER_TYPES
            or not 1 <= policy["attempt_ceiling"] <= CEILING_COUNT
            or not 1 <= policy["result_ceiling_bytes"] <= MAX_POLICY_BYTES
            or value["baseline"]
            != {"campaign_id": policy["campaign_id"], "count": 0, "result_reserved_bytes": 0}
            or value["legacy_operation_ids"] != []
        ):
            raise ValueError("reservation_fresh_policy_binding")
    if value["schema_version"] == 1:
        counter_shape(value["baseline"])
    else:
        counter_shape(value["baseline"], value)
    if value["baseline"]["result_reserved_bytes"] != expected_bytes(
        value["baseline"]["count"], [], value
    ):
        raise ValueError("reservation_migration_baseline")
    ids = value["legacy_operation_ids"]
    if (
        not isinstance(ids, list)
        or len(ids) > 2048
        or len(canonical(value)) > LIMIT
        or any(not matches(ID, op) for op in ids)
        or sorted(set(ids)) != ids
    ):
        raise ValueError("reservation_legacy_identity_allowlist")
    return value


def effective_policy(root, manifest):
    """Read explicit retained upgrade; historical/fresh operator limits stay intact.

    The immutable receipt is provisioned only by the account-owner CLI after a
    locked conservation/snapshot check. It does not grant EDA execution authority.
    """
    path = os.path.join(root, REGISTRY, RESULT_POLICY_FILE)
    v7 = os.path.join(root, REGISTRY, RESULT_POLICY_V7_FILE)
    v8 = os.path.join(root, REGISTRY, RESULT_POLICY_V8_FILE)
    v9 = os.path.join(root, REGISTRY, RESULT_POLICY_V9_FILE)
    v10 = os.path.join(root, REGISTRY, RESULT_POLICY_V10_FILE)
    v11 = os.path.join(root, REGISTRY, RESULT_POLICY_V11_FILE)
    v12 = os.path.join(root, REGISTRY, RESULT_POLICY_V12_FILE)
    v13 = os.path.join(root, REGISTRY, RESULT_POLICY_V13_FILE)
    v14 = os.path.join(root, REGISTRY, RESULT_POLICY_V14_FILE)
    v15 = os.path.join(root, REGISTRY, RESULT_POLICY_V15_FILE)
    v16 = os.path.join(root, REGISTRY, RESULT_POLICY_V16_FILE)
    v17 = os.path.join(root, REGISTRY, RESULT_POLICY_V17_FILE)
    v18 = os.path.join(root, REGISTRY, RESULT_POLICY_V18_FILE)
    v19 = os.path.join(root, REGISTRY, RESULT_POLICY_V19_FILE)
    v20 = os.path.join(root, REGISTRY, RESULT_POLICY_V20_FILE)
    if manifest["schema_version"] == 2:
        siblings = (path, v7, v8, v9, v10, v11, v12, v13, v14, v15, v16, v17, v18, v19, v20)
        if any(os.path.lexists(p) for p in siblings):
            raise ValueError("reservation_retained_policy_on_fresh_domain")
        return manifest["policy"]
    if os.path.lexists(v20) and not os.path.lexists(v19):
        raise ValueError("reservation_retained_v20_predecessor")
    if os.path.lexists(v19) and not os.path.lexists(v18):
        raise ValueError("reservation_retained_v19_predecessor")
    if os.path.lexists(v18) and not os.path.lexists(v17):
        raise ValueError("reservation_retained_v18_predecessor")
    if os.path.lexists(v17) and not os.path.lexists(v16):
        raise ValueError("reservation_retained_v17_predecessor")
    if os.path.lexists(v16) and not os.path.lexists(v15):
        raise ValueError("reservation_retained_v16_predecessor")
    if os.path.lexists(v15) and not os.path.lexists(v14):
        raise ValueError("reservation_retained_v15_predecessor")
    if os.path.lexists(v14) and not os.path.lexists(v13):
        raise ValueError("reservation_retained_v14_predecessor")
    if os.path.lexists(v13) and not os.path.lexists(v12):
        raise ValueError("reservation_retained_v13_predecessor")
    if os.path.lexists(v12) and not os.path.lexists(v11):
        raise ValueError("reservation_retained_v12_predecessor")
    if os.path.lexists(v11) and not os.path.lexists(v10):
        raise ValueError("reservation_retained_v11_predecessor")
    if os.path.lexists(v10) and not os.path.lexists(v9):
        raise ValueError("reservation_retained_v10_predecessor")
    if os.path.lexists(v9) and not os.path.lexists(v8):
        raise ValueError("reservation_retained_v9_predecessor")
    if os.path.lexists(v8) and not os.path.lexists(v7):
        raise ValueError("reservation_retained_v8_predecessor")
    policy = {"attempt_ceiling": CEILING_COUNT, "result_ceiling_bytes": CEILING_BYTES}
    if not os.path.lexists(path):
        if os.path.lexists(v7):
            raise ValueError("reservation_retained_v7_predecessor")
        return policy
    value = read(path)
    if (
        not isinstance(value, dict)
        or set(value)
        != set(
            (
                "schema_version",
                "kind",
                "root_sha256",
                "resource_domain_sha256",
                "identity_manifest_sha256",
                "policy_sha256",
                "baseline",
                "plan_sha256",
                "operator_authority",
            )
        )
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 6
        or value["kind"] != "EXPLICIT_RETAINED_RESULT_LIMIT_16GIB"
        or value["root_sha256"] != manifest["root_sha256"]
        or value["resource_domain_sha256"] != manifest["resource_domain_sha256"]
        or value["identity_manifest_sha256"] != digest(canonical(manifest))
        or value["policy_sha256"] != RESULT_POLICY_SHA
        or not matches(HASH, value["plan_sha256"])
        or not isinstance(value["operator_authority"], STRING_TYPES)
        or not 1 <= len(value["operator_authority"]) <= 512
        or any(ord(c) < 32 for c in value["operator_authority"])
    ):
        raise ValueError("reservation_retained_policy_binding")
    counter_shape(value["baseline"])
    if (
        value["baseline"]["count"] < manifest["baseline"]["count"]
        or value["baseline"]["result_reserved_bytes"]
        < manifest["baseline"]["result_reserved_bytes"]
        or value["baseline"]["result_reserved_bytes"] > CEILING_BYTES
        or value["baseline"]["result_reserved_bytes"]
        != expected_bytes(value["baseline"]["count"], [])
    ):
        raise ValueError("reservation_retained_policy_baseline")
    policy["result_ceiling_bytes"] = MAX_POLICY_BYTES
    for version, prior, successor in (
        (7, path, v7), (8, v7, v8), (9, v8, v9), (10, v9, v10), (11, v10, v11), (12, v11, v12),
        (13, v12, v13), (14, v13, v14), (15, v14, v15), (16, v15, v16), (17, v16, v17),
        (18, v17, v18), (19, v18, v19), (20, v19, v20),
    ):
        if os.path.lexists(successor):
            retained_successor(root, manifest, prior, successor, version)
            policy["result_ceiling_bytes"] = RETAINED_SUCCESSORS[version][2]
    return policy


def retained_successor(root, manifest, prior_path, path, version):
    _, policy_sha, _, baseline, _, _ = RETAINED_SUCCESSORS[version]
    raw = read_bytes(path)
    value = json.loads(raw.decode("ascii"))
    if (
        raw != canonical(value)
        or not isinstance(value, dict)
        or set(value) != set((
            "schema_version", "kind", "root_sha256", "resource_domain_sha256",
            "identity_manifest_sha256", "prior_receipt_sha256", "policy_sha256",
            "baseline", "plan_sha256", "operator_authority",
        ))
        or type(value["schema_version"]) is not int
        or value["schema_version"] != version
        or value["kind"] != "EXPLICIT_RETAINED_RESULT_LIMIT_V%d" % version
        or value["root_sha256"] != digest(root.encode("utf-8"))
        or value["root_sha256"] != manifest["root_sha256"]
        or value["resource_domain_sha256"] != manifest["resource_domain_sha256"]
        or value["identity_manifest_sha256"] != digest(canonical(manifest))
        or value["prior_receipt_sha256"] != digest(read_bytes(prior_path))
        or value["policy_sha256"] != policy_sha
        or canonical(value["baseline"]) != canonical(baseline)
        or not matches(HASH, value["plan_sha256"])
        or not isinstance(value["operator_authority"], STRING_TYPES)
        or not 1 <= len(value["operator_authority"]) <= 512
        or any(ord(c) < 32 for c in value["operator_authority"])
    ):
        raise ValueError("reservation_retained_v%d_binding" % version)


def audit(root, counter, manifest, manifest_sha):

    records = []
    markers = []
    marker_ids = {}
    by_id = {}
    jobs = os.path.join(root, JOBS)
    names = os.listdir(jobs)
    if len(names) > 2048:
        raise ValueError("reservation_inventory_limit")
    for name in names:
        if name in ("control.lock", "active"):
            safe(os.path.join(jobs, name))
            continue
        if not matches(ID, name):
            raise ValueError("reservation_inventory_identity")
        record = os.path.join(jobs, name)
        safe(record, True)
        work = os.path.join(record, "work")
        if not os.path.lexists(work):
            continue  # Existing admitted legacy job may not have reached netlisting.
        safe(work, True)
        marker = os.path.join(work, "attempt-reserved")
        if os.path.lexists(marker):
            value = read(marker)
            marker_shape(value, manifest)
            markers.append(value)
            marker_ids[name] = value
            if (
                value["count"] > counter["count"]
                or value["result_reserved_bytes"] > counter["result_reserved_bytes"]
            ):
                raise ValueError("reservation_legacy_unreconciled")
        item = transaction(work, root, name, counter, manifest)
        if item is not None:
            records.append(item)
            by_id[name] = item[0]
    registry = os.path.join(root, REGISTRY)
    entries = os.listdir(registry)
    policy_files = (RESULT_POLICY_V7_FILE, RESULT_POLICY_V8_FILE, RESULT_POLICY_V9_FILE,
                    RESULT_POLICY_V10_FILE, RESULT_POLICY_V11_FILE, RESULT_POLICY_V12_FILE,
                    RESULT_POLICY_V13_FILE, RESULT_POLICY_V14_FILE, RESULT_POLICY_V15_FILE,
                    RESULT_POLICY_V16_FILE, RESULT_POLICY_V17_FILE, RESULT_POLICY_V18_FILE,
                    RESULT_POLICY_V19_FILE, RESULT_POLICY_V20_FILE)
    maximum_entries = 501 + sum(name in entries for name in policy_files)
    if len(entries) > maximum_entries:
        raise ValueError("reservation_identity_inventory_limit")
    indexed = {}
    for entry in entries:
        if entry in (
            "manifest.json", "legacy-seal.json", RESULT_POLICY_FILE, RESULT_POLICY_V7_FILE,
            RESULT_POLICY_V8_FILE, RESULT_POLICY_V9_FILE, RESULT_POLICY_V10_FILE,
            RESULT_POLICY_V11_FILE, RESULT_POLICY_V12_FILE, RESULT_POLICY_V13_FILE,
            RESULT_POLICY_V14_FILE, RESULT_POLICY_V15_FILE, RESULT_POLICY_V16_FILE,
            RESULT_POLICY_V17_FILE, RESULT_POLICY_V18_FILE, RESULT_POLICY_V19_FILE,
            RESULT_POLICY_V20_FILE,
        ):
            continue
        op = entry[:-5] if entry.endswith(".json") else ""
        if not matches(ID, op):
            raise ValueError("reservation_identity_inventory")
        intent = read(os.path.join(registry, entry))
        if op not in by_id or canonical(intent) != canonical(by_id[op]):
            raise ValueError("reservation_identity_record_missing_or_changed")
        if (
            intent["binding"]["identity_manifest_sha256"] != manifest_sha
            or intent["after"]["count"] <= manifest["baseline"]["count"]
        ):
            raise ValueError("reservation_identity_migration_drift")
        indexed[op] = intent
    if set(indexed) != set(by_id):
        raise ValueError("reservation_identity_seal_missing")
    legacy_ids = set(manifest["legacy_operation_ids"])
    if set(indexed).intersection(legacy_ids):
        raise ValueError("reservation_identity_class_conflict")
    covered = set()
    for op, value in marker_ids.items():
        if value["count"] > manifest["baseline"]["count"]:
            if op not in indexed and op not in legacy_ids:
                raise ValueError("reservation_post_migration_identity_missing")
            covered.add(value["count"])
    if covered != set(range(manifest["baseline"]["count"] + 1, counter["count"] + 1)):
        raise ValueError("reservation_post_migration_slot_missing")
    counts = [value["count"] for value in markers]
    if len(set(counts)) != len(counts):
        raise ValueError("reservation_duplicate_counter_slot")
    # Every legacy increment after native-v1 baseline uses128MiB. New variable
    # increments are accounted by their immutable own records, not another ledger.
    # Include unresolved own intents for conservation only; never infer completion.
    for value in markers:
        if value["result_reserved_bytes"] != expected_bytes(value["count"], records, manifest):
            raise ValueError("reservation_marker_conservation")
    for intent, receipt in records:
        for value in (intent["before"], intent["after"]):
            if value["result_reserved_bytes"] != expected_bytes(value["count"], records, manifest):
                raise ValueError("reservation_intent_conservation")
    if counter["result_reserved_bytes"] != expected_bytes(counter["count"], records, manifest):
        raise ValueError("reservation_counter_conservation")
    return records


def expected_bytes(count, records, manifest=None):
    if manifest is not None and manifest["schema_version"] == 2:
        return sum(
            intent["binding"]["reserve_bytes"]
            for intent, receipt in records
            if intent["after"]["count"] <= count
        )
    total = LEGACY_BASE_BYTES + (count - LEGACY_BASE_COUNT) * LEGACY_RESERVATION
    for intent, receipt in records:
        if intent["after"]["count"] <= count:
            total += intent["binding"]["reserve_bytes"] - LEGACY_RESERVATION
    return total


def check_ordered_slot(version, count, operation_id, amount):
    baseline = RETAINED_SUCCESSORS[version][3]
    sequence = {16: RESULT_POLICY_V16_SEQUENCE, 17: RESULT_POLICY_V17_SEQUENCE,
                18: RESULT_POLICY_V18_SEQUENCE, 19: RESULT_POLICY_V19_SEQUENCE,
                20: RESULT_POLICY_V20_SEQUENCE}[version]
    index = count - baseline["count"]
    if not 0 <= index < len(sequence) or (operation_id, amount) != sequence[index]:
        raise ValueError("reservation_retained_v%d_sequence" % version)


def state(root, binding):
    manifest = identity_manifest(root, binding)
    counter_path = os.path.join(root, LEDGER)
    if os.path.lexists(counter_path + ".ade-tmp"):
        raise ValueError("reservation_ambiguous_barrier")
    counter = read(counter_path)
    counter_shape(counter, manifest)
    policy = effective_policy(root, manifest)
    if counter["result_reserved_bytes"] > policy["result_ceiling_bytes"]:
        raise ValueError("reservation_counter_policy_capacity")
    upgrade = os.path.join(root, REGISTRY, RESULT_POLICY_FILE)
    if os.path.lexists(upgrade):
        baseline = read(upgrade)["baseline"]
        if (
            counter["count"] < baseline["count"]
            or counter["result_reserved_bytes"] < baseline["result_reserved_bytes"]
        ):
            raise ValueError("reservation_policy_consumption_rollback")
    if (
        counter["count"] < manifest["baseline"]["count"]
        or counter["result_reserved_bytes"] < manifest["baseline"]["result_reserved_bytes"]
    ):
        raise ValueError("reservation_migration_rollback")
    records = audit(root, counter, manifest, binding["identity_manifest_sha256"])
    for version in sorted(RETAINED_SUCCESSORS):
        _, _, ceiling, baseline, _, _ = RETAINED_SUCCESSORS[version]
        if policy["result_ceiling_bytes"] >= ceiling:
            if counter["count"] < baseline["count"] or (
                counter["result_reserved_bytes"] < baseline["result_reserved_bytes"]
            ):
                raise ValueError("reservation_policy_consumption_rollback")
            prefix_bytes = expected_bytes(baseline["count"], records, manifest)
            if prefix_bytes != baseline["result_reserved_bytes"]:
                raise ValueError("reservation_retained_v%d_baseline" % version)
    if policy["result_ceiling_bytes"] >= RESULT_POLICY_V16_BYTES:
        for intent, receipt in records:
            before = intent["before"]["count"]
            if before >= RESULT_POLICY_V16_BASELINE["count"]:
                version = 16
                for successor in (17, 18, 19, 20):
                    _, _, limit, baseline, _, _ = RETAINED_SUCCESSORS[successor]
                    if policy["result_ceiling_bytes"] >= limit and before >= baseline["count"]:
                        version = successor
                check_ordered_slot(version, before, intent["operation_id"],
                                   intent["binding"]["reserve_bytes"])
    return counter, records


def lookup(root, operation_id, binding):
    """Read-only, also after grant expiry. Never repairs, charges or dispatches."""
    root = os.path.abspath(root)
    check_binding(root, binding)
    fd = open_lock(root)
    try:
        work = paths(root, operation_id)
        counter, records = state(root, binding)
        item = transaction(work, root, operation_id, counter, identity_manifest(root, binding))
        if item is None:
            return None
        if item[0]["binding"] != binding:
            raise ValueError("reservation_replay_identity")
        return item[1] or {"status": "UNKNOWN_OUTCOME", "operation_id": operation_id}
    finally:
        os.close(fd)


def free_bytes(root):
    if os.name == "nt":
        import shutil

        return shutil.disk_usage(root).free
    info = os.statvfs(root)
    return info.f_bavail * info.f_frsize


class ReservationSession(object):
    """Internal owned flock for one worker lifetime; never constructed from JSON.

    The fixed provider must attest operator/trust/admission before reserving. A
    session pins the existing lock inode once and retains it through EDA/extraction.
    Public reserve/lookup callers continue using short-lived sessions. There is no
    caller flag that can skip locking and no new lock or resource domain.
    """

    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.fd = open_lock(self.root)
        self.lock_identity = identity(os.fstat(self.fd))

    def check(self):
        if self.fd is None:
            raise ValueError("reservation_session_closed")
        current = safe(os.path.join(self.root, "run.lock"))
        if (
            identity(current) != self.lock_identity
            or identity(os.fstat(self.fd)) != self.lock_identity
        ):
            raise ValueError("reservation_lock_drift")

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        self.check()
        return self

    def __exit__(self, kind, value, traceback):
        self.close()

    def reserve(self, operation_id, binding):
        self.check()
        return _reserve_held(self, operation_id, binding)

    def observe(self, binding):
        self.check()
        return state(self.root, binding)


def _reserve_held(session, operation_id, binding):
    # This accepts the actual owned session object, never a descriptor/path/flag
    # supplied by caller JSON. Closing or substituting the lock fails closed.
    if type(session) is not ReservationSession:
        raise ValueError("reservation_owned_session_required")
    session.check()
    root = session.root
    check_binding(root, binding)
    work = paths(root, operation_id)
    if operation_id in identity_manifest(root, binding)["legacy_operation_ids"]:
        raise ValueError("reservation_identity_class_conflict")
    counter, records = state(root, binding)
    existing = transaction(work, root, operation_id, counter, identity_manifest(root, binding))
    if existing is not None:
        if existing[0]["binding"] != binding:
            raise ValueError("reservation_replay_identity")
        return existing[1] or {"status": "UNKNOWN_OUTCOME", "operation_id": operation_id}
    if any(item[1] is None for item in records):
        raise ValueError("reservation_unresolved_intent")
    if os.path.lexists(os.path.join(work, "attempt-reserved")):
        raise ValueError("reservation_legacy_replay")
    if os.path.lexists(os.path.join(root, JOBS, "active")):
        raise ValueError("reservation_active_legacy_job")
    if time.time() >= binding["expires_at"]:
        raise ValueError("reservation_grant_expired")
    used_count, used_bytes, inflight = 0, 0, 0
    for intent, receipt in records:
        old = intent["binding"]
        # No terminal-worker attestation exists yet. Treat every own reservation
        # as in-flight forever; later reviewed completion must retain receipts.
        inflight += old["reserve_bytes"]
        if old["grant_sha256"] == binding["grant_sha256"]:
            if any(old[key] != binding[key] for key in GRANT_FIELDS):
                raise ValueError("reservation_grant_binding_drift")
            used_count += 1
            used_bytes += old["reserve_bytes"]
    amount = binding["reserve_bytes"]
    if (
        used_count + 1 > binding["max_attempts"]
        or used_bytes + amount > binding["max_reserved_bytes"]
    ):
        raise ValueError("reservation_grant_capacity")
    manifest = identity_manifest(root, binding)
    policy = effective_policy(root, manifest)
    if policy["result_ceiling_bytes"] == RESULT_POLICY_V16_BYTES:
        check_ordered_slot(16, counter["count"], operation_id, amount)
    elif policy["result_ceiling_bytes"] == RESULT_POLICY_V17_BYTES:
        check_ordered_slot(17, counter["count"], operation_id, amount)
    elif policy["result_ceiling_bytes"] == RESULT_POLICY_V18_BYTES:
        check_ordered_slot(18, counter["count"], operation_id, amount)
    elif policy["result_ceiling_bytes"] == RESULT_POLICY_V19_BYTES:
        check_ordered_slot(19, counter["count"], operation_id, amount)
    elif policy["result_ceiling_bytes"] == RESULT_POLICY_V20_BYTES:
        check_ordered_slot(20, counter["count"], operation_id, amount)
    if binding["max_reserved_bytes"] > policy["result_ceiling_bytes"]:
        raise ValueError("reservation_grant_policy_capacity")
    if (
        counter["count"] + 1 > policy["attempt_ceiling"]
        or counter["result_reserved_bytes"] + amount > policy["result_ceiling_bytes"]
    ):
        raise ValueError("reservation_cumulative_capacity")
    if free_bytes(root) < binding["disk_floor_bytes"] + inflight + amount:
        raise ValueError("reservation_physical_disk_floor")
    after = dict(counter)
    after["count"] += 1
    after["result_reserved_bytes"] += amount
    intent = {
        "schema_version": 1,
        "operation_id": operation_id,
        "binding": binding,
        "before": counter,
        "after": after,
    }
    counter_path = os.path.join(root, LEDGER)
    # Legacy adapter recognizes this same barrier. It must precede intent/
    # marker writes so a crash cannot be overtaken by legacy reservation.
    write_new(counter_path + ".ade-tmp", after)
    write_new(os.path.join(root, REGISTRY, operation_id + ".json"), intent)
    write_new(os.path.join(work, "reservation-intent.json"), intent)
    write_new(os.path.join(work, "attempt-reserved"), after)
    safe(counter_path)
    if os.name == "nt":
        os.replace(counter_path + ".ade-tmp", counter_path)
    else:
        os.rename(counter_path + ".ade-tmp", counter_path)
    sync_directory(os.path.dirname(counter_path))
    receipt = receipt_for(intent)
    write_new(os.path.join(work, "reservation-receipt.json"), receipt)
    return receipt


def reserve(root, operation_id, binding):
    """Internal accounting only. Caller MUST already attest authority/admission."""
    with ReservationSession(root) as session:
        return session.reserve(operation_id, binding)
