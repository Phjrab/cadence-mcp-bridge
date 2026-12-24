"""Isolated Python 2.6 copy entry. Only an authenticated site supplies programs."""

# mypy: ignore-errors
# ruff: noqa: UP004
import base64
import hashlib
import json
import os
import re
import stat


def _require(ok):
    if not ok:
        raise ValueError("owned_guest_rejected")


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _pin(value):
    _require(re.match(r"^[0-9a-f]{64}\Z", value) and value != "0" * 64)


def _integer(n):
    return type(n).__name__ in ("int", "long")


def _check(raw):
    _require(len(raw) <= 1048576)
    packet = json.loads(raw.decode("ascii"))
    _require(_json(packet) == raw)
    _require(
        set(packet)
        == set(
            (
                "scope_sha256",
                "revision_id",
                "layout",
                "materialization",
                "write_sha256",
                "read_sha256",
                "disk_bytes",
                "timeout_ms",
            )
        )
    )
    for key in ("scope_sha256", "materialization", "read_sha256"):
        _pin(packet[key])
    if packet["write_sha256"] is not None:
        _pin(packet["write_sha256"])
    _require(_integer(packet["timeout_ms"]) and 0 < packet["timeout_ms"] < 60000)
    _require(_integer(packet["disk_bytes"]) and 0 < packet["disk_bytes"] < (1 << 63))
    _require(re.match(r"^r[0-9]{4}\Z", packet["revision_id"]))
    layout = packet["layout"]
    _require(set(layout) == set(("objects",)))
    rows = layout["objects"]
    _require(type(rows) is list and len(rows) <= 512)
    fields = {
        "rect": ("layer", "box"),
        "path": ("layer", "width", "points"),
        "label": ("layer", "name", "at"),
        "via": ("variant", "at"),
        "device": ("variant", "at"),
    }
    last = ""
    for obj in rows:
        keys = fields.get(obj["kind"])
        _require(keys and set(obj) == set(("object_id", "kind") + keys))
        _require(last < obj["object_id"] and re.match(r"^[a-z][a-z0-9-]{0,63}\Z", obj["object_id"]))
        last = obj["object_id"]
        for key in keys:
            val = obj[key]
            if key == "variant":
                _require(re.match(r"^[a-z][a-z0-9-]{0,63}\Z", val))
            elif key in ("name", "layer"):
                _require(re.match(r"^[a-zA-Z][a-zA-Z0-9_#-]{0,63}\Z", val))
            elif key == "width":
                _require(_integer(val) and 0 < val <= 2147483647)
            else:
                points = val if key == "points" else [val]
                if key == "points":
                    _require(type(points) is list and 2 <= len(points) <= 64)
                for pt in points:
                    _require(type(pt) is list and len(pt) == (4 if key == "box" else 2))
                    _require(all(_integer(x) and abs(x) <= 2147483647 for x in pt))
    return packet


def _read(path, limit):
    info = os.lstat(path)
    _require(stat.S_ISREG(info.st_mode) and os.path.realpath(path) == path)
    _require(0 < info.st_size <= limit and info.st_nlink == 1)
    if os.name == "posix":
        _require(not info.st_mode & 18)
    with open(path, "rb") as f:
        _require(os.path.samestat(info, os.fstat(f.fileno())))
        data = f.read(limit + 1)
    _require(len(data) == info.st_size)
    return data


def _observe(job, raw):
    job.session.check()
    packet = _check(raw)
    scope = job.scope
    _require(_sha(_json(scope)) == packet["scope_sha256"])
    n = int(packet["revision_id"][1:])
    _require(1 <= n <= len(scope["destinations"]))
    dest = scope["destinations"][n - 1]
    body = dict(target=dest["target"], catalog=scope["catalog"], layout=packet["layout"])
    _require(_sha(_json(body)) == packet["materialization"])
    paths = job.paths
    _require(_sha(_json(paths)) == dest["paths_sha256"] and _sha(job.cds) == dest["cds_sha256"])
    _require(os.path.basename(paths["ocean"]) == "ocean")
    _require(_sha(_read(paths["ocean"], 64 << 20)) == scope["ocean_sha256"])
    for path in (paths["root"], paths["library"]):
        _require(os.path.isabs(path) and os.path.realpath(path) == path and os.path.isdir(path))
        if os.name == "posix":
            info = os.lstat(path)
            _require(info.st_uid == os.geteuid() and not info.st_mode & 18)
    cell = os.path.join(paths["library"], scope["cell"])
    live = job.observe()
    for key in (
        "authority_sha256",
        "source_sha256",
        "schematic_sha256",
        "technology_sha256",
        "rule_pack_sha256",
    ):
        _require(live[key] == scope[key])
    _require(live["materialization"] == packet["materialization"])
    _pin(live["protected_sha256"])
    if live["layout_tree_sha256"] is None:
        _require(not os.path.lexists(cell))
    else:
        _pin(live["layout_tree_sha256"])
        view = os.path.join(cell, "layout")
        _require(os.path.isdir(view) and os.path.realpath(view) == view)
    used = live["used_bytes"]
    quota = live["hard_quota_bytes"]
    _require(_integer(used) and _integer(quota) and 0 <= used <= quota <= packet["disk_bytes"])
    return dict(live)


class _Journal(object):
    def __init__(self, root):
        self.job = root
        self.work = os.path.join(root, "work")
        os.mkdir(self.job, 448)
        os.mkdir(self.work, 448)


def _remaining(start, packet):
    elapsed = os.times()[4] - start
    _require(0 <= elapsed < packet["timeout_ms"] / 1000.0)
    return packet["timeout_ms"] / 1000.0 - elapsed


def _frame(data, packet, read):
    _require(b"MCP_LAYOUT_ERROR" not in data and b"\0" not in data)
    rows = data.decode("ascii").replace("\r\n", "\n").split("\n")
    pin = packet["materialization"]
    markers = [s for s in rows if s.startswith(("MCP_", "END_LAYOUT_"))]
    if not read:
        _require(markers == ["MCP_OWNED_SAVED|" + pin])
        return markers[0]
    _require(
        markers
        == [
            "MCP_OWNED_OPEN|" + pin,
            "MCP_LAYOUT_GEOMETRY|2",
            "END_LAYOUT_GEOMETRY",
            "MCP_OWNED_END|" + pin,
        ]
    )
    first, last = rows.index(markers[0]), rows.index(markers[-1])
    for i, line in enumerate(rows):
        if line.startswith(("L|", "R|", "A|", "V|", "J|", "W|")):
            _require(first < i < last and re.match(r"^[a-zA-Z0-9_#|.+-]{1,4096}\Z", line))
        elif first < i < last:
            _require(line in markers)
    frame = "\n".join(rows[first : last + 1]).encode("ascii")
    _require(len(frame) <= 700 * 1024)
    return base64.b64encode(frame).decode("ascii")


def entry(raw, admit):
    """Site validates the complete policy and renders independently under its reservation."""
    start = os.times()[4]
    packet = _check(raw)
    create = packet["write_sha256"] is not None
    saved = None
    with admit(packet) as job:
        _require(_json(packet) == raw)
        live = _observe(job, raw)
        _require(create == (live["layout_tree_sha256"] is None))
        _require(re.match(r"^[a-z][a-z0-9-]{0,63}\Z", job.job_id))
        folder = os.path.join(job.paths["root"], job.job_id)
        os.mkdir(folder, 448)
        for read in (False, True) if create else (True,):
            script = job.render(read)
            _require(_sha(script) == packet["read_sha256" if read else "write_sha256"])
            now = _observe(job, raw)
            _require(_json(packet) == raw)
            for key in ("layout_tree_sha256", "protected_sha256", "hard_quota_bytes"):
                _require(live[key] == now[key])
            live = now
            available = live["hard_quota_bytes"] - live["used_bytes"]
            _require(0 < len(script) <= 1048576 and len(script) + len(job.cds) < available)
            journal = _Journal(os.path.join(folder, "reopen" if read else "create"))
            cds = os.path.join(journal.work, "cds.lib")
            program = os.path.join(journal.work, "layout.ocn")
            for path, data in ((cds, job.cds), (program, script)):
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 384)
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
            argv = [
                job.paths["ocean"],
                "-nograph",
                "-nocdsinit",
                "-log",
                os.path.join(journal.work, "cadence.log"),
                "-cdslib",
                cds,
                "-restore",
                program,
            ]
            try:
                job.eda.program(
                    job.session, journal, argv, "layout", _remaining(start, packet), available
                )
            finally:
                after = _observe(job, raw)
                _require(after["protected_sha256"] == live["protected_sha256"])
                _require(after["hard_quota_bytes"] == live["hard_quota_bytes"])
                _require(after["layout_tree_sha256"] is not None)
                if read:
                    _require(after["layout_tree_sha256"] == live["layout_tree_sha256"])
            live = after
            output = _read(os.path.join(journal.work, "layout.stdout"), 1048576)
            if read:
                frame = _frame(output, packet, True)
            else:
                saved = _frame(output, packet, False)
        response = _json(
            dict(
                request_sha256=_sha(raw),
                layout_tree_sha256=live["layout_tree_sha256"],
                used_bytes=live["used_bytes"],
                hard_quota_bytes=live["hard_quota_bytes"],
                saved=saved,
                frame=frame,
            )
        )
    _remaining(start, packet)
    return response
