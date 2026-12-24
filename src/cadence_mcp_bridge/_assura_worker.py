"""Isolated Python 2.6/3.x entry for the registered Assura adapter.

Only a verified site module can supply admission, live measurements, a retained
ReservationSession and EdaWorker. No command, path or profile arrives on stdin.
"""

# mypy: ignore-errors
# ruff: noqa: UP004, UP031
import base64
import hashlib
import json
import os
import re
import stat

LIMIT = 700 * 1024


def _canonical(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _require(condition):
    if not condition:
        raise ValueError("assura_guest_rejected")


def _integer(value):
    return type(value).__name__ in ("int", "long")


def _file(path, limit):
    _require(os.path.isabs(path) and os.path.realpath(path) == path)
    info = os.lstat(path)
    _require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit)
    if os.name == "posix":
        _require(not info.st_mode & 18)  # no group or world writes
    return info


def _verify(path, digest):
    info = _file(path, 1 << 30)
    sha = hashlib.sha256()
    with open(path, "rb") as source:
        _require(os.path.samestat(info, os.fstat(source.fileno())))
        while True:
            block = source.read(65536)
            if not block:
                break
            sha.update(block)
    _require(sha.hexdigest() == digest)


def _observe(job, packet):
    job.session.check()
    scope = job.scope
    _require(_digest(scope) == packet["scope_sha256"])
    paths = job.paths
    _require(_digest(paths) == scope["paths_sha256"])
    profile = scope["profile"]
    _require(profile["engine"] == "assura")
    _require(os.path.basename(paths["engine"]) == "assura")
    _require(os.path.basename(paths["exporter"]) == "assura-export")
    _require(paths["rsf"].endswith(".rsf"))
    root = paths["root"]
    _require(os.path.realpath(root) == root and os.path.isdir(root))
    if os.name == "posix":
        parent = os.lstat(root)
        _require(parent.st_uid == os.geteuid() and not parent.st_mode & 63)
    for name in ("engine", "exporter", "rsf"):
        _verify(paths[name], scope[name + "_sha256"])
    for name in ("deck", "options"):
        _verify(paths[name], profile[name + "_sha256"])
    live = job.observe()
    for key in ("binding", "layout_sha256", "profile", "protected_sha256", "extents_sha256"):
        _require(_canonical(live[key]) == _canonical(scope[key]))
    quota = live["hard_quota_bytes"]
    used = live["used_bytes"]
    _require(_integer(quota) and _integer(used))
    _require(0 < quota <= packet["disk_bytes"] and 0 <= used <= quota)
    return quota, used


class _Journal(object):
    def __init__(self, root, identifier):
        self.job = os.path.join(root, identifier)
        self.work = os.path.join(self.job, "work")
        os.mkdir(self.job, 448)
        os.mkdir(self.work, 448)
        self.created = os.lstat(self.job)


def _remaining(start, packet):
    elapsed = os.times()[4] - start
    _require(0 <= elapsed < packet["timeout_ms"] / 1000.0)
    return packet["timeout_ms"] / 1000.0 - elapsed


def _validate(packet):
    _require(set(packet) == set(("request", "scope_sha256", "timeout_ms", "disk_bytes")))
    _require(_integer(packet["timeout_ms"]) and 0 < packet["timeout_ms"] < 60000)
    _require(_integer(packet["disk_bytes"]) and 0 < packet["disk_bytes"] < (1 << 63))
    _require(re.match(r"^[a-f0-9]{64}\Z", packet["scope_sha256"]))
    request = packet["request"]
    _require(
        set(request)
        == set(
            (
                "binding",
                "expected_layout_sha256",
                "expected_profile_sha256",
                "kind",
                "operation_id",
                "schema_version",
            )
        )
    )
    _require(_integer(request["schema_version"]) and request["schema_version"] == 1)
    _require(request["kind"] in ("drc", "lvs"))
    _require(
        re.match(
            r"^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}\Z",
            request["operation_id"],
        )
    )
    binding = request["binding"]
    _require(
        set(binding)
        == set(
            (
                "workspace_id",
                "design_id",
                "revision_id",
                "parent_revision_id",
                "parent_revision_sha256",
                "source_baseline_sha256",
            )
        )
    )
    for key in ("workspace_id", "design_id", "revision_id", "parent_revision_id"):
        _require(re.match(r"^[a-z][a-z0-9-]{0,63}\Z", binding[key]))
    _require(binding["revision_id"] != binding["parent_revision_id"])
    for pin in (
        binding["parent_revision_sha256"],
        binding["source_baseline_sha256"],
        request["expected_layout_sha256"],
        request["expected_profile_sha256"],
    ):
        _require(re.match(r"^[a-f0-9]{64}\Z", pin) and pin != "0" * 64)


def entry(raw, admit):
    """One canonical request, one operator admission and one bounded response."""
    start = os.times()[4]
    _require(len(raw) <= 4096)
    packet = json.loads(raw.decode("ascii"))
    _require(_canonical(packet) == raw)
    _validate(packet)
    request = packet["request"]
    with admit(packet) as job:
        _require(_canonical(packet) == raw)
        scope = job.scope
        _require(_canonical(request["binding"]) == _canonical(scope["binding"]))
        _require(request["expected_layout_sha256"] == scope["layout_sha256"])
        _require(request["expected_profile_sha256"] == _digest(scope["profile"]))
        _require(request["kind"] == scope["profile"]["kind"])
        quota, used = _observe(job, packet)
        _require(used == 0)
        _remaining(start, packet)
        paths = job.paths
        journal = _Journal(paths["root"], request["operation_id"])
        result = os.path.join(journal.job, "summary.json")
        for label, argv in (
            ("assura", [paths["engine"], paths["rsf"]]),
            ("assura-export", [paths["exporter"]]),
        ):
            _require(not os.path.lexists(result))
            try:
                job.eda.program(job.session, journal, argv, label, _remaining(start, packet), quota)
            finally:
                new_quota, used = _observe(job, packet)
                _require(new_quota == quota)
                _require(os.path.samestat(journal.created, os.lstat(journal.job)))
        info = _file(result, min(used, LIMIT))
        _require(info.st_nlink == 1)
        with open(result, "rb") as source:
            _require(os.path.samestat(info, os.fstat(source.fileno())))
            report = source.read(LIMIT + 1)
        _require(len(report) == info.st_size)
        # The host checks all counts, verdicts, names and marker coordinates.
        exported = json.loads(report.decode("ascii"))
        _require(_canonical(exported["request"]) == _canonical(request))
        _require(
            set(exported)
            == set(
                (
                    "request",
                    "layout_top",
                    "schematic_top",
                    "dbu_per_um",
                    "complete",
                    "truncated",
                    "waived",
                    "verdict",
                    "counts",
                    "markers",
                    "mismatched_nets",
                    "mismatched_devices",
                    "mismatched_pins",
                )
            )
        )
        response = _canonical(
            {
                "packet_sha256": hashlib.sha256(raw).hexdigest(),
                "report_sha256": hashlib.sha256(report).hexdigest(),
                "report": base64.b64encode(report).decode("ascii"),
                "used_bytes": used,
                "hard_quota_bytes": quota,
            }
        )
    _remaining(start, packet)
    return response
