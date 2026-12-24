"""Synthetic procfs, file identities and quota records. No real privilege needed."""

from types import SimpleNamespace

import pytest

from cadence_mcp_bridge import _layout_namespace as ns

_TABLE = (
    "1 20 8:1 / / ro,nosuid,nodev - ext4 mock rw\n"
    "2 1 0:4 / /proc ro,nosuid,nodev,noexec - proc proc rw\n"
    "3 1 8:2 /job /work rw,nosuid,noexec,nodev - ext4 mock rw,usrquota\n"
    "4 1 8:3 /source /source ro,nodev,nosuid - ext4 mock rw\n"
)
_STATUS = (
    "Name:\tworker\nUid:\t7 7 7 7\nGid:\t9 9 9 9\nGroups:\t9\n"
    "CapInh:\t0000\nCapPrm:\t0000\nCapEff:\t0000\n"
)


def test_synthetic():
    ns._identity(_STATUS, 7, 9)
    ns._identity(_STATUS + "CapAmb:\t0000\n", 7, 9)
    assert len(ns._mounts(_TABLE, "/work", "8:2")) == 64


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("7 7 7 7", "7 7 0 7"),
        ("9 9 9 9", "9 9 9 1"),
        ("Groups:\t9", "Groups:\t9 1"),
        ("CapPrm:", "Missing:"),
        ("CapEff:\t0000", "CapEff:\t0080"),
        ("CapInh:\t0000", "CapInh:\t0000\nCapAmb: 1"),
        ("Groups:\t9", "Groups:\t9\nGroups:"),
        ("CapPrm:\t0000", "CapPrm:\t"),
    ],
)
def test_identity_refusal(key, bad):
    with pytest.raises(ValueError):
        ns._identity(_STATUS.replace(key, bad), 7, 9)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("/source ro", "/source rw"),
        ("/source ro", "/work/nested ro"),
        ("/source ro", "/proc/extra ro"),
        ("/source ro", "/work ro"),
        ("/work rw", "/work ro"),
        ("8:2", "8:3"),
        ("8:3 /source", "8:2 /job/alias"),
        ("8:3 /source", "8:2 /"),
        ("8:3 /source", "8:2 /job"),
        ("3 1 8:2", "1 1 8:2"),
        ("3 1 8:2", "3 7 8:2"),
        ("1 20", "1 4"),
        (" - ext4", " shared:9 - ext4"),
        ("rw,nosuid,noexec", "rw,noexec"),
        ("rw,nosuid,noexec", "rw,nosuid"),
        ("noexec,nodev", "noexec"),
        ("ext4 mock rw,usrquota", "tmpfs mock rw,size=12"),
        ("/job /work", "/../job /work"),
        ("/job /work", r"/a\040b /work"),
        ("/proc ro", "/other ro"),
        ("proc proc", "ext4 proc"),
        ("/source ro", "/source ro,rw"),
        ("8:1 / / ", "8:1 / /absent "),
    ],
)
def test_mount_refusal(old, new):
    with pytest.raises(ValueError):
        ns._mounts(_TABLE.replace(old, new), "/work", "8:2")


def _quota():
    return ns._Dqblk(8, 0, 4100, 22, 0, 12, 0, 0, 63)


def test_increment():
    found = ns._limits(_quota(), 4096, 10, 4096, 12)
    assert found == dict(
        admission=False, hard_quota_bytes=4096, hard_inodes=12, uid_space_delta=4, uid_inode_delta=2
    )


@pytest.mark.parametrize(
    ("attr", "invalid"),
    [
        ("bhard", 0),
        ("bhard", 9),
        ("bhard", 7),
        ("ihard", 0),
        ("ihard", 23),
        ("space", 4095),
        ("space", 8193),
        ("inodes", 9),
        ("inodes", 23),
        ("valid", 14),
        ("valid", 13),
        ("valid", 11),
        ("valid", 7),
    ],
)
def test_quota_refusal(attr, invalid):
    q = _quota()
    setattr(q, attr, invalid)
    with pytest.raises(ValueError):
        ns._limits(q, 4096, 10, 4096, 12)


def _noop():
    return None


@pytest.mark.parametrize("case", ["valid", "unlocked", "source", "table", "identity"])
def test_inside(monkeypatch, case):
    state = iter([_TABLE, _TABLE + "\n" if case == "table" else _TABLE])
    monkeypatch.setattr(ns, "_read", lambda p: _STATUS if p.endswith("status") else next(state))
    info = SimpleNamespace(st_uid=7, st_dev=11, st_mode=0o40700)
    monkeypatch.setattr(ns, "_plan_object", lambda *a: info)
    monkeypatch.setattr(
        ns,
        "os",
        SimpleNamespace(
            major=lambda _: 8,
            minor=lambda _: 2,
            statvfs=lambda path: SimpleNamespace(
                f_flag=int(path == "/source" and case != "source")
            ),
        ),
    )
    guard = _noop if case != "unlocked" else lambda: False
    args = (7, 9, "/work", (11, 1), {"/source": (11, 1) if case == "identity" else (1, 3)}, guard)
    if case == "valid":
        assert ns.observe_namespace(*args)["admission"] is False
    else:
        with pytest.raises(ValueError):
            ns.observe_namespace(*args)


@pytest.mark.parametrize("case", ["valid", "device", "drift", "error", "unlocked"])
def test_supervisor(monkeypatch, case):
    root = SimpleNamespace(st_mode=0o060600, st_rdev=22, st_uid=0)
    dev = 88 if case == "device" else 22
    checks = iter([None, False if case == "unlocked" else None])
    machine = SimpleNamespace(
        lstat=lambda p: root,
        path=SimpleNamespace(realpath=lambda p: p, samestat=lambda a, b: case != "drift"),
    )
    seen = []

    def kernel(command, path, uid, dest):
        seen.append((command.value & 0xFFFFFFFF, path, uid))
        ns.ctypes.memmove(dest, ns.ctypes.byref(_quota()), ns.ctypes.sizeof(ns._Dqblk))
        return -1 if case == "error" else 0

    monkeypatch.setattr(ns, "os", machine)
    monkeypatch.setattr(ns.ctypes, "CDLL", lambda _: SimpleNamespace(quotactl=kernel))
    args = ("/dev/mock", dev, 7, 4096, 10, 4096, 12, lambda: next(checks))
    if case == "valid":
        assert ns.observe_quota(*args)["admission"] is False
        assert seen == [(0x80000700, b"/dev/mock", 7)]
    else:
        with pytest.raises(ValueError):
            ns.observe_quota(*args)
