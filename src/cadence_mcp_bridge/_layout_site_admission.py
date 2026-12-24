"""Opt-in gate for isolated owned/Assura workers. Python 2.6, verified site only.

The site loader authenticates the retained native modules and the combined
guest_asset() before constructing LayoutAdmission. No wire-selected modules,
paths, observations, approval receipts, capacity overrides or ledger writes.
"""

# mypy: ignore-errors
# ruff: noqa: UP004, F821
# The fixed packaging function prepends _layout_occupancy, including measure,
# _visit and its bounds. This fragment by itself cannot create an admission.
import hashlib
import json
import os
import re
import stat
import time
import uuid
from contextlib import contextmanager

_JOB_TREES = ("native-mcp-v1-jobs", "sim-mcp-v2-jobs")
_POLICY = (
    "scope_sha256",
    "authority_sha256",
    "runtime_sha256",
    "resource_domain_sha256",
    "ledger_sha256",
    "siblings_sha256",
    "history_sha256",
    "additional_reserved_bytes",
    "campaign_limit_bytes",
    "prior_used_bytes",
    "max_job_bytes",
    "volume_bytes",
    "expires_unix",
    "trees",
)


def _require(ok):
    if not ok:
        raise ValueError("layout_site_admission_rejected")


def _count(n):
    _require(type(n).__name__ in ("int", "long") and 0 <= n < 1 << 63)
    return n


def _digest(obj):
    value = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def _inside(path, root):
    return path.startswith(root + os.sep)


def _trees(root, rows):
    _require(type(rows) is list and 1 <= len(rows) <= 256)
    roots = [os.path.join(root, x) for x in _JOB_TREES]
    campaigns = []
    seen = []
    for kind, path in rows:
        _require(kind in ("campaign", "outside", "owned") and len(path) <= 1024)
        _require(_inside(path, root) and os.path.realpath(path) == path)
        _require(path not in roots and path not in seen)
        _require(not any(_inside(path, p) or _inside(p, path) for p in seen))
        _require((kind == "owned") == any(_inside(path, p) for p in roots))
        if kind == "campaign":
            campaigns.append(path)
        seen.append(path)
    _require(len(campaigns) == 1)
    return campaigns[0]


def _volume(storage, path):
    io = storage.PosixIO()
    fd = io.root(path)
    try:
        info = os.fstat(fd)
        _require(io.canonical_root(fd) == path and stat.S_ISDIR(info.st_mode))
        _require(info.st_uid == os.getuid() and not info.st_mode & 63)
        fs = os.fstatvfs(fd)
        unit = _count(fs.f_frsize)
        free = _count(fs.f_bfree) * unit
        available = _count(fs.f_bavail) * unit
        total = _count(fs.f_blocks) * unit
        _require(0 <= available <= free <= total and total > 0)
        return (info.st_dev, info.st_ino, total), available, free
    finally:
        os.close(fd)


class _Lease(object):
    """One borrowed native gate. Never replace its scanner or its session methods."""

    def __init__(self, site, session, packet, start):
        self.site, self.session, self.packet = site, session, packet
        self.gate = site.gate
        self.wire, self.start = _digest(packet), start
        self.seconds = _count(packet["timeout_ms"]) / 1000.0
        self.limit = _count(packet["disk_bytes"])
        _require(0 < self.seconds < 60 and self.limit > 0)
        common = ("scope_sha256", "timeout_ms", "disk_bytes")
        if "layout" in packet:
            extra = ("layout", "revision_id", "write_sha256", "read_sha256", "materialization")
            self.labels = ("layout",)
        else:
            extra = ("request",)
            _require(packet["request"]["kind"] in ("drc", "lvs"))
            self.labels = ("assura", "assura-export")
        _require(set(packet) == set(common + extra))
        self.job = site.resolve(session, packet)
        self.paths = _digest(self.job.paths)
        self.worker = self.job.eda
        p = self.job.policy
        _require(set(p) == set(_POLICY))
        for key in _POLICY:
            if key.endswith("_sha256"):
                _require(re.match(r"^[0-9a-f]{64}\Z", p[key]) and p[key] != "0" * 64)
            elif key != "trees":
                _count(p[key])
        _require(p["runtime_sha256"] == self.gate.runtime_sha)
        _require(p["scope_sha256"] == packet["scope_sha256"] == _digest(self.job.scope))
        _require(p["authority_sha256"] == self.job.scope["authority_sha256"])
        _require(self.limit <= p["max_job_bytes"] <= p["campaign_limit_bytes"])
        _require(self.job.session is session and self.job.eda.gate is self.gate)
        self.policy, self.pin = p, _digest(p)
        self.campaign = _trees(self.gate.root, p["trees"])
        for key in ("root", "library") if "layout" in packet else ("root",):
            path = self.job.paths[key]
            _require(_inside(path, self.campaign) and os.path.realpath(path) == path)
        self.counter = None
        self.fixed = None
        self.previous = p["prior_used_bytes"]

    def guard(self):
        g, p = self.gate, self.policy
        self.session.check()
        _require(self.session.root == g.root and self.site.gate is g)
        _require(g.runtime_sha == p["runtime_sha256"])
        _require(_digest(g.profile) == g.registration["environment_sha256"])
        _require(self.job.session is self.session and self.job.eda is self.worker)
        _require(self.worker.gate is g and _digest(self.job.paths) == self.paths)
        _require(_digest(self.job.policy) == self.pin == _digest(p))
        _require(g.activation() is None)
        _require(
            _digest(self.job.guard())
            == _digest(
                dict(
                    history_sha256=p["history_sha256"],
                    siblings_sha256=p["siblings_sha256"],
                    hard_quota_bytes=self.limit,
                    additional_reserved_bytes=p["additional_reserved_bytes"],
                )
            )
        )
        if self.counter is not None:
            live = g.accounting.read(os.path.join(g.root, g.accounting.LEDGER))
            _require(_digest(live) == self.counter)
        self.session.check()
        self.remaining()

    def remaining(self):
        elapsed = os.times()[4] - self.start
        _require(0 <= elapsed < self.seconds)
        remaining = min(self.seconds - elapsed, self.policy["expires_unix"] - time.time())
        _require(remaining > 0)
        return remaining

    def ledger(self):
        g, p = self.gate, self.policy
        root, binding, user, uid = g.confirmation.domain(g.profile, g.anchor)
        _require(root == g.root and uid == os.getuid() and _JOB_TREES[0] == g.accounting.JOBS)
        _require(binding["resource_domain_sha256"] == p["resource_domain_sha256"])
        _require(binding["identity_manifest_sha256"] == g.anchor)
        anchor = g.accounting.identity_manifest(root, binding)
        policy = g.accounting.effective_policy(root, anchor)
        counter, records = self.session.observe(binding)
        ordered = sorted(records, key=lambda item: item[0]["operation_id"])
        _require(_digest([anchor, policy, counter, ordered]) == p["ledger_sha256"])
        _require(all(receipt is not None for intent, receipt in ordered))
        self.counter = _digest(counter)
        self.reserved = _count(counter["result_reserved_bytes"])
        self.ceiling = _count(policy["result_ceiling_bytes"])
        _require(self.ceiling == g.profile["limits"]["result_reserved_bytes"])
        self.promises = p["additional_reserved_bytes"] + sum(
            _count(intent["binding"]["reserve_bytes"]) for intent, receipt in ordered
        )
        # An unresolved legacy worker or unreadable job root cannot be admitted.
        io = g.storage.PosixIO()
        fd = io.root(os.path.join(root, g.accounting.JOBS))
        try:
            _require("active" not in io.names(fd))
        finally:
            os.close(fd)
        self.guard()

    def probe(self):
        g = self.gate
        env = hashlib.sha256(g.profile_raw).hexdigest()
        _require(env == g.registration["environment_sha256"])
        _require(_digest(g.profile) == env)
        nonce = uuid.uuid4().hex
        probe = g.probe.observe(g.profile, env, g.probe_sha, nonce)
        _require(probe["nonce"] == nonce and probe["profile_sha256"] == env)
        _require(probe["probe_sha256"] == g.probe_sha and probe["root_containment"] is True)
        _require(probe["workspace_writable"] is True and probe["protected_roots_disjoint"] is True)

    def supplemental(self):
        # Reuse the pinned visitor and a single extra bounded stream across ALL
        # registered supplemental roots. No per-directory restart or unbounded list.
        storage = self.gate.storage
        io = storage.PosixIO()
        left = [PAGE_NODES * MAX_PAGES]
        immutable = hashlib.sha256()
        current = hashlib.sha256()
        totals = dict(owned=0, outside=0, campaign=0, sparse=0)
        for kind, path in self.policy["trees"]:
            fd = io.root(os.path.dirname(path))
            entries = _visit(storage, io, fd, os.path.basename(path), kind, 0, False, 0, left)
            try:
                for row in entries:
                    if left[0] % PAGE_NODES == 0:
                        self.guard()
                    if kind == "campaign":
                        _require(not row[4])  # no cross-campaign hard links
                        totals["sparse"] += max(0, row[2] - row[3])
                        current.update(row[7])
                    else:
                        immutable.update(row[7])
                    totals[kind] += max(row[2], row[3])
            finally:
                try:
                    entries.close()
                finally:
                    os.close(fd)
        self.guard()
        return totals, immutable.hexdigest(), current.hexdigest()

    def observe(self):
        self.guard()
        g = self.gate
        _require(_digest(self.packet) == self.wire)
        _require(_digest(self.job.scope) == self.policy["scope_sha256"])
        self.ledger()
        jobs = measure(g.storage, g.root, self.guard)
        _require(jobs["admission"] is False and jobs["passes"] == 2)
        _require(jobs["pages"] == (jobs["nodes"] + PAGE_NODES - 1) // PAGE_NODES)
        _require(1 <= jobs["pages"] <= MAX_PAGES)
        first = self.supplemental()
        _require(first == self.supplemental())
        totals, retained, campaign = first
        self.ledger()
        root, free, unused = _volume(g.storage, g.root)
        volume, destination_free, raw_free = _volume(g.storage, self.campaign)
        capacity = self.policy["volume_bytes"]
        used = totals["campaign"]
        if root[0] != volume[0]:
            # Dedicated volume only. Include filesystem overhead and staged files.
            _require(capacity >= volume[2])
            _require(capacity - raw_free >= used - totals["sparse"])
            used = capacity - raw_free + totals["sparse"]
        else:
            _require(capacity == 0)
        fixed = (_digest(jobs), retained, root, volume)
        if self.fixed is None:
            self.fixed = fixed
            _require(used == self.previous)
        _require(fixed == self.fixed and used >= self.previous)
        self.previous = used
        limits = g.profile["limits"]

        def floor(size):
            portion = (_count(limits["disk_floor_percent"]) * size + 99) // 100
            return max(portion, _count(limits["disk_floor_bytes"]))

        committed = (
            max(
                jobs["logical_bytes"],
                jobs["allocated_bytes"],
                self.reserved + jobs["layout_upper_bytes"] + totals["owned"],
            )
            + totals["outside"]
            + used
        )
        available = min(
            free - floor(root[2]) - self.promises,
            destination_free - floor(volume[2]),
            self.ceiling - committed - self.policy["additional_reserved_bytes"],
            self.policy["campaign_limit_bytes"] - used,
        )
        self.guard()
        _require(_digest(self.packet) == self.wire)
        _require(_digest(self.job.scope) == self.policy["scope_sha256"])
        return used - self.policy["prior_used_bytes"], available

    def check(self):
        delta, available = self.observe()
        _require(0 <= delta < self.limit and available >= self.limit - delta)

    def program(self, session, journal, argv, label, seconds, limit):
        _require(session is self.session and self.job.eda.gate is self.gate)
        _require(label in self.labels)
        _require(0 < seconds <= 60 and 0 < _count(limit) <= self.limit)
        self.check()
        self.worker.program(session, journal, argv, label, min(seconds, self.remaining()), limit)

    def live(self):
        self.guard()
        live = self.job.observe()
        _require(_count(live["hard_quota_bytes"]) == self.limit)
        _require(_count(live["used_bytes"]) <= self.limit)
        return live

    @contextmanager
    def run(self):
        self.guard()
        self.probe()
        self.check()
        succeeded = False
        delta = None
        # A rejected duplicate must never finalize an earlier attempt.
        _require(self.job.begin() is None)
        try:
            self.check()
            yield _Job(self)
            succeeded = True
        finally:
            valid = False
            try:
                delta, available = self.observe()
                _require(delta <= self.limit and available >= 0)
                valid = succeeded
            finally:
                # Uncertain usage stays unresolved. Overruns remain fully charged.
                self.session.check()
                _require(self.job.finish(valid, delta) is None)


class _Job(object):
    def __init__(self, lease):
        self.session, self.eda = lease.session, lease
        job = lease.job
        self.paths, self.scope, self.observe = job.paths, job.scope, lease.live
        if "layout" in lease.packet:
            self.job_id, self.cds, self.render = job.job_id, job.cds, job.render


class LayoutAdmission(object):
    """Only the new, independently registered worker binds site.admit to this object."""

    def __init__(self, gate, resolve):
        self.gate, self.resolve = gate, resolve
        _require((PAGE_NODES, MAX_PAGES) == (4096, 32))
        _require((MAX_DIRECTORY, MAX_LIVE_NAMES) == (8192, 32768))

    @contextmanager
    def admit(self, packet):
        start = os.times()[4]
        factory = self.gate.accounting.ReservationSession
        complete = False
        with factory(self.gate.root) as session:
            _require(type(session) is factory and session.root == self.gate.root)
            session.check()
            with _Lease(self, session, packet, start).run() as job:
                yield job
            complete = True
        _require(complete)
