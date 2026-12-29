"""Compiled standard-VM OA/ADE/netlist/Spectre/reader worker, Python2.6.

No raw command/path/code input surface. Only the verified runtime's registered
route and confirmed numeric request are consumed. Original source is read-only.
"""

# mypy: ignore-errors
import errno
import hashlib
import math
import os
import re
import signal
import stat
import subprocess
import time

FRAME_LIMIT = 262144
LIVE_SCAN_ATTEMPTS = 3
LIVE_SCAN_PAUSE_SECONDS = 0.01
PROGRAM_PATH_CATEGORIES = {
    "LOG_SETUP": "OWNED_JOB_LOG",
    "PROCESS_LAUNCH": "FIXED_PROGRAM",
    "PROCESS_IDENTITY": "PROCESS_IDENTITY",
    "PROCESS_GROUP": "PROCESS_IDENTITY",
    "LIVE_OCCUPANCY": "OWNED_JOB_TREE",
    "CHILD_EXIT": "PROCESS_IDENTITY",
    "FINAL_OCCUPANCY": "OWNED_JOB_TREE",
    "CLEANUP": "PROCESS_OR_OWNED_JOB_LOG",
}


def _program_errno(error):
    value = getattr(error, "errno", None)
    if type(value) is int and 0 < value <= 4095:
        return value
    return None


def _program_failure(stage, error, child_exit, cleanup, cleanup_error=None):
    category = PROGRAM_PATH_CATEGORIES[stage]
    if getattr(error, "live_job_descendant", False):
        category = "OWNED_JOB_DESCENDANT"
    return {
        "stage": stage,
        "errno": _program_errno(error),
        "path_category": category,
        "child_exit": child_exit if type(child_exit) is int and -255 <= child_exit <= 255 else None,
        "cleanup": cleanup,
        "cleanup_errno": _program_errno(cleanup_error),
    }


class EdaWorker(object):
    def __init__(self, gate, operations, rendering, copying, installer):
        self.gate, self.operations, self.rendering = gate, operations, rendering
        self.copying, self.installer = copying, installer

    def result(self, journal, plan, psf_work=None):
        # Lookup-only: no gate for new spend, process, extraction rerun or writes.
        self.gate.read(plan)
        observed = journal.observation()
        if observed is None or observed["progress"]["phase"] != "SUCCEEDED":
            raise ValueError("native_worker_result_not_succeeded")
        admission, events = journal.events()
        route = self.gate.route(plan)
        receipt = self.operations.read(journal.work + "/extraction-receipt.json")
        fields = (
            "schema_version",
            "operation_id",
            "plan_sha256",
            "native_input_sha256",
            "reader_registration_sha256",
            "reader_script_sha256",
            "frame_sha256",
            "psf_tree_fingerprint",
            "pre_receipt_tree_fingerprint",
            "logical_bytes",
            "allocated_bytes",
            "originals_preserved",
        )
        if set(receipt) != set(fields) or (
            type(receipt["schema_version"]) is not int
            or receipt["schema_version"] != 1
            or receipt["operation_id"] != journal.operation_id
            or receipt["plan_sha256"] != journal.plan_sha
            or receipt["originals_preserved"] is not True
            or events[-1]["evidence_sha256"]
            != self.operations.digest(self.operations.canonical(receipt))
        ):
            raise ValueError("native_worker_result_receipt_binding")
        for key in (
            "native_input_sha256",
            "reader_registration_sha256",
            "reader_script_sha256",
            "frame_sha256",
            "psf_tree_fingerprint",
            "pre_receipt_tree_fingerprint",
        ):
            self.operations.sha(receipt[key])
        for key in ("logical_bytes", "allocated_bytes"):
            if not self.gate.confirmation.integer(receipt[key]) or receipt[key] < 0:
                raise ValueError("native_worker_result_size")
        frame = self.operations.read_bytes(journal.work + "/generic-frame.txt")
        script = self.operations.read_bytes(journal.work + "/reader.ocn")
        native_input = self.operations.read_bytes(journal.work + "/input.scs")
        if (
            self.operations.digest(frame) != receipt["frame_sha256"]
            or self.operations.digest(script) != receipt["reader_script_sha256"]
            or self.operations.digest(native_input) != receipt["native_input_sha256"]
            or self.operations.digest(self.operations.canonical(route["reader"]))
            != receipt["reader_registration_sha256"]
        ):
            raise ValueError("native_worker_result_content_drift")
        self.operation_id = journal.operation_id
        self.frame(frame, plan, route, receipt["native_input_sha256"])
        io = self.gate.storage.PosixIO()
        work_fd = io.root(journal.work if psf_work is None else psf_work)
        try:
            _, _, fingerprint = self.gate.storage.tree(io, work_fd, "psf", [0])
        finally:
            os.close(work_fd)
        if fingerprint != receipt["psf_tree_fingerprint"]:
            raise ValueError("native_worker_result_psf_drift")
        logical, allocated, completed_fingerprint = self.size(journal.job)
        if max(logical, allocated) > plan["request"]["result_reservation_bytes"]:
            raise ValueError("native_worker_completed_result_limit")
        # Recheck immutable terminal chain after content observation.
        if journal.observation() != observed:
            raise ValueError("native_worker_result_terminal_drift")
        return {
            "observation": observed,
            "terminal_event": events[-1],
            "receipt": receipt,
            "ade": route["ade"],
            "reader": route["reader"],
            "frame": frame.decode("ascii"),
            "completed_size": {
                "logical_bytes": logical,
                "allocated_bytes": allocated,
                "tree_fingerprint": completed_fingerprint,
            },
        }

    def write(self, path, data):
        self.operations.private(os.path.dirname(path), True)
        if len(data) > 262144:
            raise ValueError("native_worker_input_size")
        self.installer.exclusive(path, data)
        self.gate.accounting.sync_directory(os.path.dirname(path))

    def size(self, job, live=False):
        storage = self.gate.storage
        io = storage.PosixIO()
        parent = io.root(os.path.dirname(job))
        try:
            return storage.tree(io, parent, os.path.basename(job), [0], live=live)
        finally:
            os.close(parent)

    def measure_live(self, session, job, deadline, limit):
        self.measure_live_size(session, job, deadline, limit)

    def measure_live_size(self, session, job, deadline, limit):
        for attempt in range(LIVE_SCAN_ATTEMPTS):
            session.check()
            if os.times()[4] >= deadline:
                raise ValueError("native_worker_owned_process_limit")
            try:
                logical, allocated, _ = self.size(job, live=True)
            except self.gate.storage.LiveEntryVanished as error:
                # Retry a complete scan. A missing entry never contributes a
                # partial measurement or weakens a quiescent size check.
                if attempt == LIVE_SCAN_ATTEMPTS - 1:
                    error.live_job_descendant = True
                    raise
                time.sleep(LIVE_SCAN_PAUSE_SECONDS)
            else:
                if os.times()[4] >= deadline or max(logical, allocated) > limit:
                    raise ValueError("native_worker_owned_process_limit")
                return max(logical, allocated)

    def copy_capacity(self, snapshots, job, limit):
        # Logical payload alone misses small-file/directory block allocation.
        # One extra allocation unit per entry also covers directory-entry growth.
        fs = os.statvfs(job)
        unit = max(4096, fs.f_frsize, fs.f_bsize)
        projected = 0
        for tree in snapshots.values():
            for row in tree["metadata"]:
                projected += 2 * unit
                if row[0] == "file":
                    projected += ((row[6] + unit - 1) // unit) * unit
        logical, allocated, _ = self.size(job)
        if max(logical, allocated) + projected + 1048576 > limit:
            raise ValueError("native_worker_copy_capacity")

    def live(self, session, plan):
        session.check()
        self.gate.read(plan)
        self.gate.confirmation.inspect(
            self.gate.profile, plan["grant_sha256"], self.gate.anchor, True
        )
        session.observe(
            self.operations.read(
                self.gate.root
                + "/"
                + self.gate.accounting.JOBS
                + "/"
                + self.operation_id
                + "/work/operation/admission.json"
            )["binding"]
        )

    def process_uid(self, pid):
        stream = open("/proc/%d/status" % pid, "rb")
        try:
            raw = stream.read(16385).decode("latin1")
        finally:
            stream.close()
        rows = [line.split()[1:] for line in raw.splitlines() if line.startswith("Uid:")]
        if len(raw) > 16384 or len(rows) != 1 or len(rows[0]) != 4:
            raise ValueError("native_worker_process_uid")
        return tuple(int(value) for value in rows[0])

    def process_identity(self, pid):
        # Linux /proc is part of the qualified standard VM. Keep the Popen
        # leader unreaped (including its zombie) until its group is empty.
        path = "/proc/%d/stat" % pid
        # /proc inode ownership can become root when the leader is a zombie.
        # The actual task credentials remain available in status; require all
        # real/effective/saved/fs UIDs to be our unchanged ordinary-user UID.
        if self.process_uid(pid) != (os.getuid(),) * 4:
            raise ValueError("native_worker_process_owner")
        stream = open(path, "rb")
        try:
            raw = stream.read(8193).decode("latin1")
        finally:
            stream.close()
        fields = raw[raw.rfind(")") + 2 :].split()
        if len(raw) > 8192 or len(fields) < 20:
            raise ValueError("native_worker_process_identity")
        return fields[0], int(fields[2]), int(fields[3]), fields[19]

    def group_active(self, process, identity):
        current = self.process_identity(process.pid)
        if current[1:] != identity[1:] or current[1:3] != (process.pid, process.pid):
            raise ValueError("native_worker_process_identity_drift")
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                if self.process_uid(int(name)) != (os.getuid(),) * 4:
                    continue
                member = self.process_identity(int(name))
            except (IOError, OSError) as error:
                # Python 2.6 open raises IOError, distinct from OSError. Only
                # an independently vanished member may be skipped.
                if error.errno in (errno.ENOENT, errno.ESRCH):
                    continue
                raise
            if member[1] == process.pid and member[0] not in ("Z", "X"):
                return True
        return False

    def signal_group(self, process, identity, sig):
        # PID/PGID cannot be recycled while the unreaped leader remains pinned.
        current = self.process_identity(process.pid)
        if current[1:] != identity[1:] or os.getpgid(process.pid) != process.pid:
            raise ValueError("native_worker_process_identity_drift")
        os.killpg(process.pid, sig)

    def program(self, session, journal, argv, label, seconds, limit):
        # argv is constructed only by this compiled worker. No JSON selects it.
        session.check()
        process, identity = None, None
        out, err, null = None, None, None
        failure, child_exit = None, None
        stage, cleanup = "LOG_SETUP", "NOT_STARTED"
        deadline = os.times()[4] + seconds
        try:
            for suffix in ("stdout", "stderr"):
                fd = os.open(
                    journal.work + "/" + label + "." + suffix,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    384,
                )
                try:
                    stream = os.fdopen(fd, "wb")
                except Exception:
                    os.close(fd)
                    raise
                if suffix == "stdout":
                    out = stream
                else:
                    err = stream
            null = open(os.devnull, "rb")
            stage = "PROCESS_LAUNCH"
            process = subprocess.Popen(
                argv,
                # HNL relative sensitivity/output paths must stay within this job.
                cwd=journal.work if label == "spectre" else journal.job,
                stdin=null,
                stdout=out,
                stderr=err,
                close_fds=True,
                preexec_fn=os.setsid,
                shell=False,
            )
            stage = "PROCESS_IDENTITY"
            identity = self.process_identity(process.pid)
            while True:
                stage = "PROCESS_GROUP"
                if not self.group_active(process, identity):
                    break
                stage = "LIVE_OCCUPANCY"
                self.measure_live(session, journal.job, deadline, limit)
                time.sleep(0.1)
            # Reap only after the entire owned group has stopped writing.
            stage = "CHILD_EXIT"
            child_exit = process.wait()
            process = None
            cleanup = "REAPED"
            if child_exit != 0:
                raise ValueError("native_worker_program_failed")
            stage = "FINAL_OCCUPANCY"
            logical, allocated, fingerprint = self.size(journal.job)
            if max(logical, allocated) > limit:
                raise ValueError("native_worker_owned_process_limit")
        except Exception as error:
            failure = error
            raise
        finally:
            try:
                try:
                    if process is not None:
                        if identity is None:
                            identity = self.process_identity(process.pid)
                        if self.group_active(process, identity):
                            self.signal_group(process, identity, signal.SIGTERM)
                            cleanup = "TERM_REAPED"
                            end = os.times()[4] + 2
                            while self.group_active(process, identity) and os.times()[4] < end:
                                time.sleep(0.05)
                            if self.group_active(process, identity):
                                self.signal_group(process, identity, signal.SIGKILL)
                                cleanup = "KILL_REAPED"
                            # Keep the lifetime lock until the owned group stops.
                            while self.group_active(process, identity):
                                time.sleep(0.05)
                        else:
                            cleanup = "REAPED"
                        child_exit = process.wait()
                finally:
                    if null is not None:
                        null.close()
                    try:
                        for stream in (out, err):
                            if stream is not None:
                                stream.flush()
                                os.fsync(stream.fileno())
                    finally:
                        for stream in (out, err):
                            if stream is not None:
                                stream.close()
                    self.gate.accounting.sync_directory(journal.work)
            except Exception as error:
                error.native_program_failure = _program_failure(
                    stage if failure is not None else "CLEANUP",
                    failure if failure is not None else error,
                    child_exit,
                    "FAILED",
                    error,
                )
                raise
            if failure is not None:
                failure.native_program_failure = _program_failure(
                    stage, failure, child_exit, cleanup
                )

    def protected(self, route, before):
        for key, registration_key in (
            ("source_cell", "source_tree_sha256"),
            ("source_state", "ade_state_tree_sha256"),
        ):
            current = self.copying.snapshot(route[key])
            if current != before[key] or current["tree_sha256"] != route["ade"][registration_key]:
                raise ValueError("native_worker_original_drift")
        self.gate.library_binding(route)
        self.gate.model_binding(route)

    def find_input(self, project):
        def reject_walk_error(error):
            raise error

        selected, nodes = [], 0
        for current, dirs, files in os.walk(project, onerror=reject_walk_error):
            nodes += len(dirs) + len(files)
            if nodes > 4096 or len(current[len(project) :].split("/")) > 16:
                raise ValueError("native_worker_netlist_inventory")
            listed_dirs = set(dirs)
            for name in dirs + files:
                path = current + "/" + name
                info = os.lstat(path)
                if not stat.S_ISDIR(info.st_mode) and not stat.S_ISREG(info.st_mode):
                    raise ValueError("native_worker_netlist_link_or_special")
                # A directory misclassified as a file would not be traversed.
                if stat.S_ISDIR(info.st_mode) != (name in listed_dirs):
                    raise ValueError("native_worker_netlist_inventory")
            if "input.scs" in files:
                selected.append(current + "/input.scs")
        if len(selected) != 1:
            raise ValueError("native_worker_unique_effective_input_required")
        return selected[0]

    def normalize_model_includes(self, data, expected, libraries):
        """Rewrite the GPDK090 HNL model path only after proving file identity."""
        if not expected:
            return data
        _, actual, _, _ = self.rendering.partition_input(data)
        if actual == expected:
            return data
        anchors = [entry["path"] for entry in libraries if entry["name"] == "gpdk090"]
        if len(actual) != len(expected) or len(anchors) != 1:
            raise ValueError("spectre_model_binding_mismatch")
        anchor = anchors[0]
        if not anchor.endswith("/libs.oa22/gpdk090"):
            raise ValueError("spectre_model_binding_mismatch")
        pdk_root = anchor[:-len("/libs.oa22/gpdk090")]
        model_root = pdk_root + "/models/"
        output = data.decode("ascii")
        for (observed, section), (registered, expected_section) in zip(actual, expected):
            if (observed, section) == (registered, expected_section):
                continue
            if (
                section != expected_section
                or not registered.startswith(model_root)
                or observed != anchor + "/../.." + registered[len(pdk_root):]
                or os.path.realpath(observed) != registered
            ):
                raise ValueError("spectre_model_binding_mismatch")
            # Both spellings must name the same regular file on the guest. The
            # surrounding model guard attests its complete registered closure.
            first, second = os.stat(observed), os.stat(registered)
            if not stat.S_ISREG(first.st_mode) or (
                first.st_dev, first.st_ino
            ) != (second.st_dev, second.st_ino):
                raise ValueError("spectre_model_binding_mismatch")
            pattern = (
                r'(?m)^([ \t]*include[ \t]+")' + re.escape(observed)
                + r'("[ \t]+section=' + re.escape(section) + r'[ \t]*\r?)$'
            )
            output, count = re.subn(
                pattern, lambda match: match.group(1) + registered + match.group(2), output
            )
            if count != 1:
                raise ValueError("spectre_model_binding_mismatch")
        return output.encode("ascii")

    def frame(self, data, plan, route, input_sha):
        lines = data.decode("ascii").splitlines()
        reader = route["reader"]
        version = reader.get("schema_version", 1)
        if version not in (1, 2, 3) or (
            version == 3 and (
                plan["analysis"] != "tran" or not 256 < reader["maximum_samples"] <= 4096
                or len(reader["nodes"]) + len(reader["sources"]) > 6
                or any(source["role"] != "supply" for source in reader["sources"])
            )
        ) or (
            version == 2 and (
                plan["analysis"] != "tran" or not 1 <= len(reader["sources"]) <= 6
                or any(source["role"] != "supply" for source in reader["sources"])
                or (len(reader["nodes"]) + len(reader["sources"])) * reader["maximum_samples"]
                > 1536
            )
        ):
            raise ValueError("native_worker_frame_reader_inventory")
        expected = "|".join(
            (
                "MCP_GREL_FRAME",
                str(version),
                self.operation_id,
                self.operations.digest(self.operations.canonical(plan)),
                input_sha,
                self.operations.digest(self.operations.canonical(route["reader"])),
            )
        )
        if not lines or lines[0] != expected or lines[-1] != "END" or len(data) > FRAME_LIMIT:
            raise ValueError("native_worker_frame_binding")
        if version == 3:
            if not 2 <= len(lines) - 2 <= reader["maximum_samples"]:
                raise ValueError("native_worker_frame_count")
            previous = None
            for line in lines[1:-1]:
                cells = line.split("|")
                if cells[0] != "T" or len(cells) != (
                    2 + len(reader["nodes"]) + len(reader["sources"])
                ):
                    raise ValueError("native_worker_frame_inventory")
                axis = self.finite(cells[1])
                if previous is not None and axis <= previous:
                    raise ValueError("native_worker_frame_axis")
                previous = axis
                for number in cells[2:]:
                    self.finite(number)
            return
        index = 1
        signals = [("P", node["logical_id"]) for node in reader["nodes"]]
        if version == 2:
            signals.extend(("C", source["source_id"]) for source in reader["sources"])
        frame_axis = None
        for kind, name in signals:
            if plan["analysis"] == "dc":
                row = lines[index].split("|")
                if len(row) != 3 or row[:2] != ["V", name]:
                    raise ValueError("native_worker_frame_inventory")
                self.finite(row[2])
                index += 1
            else:
                count, previous, axes = 0, None, []
                while index < len(lines) - 1 and lines[index].startswith(
                    kind + "|" + name + "|"
                ):
                    row = lines[index].split("|")
                    if len(row) != 6 or row[2] != str(count):
                        raise ValueError("native_worker_frame_inventory")
                    axis = self.finite(row[3])
                    self.finite(row[4])
                    imaginary = self.finite(row[5])
                    if version == 2 and imaginary != 0:
                        raise ValueError("native_worker_frame_tran_complex")
                    if previous is not None and axis <= previous:
                        raise ValueError("native_worker_frame_axis")
                    axes.append(axis)
                    previous, count, index = axis, count + 1, index + 1
                if not 2 <= count <= reader["maximum_samples"]:
                    raise ValueError("native_worker_frame_count")
                if version == 2:
                    if frame_axis is not None and axes != frame_axis:
                        raise ValueError("native_worker_frame_axis")
                    frame_axis = axes
        for source in reader["sources"] if version == 1 else ():
            row = lines[index].split("|")
            if len(row) != 3 or row[:2] != ["I", source["source_id"]]:
                raise ValueError("native_worker_frame_inventory")
            self.finite(row[2])
            index += 1
        if index != len(lines) - 1:
            raise ValueError("native_worker_frame_extra_rows")

    def finite(self, text):
        if len(text) > 48:
            raise ValueError("native_worker_frame_number")
        self.rendering.number_text(text)
        number = float(text)
        if math.isnan(number) or math.isinf(number):
            raise ValueError("native_worker_frame_number")
        return number

    def run(self, session, journal, plan):
        self.operation_id = journal.operation_id
        self.live(session, plan)
        route = self.gate.route(plan)
        before = dict(
            (key, self.copying.snapshot(route[key])) for key in ("source_cell", "source_state")
        )
        self.protected(route, before)
        amount = plan["request"]["result_reservation_bytes"]
        # Hold space for the bounded receipt, terminal event and directory growth.
        fragment = max(4096, os.statvfs(journal.job).f_frsize)
        terminal_overhead = 16384 + 8 * fragment
        execution_limit = amount - terminal_overhead
        if execution_limit <= 0:
            raise ValueError("native_worker_terminal_capacity")
        self.copy_capacity(before, journal.job, execution_limit)
        root, work = journal.job, journal.work
        for name in ("library", "state-root", "project"):
            self.operations.directory(root + "/" + name, self.gate.accounting)
        cell = "Grel_" + journal.operation_id.replace("-", "_")
        copied = self.copying.copy_owned(
            route["source_cell"], root + "/library/" + cell, route["ade"]["source_tree_sha256"]
        )
        state_parent = root + "/state-root/MCP_GREL_Work"
        for path in (
            state_parent,
            state_parent + "/" + cell,
            state_parent + "/" + cell + "/spectre",
        ):
            self.operations.directory(path, self.gate.accounting)
        state = (
            state_parent + "/" + cell + "/spectre/" + route["profile"]["binding"]["ade"]["state"]
        )
        copied_state = self.copying.copy_owned(
            route["source_state"], state, route["ade"]["ade_state_tree_sha256"]
        )
        original_info = self.installer.regular(state + "/ADE_state.info")
        source = route["profile"]["binding"]
        remapped = self.copying.remap_ade_info(
            original_info,
            (source["library"], source["cell"], source["view"]),
            ("MCP_GREL_Work", cell, source["view"]),
            root + "/project",
        )
        # Only owned info routing changes. Preserve the copied bytes as evidence.
        self.write(work + "/original-owned-ADE_state.info", original_info)
        self.operations.private(state + "/ADE_state.info")
        stream = open(state + "/ADE_state.info", "wb")
        try:
            stream.write(remapped)
            stream.flush()
            os.fsync(stream.fileno())
        finally:
            stream.close()
        self.gate.accounting.sync_directory(state)
        definitions = [
            "DEFINE " + library["name"] + " " + library["path"] for library in route["libraries"]
        ]
        definitions.append("DEFINE MCP_GREL_Work " + root + "/library")
        self.write(root + "/cds.lib", ("\n".join(definitions) + "\n").encode("ascii"))
        values = dict((v["logical_id"], v["value"]) for v in plan["request"]["values"])
        mapped = [(v["cadence_binding"], values[v["logical_id"]]) for v in route["variables"]]
        netlist = self.rendering.netlist(
            self.gate.profile["paths"]["job_root"],
            source["view"],
            source["ade"]["state"],
            mapped,
            route["ade"]["inputs"],
            journal.plan_sha,
            journal.operation_id,
        )
        create = (
            'unless(ddGetObj("MCP_GREL_Work") || ddCreateLib("MCP_GREL_Work" '
            + self.rendering.quoted(root + "/library")
            + ") exit(1))\n"
        )
        script = create.encode("ascii") + netlist
        self.write(work + "/netlist.ocn", script)
        ocean = self.gate.profile["tools"]["ocean"]["path"]
        self.program(
            session,
            journal,
            [
                ocean,
                "-nograph",
                "-nocdsinit",
                "-log",
                work + "/netlist-cadence.log",
                "-cdslib",
                root + "/cds.lib",
                "-restore",
                work + "/netlist.ocn",
            ],
            "netlist",
            240,
            execution_limit,
        )
        self.protected(route, before)
        raw_netlist = self.installer.regular(self.find_input(root + "/project"))
        includes = [(model["path"], model["section"]) for model in route["ade"]["model_includes"]]
        model_input = self.normalize_model_includes(raw_netlist, includes, route["libraries"])
        native_input = self.rendering.tran_supply_saves(model_input, route["reader"])
        parameters = dict(
            (v["cadence_binding"], self.rendering.number_text(values[v["logical_id"]]))
            for v in route["variables"]
        )
        effective = self.rendering.effective_input(
            native_input,
            parameters,
            includes,
            route["ade"]["inputs"],
            route["ade"]["static_statements_sha256"],
        )
        input_sha = effective["input_sha256"]
        if model_input != raw_netlist:
            self.write(work + "/netlist-before-model-normalization.scs", raw_netlist)
        if native_input != model_input:
            self.write(work + "/netlist-before-supply-save.scs", model_input)
        self.write(work + "/input.scs", native_input)
        self.gate.accounting.write_new(
            work + "/effective-input.json",
            {
                "schema_version": 1,
                "operation_id": journal.operation_id,
                "plan_sha256": journal.plan_sha,
                "planned_execution_input_sha256": journal.admission()["binding"][
                    "execution_input_sha256"
                ],
                "native_input_sha256": input_sha,
                "source_copy": copied,
                "state_copy": copied_state,
            },
        )
        self.live(session, plan)
        if model_input != raw_netlist:
            self.gate.model_binding(route)
        self.program(
            session,
            journal,
            [
                self.gate.profile["tools"]["spectre"]["path"],
                work + "/input.scs",
                "-raw",
                work + "/psf",
                "+log",
                work + "/spectre.log",
                "-format",
                "psfbin",
            ],
            "spectre",
            180,
            execution_limit,
        )
        self.protected(route, before)
        journal.append(
            session, "EXTRACTING", self.operations.digest(self.operations.canonical(effective))
        )
        reader_sha = self.operations.digest(self.operations.canonical(route["reader"]))
        reader = self.rendering.reader(
            self.gate.profile["paths"]["job_root"],
            plan["analysis"],
            route["reader"],
            journal.operation_id,
            journal.plan_sha,
            input_sha,
            reader_sha,
        )
        self.write(work + "/reader.ocn", reader)
        try:
            self.program(
                session,
                journal,
                [
                    ocean,
                    "-nograph",
                    "-nocdsinit",
                    "-log",
                    work + "/reader-cadence.log",
                    "-cdslib",
                    root + "/cds.lib",
                    "-restore",
                    work + "/reader.ocn",
                ],
                "reader",
                120,
                execution_limit,
            )
            frame = self.installer.regular(work + "/generic-frame.txt")
            self.frame(frame, plan, route, input_sha)
            self.protected(route, before)
            logical, allocated, pre_receipt_fingerprint = self.size(root)
            if max(logical, allocated) > execution_limit:
                raise ValueError("native_worker_terminal_capacity")
            io = self.gate.storage.PosixIO()
            work_fd = io.root(work)
            try:
                _, _, psf_fingerprint = self.gate.storage.tree(io, work_fd, "psf", [0])
            finally:
                os.close(work_fd)
            receipt = {
                "schema_version": 1,
                "operation_id": journal.operation_id,
                "plan_sha256": journal.plan_sha,
                "native_input_sha256": input_sha,
                "reader_registration_sha256": reader_sha,
                "reader_script_sha256": hashlib.sha256(reader).hexdigest(),
                "frame_sha256": hashlib.sha256(frame).hexdigest(),
                "psf_tree_fingerprint": psf_fingerprint,
                "pre_receipt_tree_fingerprint": pre_receipt_fingerprint,
                "logical_bytes": logical,
                "allocated_bytes": allocated,
                "originals_preserved": True,
            }
            if len(self.operations.canonical(receipt)) > 8192:
                raise ValueError("native_worker_terminal_receipt_limit")
            self.gate.accounting.write_new(work + "/extraction-receipt.json", receipt)
            logical, allocated, unused = self.size(root)
            if max(logical, allocated) > amount - (8192 + 4 * fragment):
                raise ValueError("native_worker_terminal_event_capacity")
            journal.append(
                session, "SUCCEEDED", self.operations.digest(self.operations.canonical(receipt))
            )
        except Exception:
            journal.append(
                session,
                "EXTRACTION_FAILED",
                self.operations.digest(
                    self.operations.canonical({"failure": "fixed_reader_failed"})
                ),
            )
            raise
