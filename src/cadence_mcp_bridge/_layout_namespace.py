"""Kernel observations for an isolated Linux layout worker and its supervisor.

Python 2.6 compatible. Two observers, no commands, activation or mutation.
Install only under authenticated site custody. Never accept any of these
arguments over a worker protocol. The quota observer stays outside the worker.
"""

# mypy: ignore-errors
# ruff: noqa: UP004, UP024, B904
import ctypes
import hashlib
import os
import re
import stat


def _require(value):
    if not value:
        raise ValueError("layout_isolation_unverified")


def _positive(n):
    return type(n).__name__ in ("int", "long") and 0 < n < 1 << 63


def _canonical(path):
    _require(re.match(r"^/[A-Za-z0-9_.+/-]*\Z", path))
    _require(path == "/" or all(s not in ("", ".", "..") for s in path[1:].split("/")))


def _read(path):
    with open(path, "rb") as stream:
        raw = stream.read(131073)
    _require(raw.endswith(b"\n") and len(raw) <= 131072 and b"\0" not in raw)
    return raw.decode("ascii")


def _identity(status, uid, gid):
    _require(_positive(uid) and _positive(gid))
    seen = {}
    names = ("Uid", "Gid", "Groups", "CapInh", "CapEff", "CapPrm", "CapAmb")
    for line in status.splitlines():
        key, sep, row = line.partition(":")
        if key in names:
            _require(sep and key not in seen)
            seen[key] = row.split()
    _require(seen.get("Uid") == [str(uid)] * 4 and seen.get("Gid") == [str(gid)] * 4)
    _require(seen.get("Groups") in ([], [str(gid)]))
    for key in names[3:]:
        if key != "CapAmb" or key in seen:
            value = seen.get(key, [])
            _require(len(value) == 1 and re.match(r"^0+\Z", value[0]))


def _below(path, directory):
    return path == directory or directory == "/" or path.startswith(directory + "/")


def _mounts(body, work, device):
    """Require a private tree and exactly one writable, dedicated job mount."""
    _canonical(work)
    _require(work != "/" and not _below(work, "/proc") and not _below(work, "/dev"))
    mounts = {}
    ids = set()
    writable = []
    on_device = {}
    for line in body.splitlines():
        row = line.split()
        # Reject all optional propagation tags, stacked targets, escaping
        # and unknown formats instead of guessing which mount is effective.
        _require(len(row) == 10 and row[6] == "-" and len(mounts) < 512)
        number, parent, dev, origin, target, options, _, kind, source, superopts = row
        _canonical(target)
        _canonical(origin)
        _require(re.match(r"^[1-9][0-9]*\Z", number) and number not in ids)
        _require(re.match(r"^[1-9][0-9]*\Z", parent) and number != parent)
        _require(target not in mounts and re.match(r"^[0-9]+:[0-9]+\Z", dev))
        flags = set(options.split(","))
        if dev == device:
            on_device[target] = origin
        _require("nosuid" in flags and len(flags & set(("rw", "ro"))) == 1)
        if "rw" in flags:
            writable.append(target)
            _require(target == work and dev == device and kind in ("ext3", "ext4"))
            _require(set(("noexec", "nodev")).issubset(flags))
            _require("rw" in superopts.split(",") and "ro" not in superopts.split(","))
        else:
            _require(not _below(target, work))
            # The operator supplies only the individually verified minimal
            # character devices. No writable devtmpfs or block-device tree.
            _require("nodev" in flags or target in ("/dev/null", "/dev/urandom", "/dev/zero"))
        if kind == "proc" or _below(target, "/proc"):
            _require(kind == "proc" and target == "/proc" and origin == "/")
        ids.add(number)
        mounts[target] = (number, parent)
    _require(writable == [work] and "/" in mounts and "/proc" in mounts)
    _require(mounts["/"][1] not in ids)
    for target, origin in on_device.items():
        if target != work:
            _require(not _below(origin, on_device[work]) and not _below(on_device[work], origin))
    for name, pair in mounts.items():
        if name != "/":
            parent = max((p for p in mounts if p != name and _below(name, p)), key=len)
            _require(mounts[parent][0] == pair[1])
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def _plan_object(path, pin):
    _canonical(path)
    _require(os.path.realpath(path) == path)
    s = os.lstat(path)
    _require(stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode))
    _require((s.st_dev, s.st_ino) == pin)
    return s


def observe_namespace(uid, gid, work, work_identity, protected, guard):
    """Inside the isolated worker. The protected map contains (device, inode) pins.

    The supervisor must bind the namespace, mount table and object set before
    accepting children. Recheck at entry, before and after each child, and exit.
    """
    _require(callable(guard) and guard() is None and 0 < len(protected) <= 2048)
    _identity(_read("/proc/self/status"), uid, gid)
    s = _plan_object(work, work_identity)
    _require(stat.S_ISDIR(s.st_mode) and s.st_uid == uid and stat.S_IMODE(s.st_mode) == 448)
    device = str(os.major(s.st_dev)) + ":" + str(os.minor(s.st_dev))
    mounts = _read("/proc/self/mountinfo")
    fingerprint = _mounts(mounts, work, device)
    _require(not (os.statvfs(work).f_flag & 1))
    for path, pin in protected.items():
        _require(not _below(path, work) and not _below(work, path))
        _require(pin != work_identity)
        _plan_object(path, pin)
        _require(os.statvfs(path).f_flag & 1)
    _require(_read("/proc/self/mountinfo") == mounts)
    _identity(_read("/proc/self/status"), uid, gid)
    _require(guard() is None)
    return dict(
        admission=False,
        mounts_sha256=fingerprint,
        protected_count=len(protected),
        worker_uid=uid,
        device_id=s.st_dev,
    )


class _Dqblk(ctypes.Structure):
    # Linux generic quota ABI. Never use this for XFS quota operations.
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in ("bhard", "bsoft", "space", "ihard", "isoft", "inodes", "btime", "itime")
    ] + [("valid", ctypes.c_uint32)]


def _limits(dq, base_bytes, base_inodes, hard_bytes, hard_inodes):
    for n in (base_bytes, base_inodes):
        _require(type(n).__name__ in ("int", "long") and 0 <= n < 1 << 63)
    _require(_positive(hard_bytes) and _positive(hard_inodes))
    _require(dq.valid & 15 == 15)
    _require(0 < dq.bhard * 1024 - base_bytes == hard_bytes)
    _require(0 < dq.ihard - base_inodes == hard_inodes)
    _require(base_bytes <= dq.space <= dq.bhard * 1024)
    _require(base_inodes <= dq.inodes <= dq.ihard)
    return dict(
        admission=False,
        hard_quota_bytes=hard_bytes,
        hard_inodes=hard_inodes,
        uid_space_delta=dq.space - base_bytes,
        uid_inode_delta=dq.inodes - base_inodes,
    )


def observe_quota(device, device_id, uid, base_bytes, base_inodes, hard_bytes, hard_inodes, guard):
    """Supervisor only. Read Q_GETQUOTA for a locked, dedicated ext volume.

    base_* are the sealed pre-job UID readings. hard_* are the expected
    incremental limits, after rounding down to the available quota units.
    """
    _require(callable(guard) and guard() is None)
    _require(_positive(uid) and uid < 1 << 31 and _positive(device_id))
    _canonical(device)
    _require(device.startswith("/dev/") and os.path.realpath(device) == device)
    before = os.lstat(device)
    _require(stat.S_ISBLK(before.st_mode) and before.st_rdev == device_id)
    _require(before.st_uid == 0)
    op = ctypes.CDLL(None).quotactl
    op.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(_Dqblk)]
    op.restype = ctypes.c_int
    out = _Dqblk()
    # QCMD(Q_GETQUOTA, USRQUOTA). No quota setting operation.
    _require(op(ctypes.c_int(0x80000700), device.encode("ascii"), uid, ctypes.byref(out)) == 0)
    after = os.lstat(device)
    _require(os.path.samestat(before, after) and after.st_rdev == device_id)
    _require(guard() is None)
    result = _limits(out, base_bytes, base_inodes, hard_bytes, hard_inodes)
    result.update(worker_uid=uid, device_id=device_id)
    return result
