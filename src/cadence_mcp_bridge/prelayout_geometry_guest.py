"""Optional Python 2.6 geometry dispatch, composed into a verified provider asset."""

# mypy: ignore-errors
# ruff: noqa: B905, F821, UP004, UP025, UP031, UP032
import base64
import re
import time

try:
    _G_TEXT = (basestring,)
except NameError:
    _G_TEXT = (str,)

_G_PREFIX = "prelayout_geometry_v1"
_G_MAX = 1048576
_G_CALLBACK = "739fec5aeb23ff976f7a41b44d83fba30e11952f49ec634c450f6919eb68489b"
_G_SAVE = ("baseline", "saved")
_G_READ = ("reopened", "dc_receipt", "ac_receipt", "dc_input", "ac_input", "terminal")
_G_ACTIONS = ("preflight", "lookup_save", "lookup_detached", "edit_save", "reopen_and_netlist")
_G_FIELDS = (
    "w",
    "fw",
    "l",
    "m",
    "fingers",
    "as",
    "ad",
    "ps",
    "pd",
    "nf",
    "model",
    "dfm",
)
_G_OBS_FIELDS = ("oa_type", "oa_value", "cdf_type", "cdf_units", "cdf_value")


def _g_need(flag, reason):
    if not flag:
        raise ValueError("prelayout_geometry_" + reason)


def _g_fields(doc, fields):
    _g_need(type(doc) is dict and set(doc) == set(fields), "closed_fields")


def _g_name(value):
    _g_need(
        isinstance(value, _G_TEXT) and re.match(r"^[A-Za-z][A-Za-z0-9_]{0,79}\Z", value), "name"
    )
    return value


def _g_encoded(token, maximum):
    token = token.encode("ascii")
    _g_need(0 < len(token) <= ((maximum + 2) // 3) * 4, "base64_limit")
    raw = base64.b64decode(token)
    _g_need(0 < len(raw) <= maximum and base64.b64encode(raw) == token, "base64")
    return raw


def _g_read(path, maximum=262144):
    raw = read(path)
    _g_need(0 < len(raw) <= maximum, "file_limit")
    return raw


def _g_doc(raw):
    value = json.loads(raw.decode("ascii"))
    _g_need(canonical(value) == raw and type(value) is dict, "strict_document")
    return value


def _g_ledger_matches(public_ref, observed_path, accounting):
    # The public logical reference and the stock private counter path have
    # different spellings. Neither may be used as a caller-selected path.
    return public_ref == accounting.LEDGER_REF and observed_path == accounting.LEDGER


def _g_absolute(path):
    _g_need(
        isinstance(path, _G_TEXT)
        and len(path) <= 480
        and re.match(r"^/[A-Za-z0-9_./-]+\Z", path)
        and os.path.normpath(path) == path
        and os.path.realpath(path) == path,
        "absolute_owned_path",
    )
    return path


def _g_request(raw, expected, identity, operations):
    frame = _g_doc(raw)
    _g_fields(
        frame,
        (
            "schema_version",
            "endpoint",
            "action",
            "runtime_manifest_sha256",
            "identity_manifest_sha256",
            "context_sha256",
            "resource_domain_sha256",
            "ledger_ref",
            "operation_id",
            "scope_sha256",
            "scope",
            "arguments",
        ),
    )
    action = frame["action"]
    _g_need(
        type(frame["schema_version"]) is int
        and frame["schema_version"] == 1
        and frame["endpoint"] == _G_PREFIX
        and action in _G_ACTIONS
        and frame["runtime_manifest_sha256"] == expected
        and frame["identity_manifest_sha256"] == identity,
        "runtime_binding",
    )
    for field in ("context_sha256", "resource_domain_sha256", "scope_sha256"):
        operations.sha(frame[field])
    operations.uuid(frame["operation_id"])
    scope = frame["scope"]
    _g_fields(
        scope,
        (
            "enrollment",
            "registration_sha256",
            "child_sha256",
            "request_sha256",
            "binding",
            "program",
            "owned_copy_receipt_sha256",
            "approval_sha256",
            "writer_limit_bytes",
            "max_ocean_starts",
            "max_spectre_starts",
            "max_reservations",
        ),
    )
    _g_need(
        digest(canonical(scope)) == frame["scope_sha256"]
        and type(scope["writer_limit_bytes"]) is int
        and 1 <= scope["writer_limit_bytes"] <= 8388608
        and all(
            type(scope[k]) is int
            for k in (
                "max_ocean_starts",
                "max_spectre_starts",
                "max_reservations",
            )
        )
        and (scope["max_ocean_starts"], scope["max_spectre_starts"], scope["max_reservations"])
        == (2, 0, 0),
        "finite_scope",
    )
    for field in (
        "registration_sha256",
        "child_sha256",
        "request_sha256",
        "owned_copy_receipt_sha256",
        "approval_sha256",
    ):
        operations.sha(scope[field])
    item, binding, program = (scope[name] for name in ("enrollment", "binding", "program"))
    _g_fields(
        item,
        (
            "operation_id",
            "campaign_id",
            "request_sha256",
            "phase",
            "scope_sha256",
            "runner_sha256",
            "plan_sha256",
        ),
    )
    _g_fields(
        binding,
        (
            "operation_id",
            "owned_copy_operation_id",
            "plan_sha256",
            "scope_sha256",
            "owned_library",
            "owned_cell",
            "owned_view_tree_sha256",
            "owned_bench_tree_sha256",
            "source_preservation_sha256",
        ),
    )
    _g_fields(
        program,
        (
            "operation_id",
            "scope_sha256",
            "plan_sha256",
            "edit_source_sha256",
            "callback_source_sha256",
            "entrypoint",
        ),
    )
    operations.uuid(item["campaign_id"])
    operations.uuid(binding["owned_copy_operation_id"])
    for field in (
        "plan_sha256",
        "scope_sha256",
        "owned_view_tree_sha256",
        "owned_bench_tree_sha256",
        "source_preservation_sha256",
    ):
        operations.sha(binding[field])
    operations.sha(program["edit_source_sha256"])
    _g_name(binding["owned_library"])
    _g_name(binding["owned_cell"])
    _g_need(
        item["phase"] == "geometry"
        and item["request_sha256"] == scope["request_sha256"]
        and item["runner_sha256"] == expected
        and program["callback_source_sha256"] == _G_CALLBACK
        and program["entrypoint"] == "mcpPrelayoutApplyOwned"
        and item["operation_id"]
        == binding["operation_id"]
        == program["operation_id"]
        == frame["operation_id"]
        and item["scope_sha256"] == binding["scope_sha256"] == program["scope_sha256"]
        and item["plan_sha256"] == binding["plan_sha256"] == program["plan_sha256"]
        and binding["owned_copy_operation_id"] != binding["operation_id"],
        "enrollment_binding",
    )
    args = frame["arguments"]
    if action == "edit_save":
        _g_fields(args, ("program_base64", "callback_base64"))
    elif action == "reopen_and_netlist":
        _g_fields(args, ("original_save_sha256",))
        operations.sha(args["original_save_sha256"])
    else:
        _g_fields(args, ())
    return frame


def _g_approval(frame, root, operations, now, live):
    scope = frame["scope"]
    folder = root + "/prelayout-geometry-grants-v1/" + scope["approval_sha256"]
    operations.private(folder, True)
    raw = _g_read(folder + "/approval.json", 65536)
    _g_need(digest(raw) == scope["approval_sha256"], "approval_sha")
    grant = _g_doc(raw)
    _g_fields(
        grant,
        (
            "schema_version",
            "purpose",
            "scope_basis_sha256",
            "context_sha256",
            "resource_domain_sha256",
            "identity_manifest_sha256",
            "ledger_ref",
            "valid_until_unix",
            "owned_library_path",
            "owned_bench_cell",
            "owned_ade_path",
            "owned_symbol_sha256",
            "owned_ade_sha256",
            "copy_complete_sha256",
            "devices",
            "source_trees",
            "source_dc_analysis_id",
            "source_ac_analysis_id",
            "edit_template_sha256",
            "reopen_template_sha256",
            "retained_policy_sha256",
        ),
    )
    basis = dict(scope)
    del basis["approval_sha256"]
    _g_need(
        type(grant["schema_version"]) is int
        and grant["schema_version"] == 1
        and grant["purpose"] == "PRELAYOUT_GEOMETRY_NEW_CANDIDATE_V1"
        and digest(canonical(basis)) == grant["scope_basis_sha256"]
        and all(
            grant[k] == frame[k]
            for k in (
                "context_sha256",
                "resource_domain_sha256",
                "identity_manifest_sha256",
                "ledger_ref",
            )
        )
        and type(grant["valid_until_unix"]) is int
        and (not live or now < grant["valid_until_unix"] <= now + 3600),
        "dedicated_approval",
    )
    for key in (
        "owned_symbol_sha256",
        "owned_ade_sha256",
        "copy_complete_sha256",
        "edit_template_sha256",
        "reopen_template_sha256",
        "retained_policy_sha256",
    ):
        operations.sha(grant[key])
    library = _g_absolute(grant["owned_library_path"])
    ade = _g_absolute(grant["owned_ade_path"])
    parent = os.path.dirname(root)
    _g_need(
        library.startswith(parent + "/")
        and ade.startswith(parent + "/")
        and os.path.basename(library) == scope["binding"]["owned_library"]
        and not library.startswith(root + "/")
        and not ade.startswith(root + "/")
        and ade != library
        and not ade.startswith(library + "/"),
        "physical_owned_library",
    )
    _g_name(grant["owned_bench_cell"])
    devices = grant["devices"]
    _g_need(type(devices) is list and 2 <= len(devices) <= 64, "device_inventory")
    _g_need(len(set(devices)) == len(devices), "duplicate_device")
    for path in devices:
        _g_need(
            re.match(r"^[A-Za-z][A-Za-z0-9_]{0,79}(/[A-Za-z][A-Za-z0-9_]{0,79})?\Z", path),
            "device_path",
        )
    _g_need(
        type(grant["source_trees"]) is dict and 1 <= len(grant["source_trees"]) <= 32,
        "source_trees",
    )
    for src, pin in grant["source_trees"].items():
        src = _g_absolute(src)
        _g_need(
            not any(
                src == dst or src.startswith(dst + "/") or dst.startswith(src + "/")
                for dst in (library, ade)
            ),
            "source_owned_overlap",
        )
        operations.sha(pin)
    _g_name(grant["source_dc_analysis_id"].replace("-", "_"))
    _g_name(grant["source_ac_analysis_id"].replace("-", "_"))
    _g_need(grant["source_dc_analysis_id"] != grant["source_ac_analysis_id"], "analysis_identity")
    return folder, grant


class _GeometryAction(object):
    """Stock flock, EdaWorker and checked artifact I/O with geometry-specific claims."""

    def __init__(self, frame, request_raw, profile, expected, registration, gate, eda, loaded):
        self.frame, self.request_raw, self.scope = frame, request_raw, frame["scope"]
        self.profile, self.expected, self.registration = profile, expected, registration
        self.gate, self.eda = gate, eda
        self.ops, self.acct, self.copy = (
            loaded["operations"],
            loaded["reservations"],
            loaded["copying"],
        )
        self.confirmation = loaded["confirmation"]
        self.probe = loaded["probe"]
        self.binding = self.scope["binding"]
        self.root = profile["paths"]["managed_root"]
        self.jobs = self.root + "/" + self.acct.JOBS
        self.op = self.binding["operation_id"]
        self.job = self.jobs + "/" + self.op
        self.workroot = self.job + "/" + self.op
        self.work = self.workroot + "/work"
        self.action = self.frame["action"]
        self.live = self.action in ("preflight", "edit_save", "reopen_and_netlist")

    def _phase(self, phase):
        return self.work + "/" + phase

    def _receipt(self, phase, leaves):
        location = self._phase(phase)
        if not os.path.lexists(location + "/complete.json"):
            return None
        intent = _g_doc(_g_read(location + "/intent.json"))
        _g_need(
            intent["scope_sha256"] == self.frame["scope_sha256"]
            and intent["operation_id"] == self.op
            and intent["phase"] == phase,
            "retained_intent",
        )
        complete = _g_doc(_g_read(location + "/complete.json"))
        _g_need(set(complete) == set(leaves), "retained_inventory")
        found = {}
        for key in leaves:
            suffix = ".scs" if key.endswith("_input") else ".json"
            raw = _g_read(location + "/" + key + suffix)
            _g_need(digest(raw) == complete[key], "retained_leaf")
            found[key] = raw
        if phase == "detached":
            save = self._receipt("edit", _G_SAVE)
            _g_need(
                save is not None and intent["previous"] == digest(save["saved"]),
                "retained_predecessor",
            )
        else:
            _g_need(intent["previous"] is None, "retained_initial")
        return found

    def _roots(self, session, domain):
        session.check()
        policy = self.acct.effective_policy(
            self.root, self.acct.identity_manifest(self.root, domain)
        )
        _g_need(digest(canonical(policy)) == self.grant["retained_policy_sha256"], "new_policy_pin")
        for source, expected in self.grant["source_trees"].items():
            _g_need(
                self.copy.dependency_snapshot(source)["tree_sha256"] == expected,
                "source_preservation",
            )
        return session.observe(domain)

    def _copy_custody(self):
        directory = self.jobs + "/" + self.binding["owned_copy_operation_id"]
        self.ops.private(directory, True)
        receipt = _g_read(directory + "/prelayout-owned-copy-v1.json")
        closed = _g_read(directory + "/prelayout-owned-copy-v1.complete.json")
        _g_need(
            digest(receipt) == self.scope["owned_copy_receipt_sha256"]
            and digest(closed) == self.grant["copy_complete_sha256"]
            and _g_doc(closed) == dict(receipt_sha256=digest(receipt)),
            "copy_complete",
        )
        record = _g_doc(receipt)
        _g_need(
            record
            == dict(
                purpose="PRELAYOUT_GEOMETRY_OWNED_COPY_V1",
                copy_operation_id=self.binding["owned_copy_operation_id"],
                writer_operation_id=self.op,
                owned_library_path=self.grant["owned_library_path"],
                dut_cell=self.binding["owned_cell"],
                bench_cell=self.grant["owned_bench_cell"],
                ade_path=self.grant["owned_ade_path"],
                dut_sha256=self.binding["owned_view_tree_sha256"],
                bench_sha256=self.binding["owned_bench_tree_sha256"],
                symbol_sha256=self.grant["owned_symbol_sha256"],
                ade_sha256=self.grant["owned_ade_sha256"],
                source_preservation_sha256=self.binding["source_preservation_sha256"],
            ),
            "owner_copy_binding",
        )

    def _physical(self):
        library = self.grant["owned_library_path"]
        dut = library + "/" + self.binding["owned_cell"]
        bench = library + "/" + self.grant["owned_bench_cell"]
        _g_need(bench != dut, "separate_bench")
        result = dict(
            dut=self.copy.snapshot(dut)["tree_sha256"],
            bench=self.copy.snapshot(bench)["tree_sha256"],
            symbol=self.copy.snapshot(dut + "/symbol")["tree_sha256"],
            ade=self.copy.snapshot(self.grant["owned_ade_path"])["tree_sha256"],
        )
        _g_need(
            (result["bench"], result["symbol"], result["ade"])
            == (
                self.binding["owned_bench_tree_sha256"],
                self.grant["owned_symbol_sha256"],
                self.grant["owned_ade_sha256"],
            ),
            "held_view_trees",
        )
        return result

    def _observed(self, location, stage, trees, previous):
        raw = _g_read(location + "/" + stage + ".properties", 131072)
        rows = raw.decode("ascii").splitlines()
        _g_need(
            len(rows) == len(self.grant["devices"]) * len(_G_FIELDS) + 1 and rows[-1] == "COMPLETE",
            "property_frame",
        )
        frames = {}
        for index, path in enumerate(self.grant["devices"]):
            pending = rows[index * len(_G_FIELDS) : (index + 1) * len(_G_FIELDS)]
            props = {}
            for key, line in zip(_G_FIELDS, pending):
                cells = line.split("|")
                _g_need(len(cells) == 7 and cells[:2] == [path, key], "property_name_and_order")
                values = []
                for token in cells[2:]:
                    _g_need(
                        token == "nil" or re.match(r'^"[A-Za-z0-9_. +\-]{1,128}"\Z', token),
                        "literal_property_value",
                    )
                    values.append(None if token == "nil" else token[1:-1])
                props[key] = dict(zip(_G_OBS_FIELDS, values))
            frames[path] = props
        footprint = _g_read(location + "/" + stage + ".footprint", 131072)
        return canonical(
            dict(
                status="SUCCEEDED",
                operation_id=self.op,
                plan_sha256=self.binding["plan_sha256"],
                scope_sha256=self.binding["scope_sha256"],
                stage=stage,
                revision_sha256=trees["dut"],
                testbench_revision_sha256=trees["bench"],
                footprint_sha256=digest(footprint),
                devices=frames,
                source_preservation_sha256=self.binding["source_preservation_sha256"],
                previous_receipt_sha256=previous,
            )
        )

    def _route(self, analysis):
        identifier = self.grant["source_" + analysis + "_analysis_id"]
        matches = [
            r
            for r in self.registration["routes"]
            if r["analysis_id"] == identifier and r["analysis"] == analysis
        ]
        _g_need(len(matches) == 1, "paired_registered_route")
        row = matches[0]
        self.gate.library_binding(row)
        self.gate.model_binding(row)
        return row

    def _claim(self, session, phase, previous):
        self.ops.directory(self.job, self.acct)
        self.ops.directory(self.workroot, self.acct)
        self.ops.directory(self.work, self.acct)
        directory = self._phase(phase)
        _g_need(not os.path.lexists(directory), "phase_already_claimed")
        self.ops.directory(directory, self.acct)
        self.eda.write(
            directory + "/intent.json",
            canonical(
                dict(
                    phase=phase,
                    scope_sha256=self.frame["scope_sha256"],
                    operation_id=self.op,
                    previous=previous,
                    retries=0,
                )
            ),
        )
        session.check()
        return directory

    def _mode_work(self, directory, routes):
        """Create disjoint stock ADE projects for a single detached OCEAN process."""
        rendering = self.eda.rendering
        owned = self.grant["owned_library_path"]
        bench = owned + "/" + self.grant["owned_bench_cell"]
        state = self.grant["owned_ade_path"]
        bench_tree, ade_tree = self.copy.snapshot(bench), self.copy.snapshot(state)
        self.eda.copy_capacity(
            dict(
                dc_bench=bench_tree,
                ac_bench=bench_tree,
                dc_state=ade_tree,
                ac_state=ade_tree,
            ),
            self.job,
            self.scope["writer_limit_bytes"],
        )
        verified = []
        programs = []
        cell = "Grel_" + self.op.replace("-", "_")
        design = (self.binding["owned_library"], self.grant["owned_bench_cell"], "schematic")
        for mode, route in zip(("dc", "ac"), routes):
            mode_dir = directory + "/" + mode
            alias = "MCP_Prelayout_" + mode.upper()
            shadow = mode_dir + "/library"
            project = mode_dir + "/project"
            state_root = mode_dir + "/state-root"
            state_copy = state_root + "/" + alias + "/" + cell + "/spectre/state1"
            for path in (
                mode_dir,
                shadow,
                project,
                state_root,
                state_root + "/" + alias,
                state_root + "/" + alias + "/" + cell,
                os.path.dirname(state_copy),
            ):
                self.ops.directory(path, self.acct)
            bench_copy = shadow + "/" + cell
            self.copy.copy_owned(bench, bench_copy, bench_tree["tree_sha256"])
            self.copy.copy_owned(state, state_copy, ade_tree["tree_sha256"])
            info = state_copy + "/ADE_state.info"
            old = self.ops.private(info)
            content = self.copy.remap_ade_info(
                self.ops.read_bytes(info),
                design,
                (alias, cell, "schematic"),
                project,
            )
            fd = os.open(info, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "wb") as stream:
                opened = os.fstat(stream.fileno())
                _g_need(
                    (opened.st_dev, opened.st_ino) == (old.st_dev, old.st_ino), "ade_info_identity"
                )
                stream.truncate(0)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            self.copy.sync(state_copy)
            variables = {}
            for variable in route["variables"]:
                _g_need(
                    variable["mutation_policy"] == "fixed"
                    and variable["unit"] in ("V", "A")
                    and variable["fixed_value"] is not None,
                    "fixed_registered_bias",
                )
                key = variable["cadence_binding"]
                _g_need(key not in variables, "duplicate_mode_variable")
                variables[key] = variable["fixed_value"]
            pin = digest((self.frame["scope_sha256"] + "|" + mode).encode("ascii"))
            raw = rendering.netlist(
                self.job,
                "schematic",
                "state1",
                sorted(variables.items()),
                route["ade"]["inputs"],
                pin,
                self.op,
            )
            for left, right, count in (
                (self.workroot + "/project", project, 1),
                (self.workroot + "/state-root", state_root, 2),
                ("MCP_GREL_Work", alias, 4),
            ):
                left = ('"' + left + '"').encode("ascii")
                right = ('"' + right + '"').encode("ascii")
                _g_need(raw.count(left) == count, "stock_hnl_fragment_binding")
                raw = raw.replace(left, right)
            end = b"exit(0)\n"
            _g_need(raw.endswith(end) and raw.count(end) == 1, "stock_hnl_terminal")
            programs.append(raw[: -len(end)])
            verified.append(
                dict(
                    mode=mode,
                    alias=alias,
                    library=shadow,
                    project=project,
                    bench=bench_copy,
                    state=state_copy,
                    bench_tree=self.copy.snapshot(bench_copy),
                    ade_tree=self.copy.snapshot(state_copy),
                    variables=variables,
                    marker=("MCP_GENERIC_ADE_NETLIST|" + pin + "|" + self.op).encode("ascii"),
                )
            )
        return verified, b"".join(programs) + b"exit(0)\n"

    def _run(self, session, directory, phase, program, callback, routes, limit):
        tool = self.profile["tools"]["ocean"]
        executable = tool["path"]
        _g_need(
            self.probe.digest_file(os.path.realpath(executable)) == tool["sha256"], "ocean_tool"
        )
        rows = dict((r["name"], r["path"]) for r in routes[0]["libraries"])
        _g_need(
            rows == dict((r["name"], r["path"]) for r in routes[1]["libraries"]), "common_libraries"
        )
        name = self.binding["owned_library"]
        _g_need(name not in rows, "library_collision")
        rows[name] = self.grant["owned_library_path"]
        verified, hnl = ([], b"") if phase == "edit" else self._mode_work(directory, routes)
        for mode in verified:
            _g_need(mode["alias"] not in rows, "isolated_alias_collision")
            rows[mode["alias"]] = mode["library"]
        definitions = "".join(
            "DEFINE %s %s\n" % (_g_name(k), _g_absolute(v)) for k, v in sorted(rows.items())
        )
        self.eda.write(directory + "/cds.lib", definitions.encode("ascii"))
        asset = _g_read(self.approval_folder + "/" + phase + ".il", 131072)
        _g_need(digest(asset) == self.grant[phase + "_template_sha256"], "program_template")
        _g_need(
            b"\r" not in asset and b"@GEOMETRY_SCOPE@" in asset and b"@GEOMETRY_PHASE@" in asset,
            "fixed_program_template",
        )
        asset = asset.replace(b"@GEOMETRY_SCOPE@", self.frame["scope_sha256"].encode("ascii"))
        asset = asset.replace(b"@GEOMETRY_PHASE@", directory.encode("ascii"))
        if phase == "edit":
            _g_need(asset.count(b"@GEOMETRY_EDIT_SOURCE@") == 1, "edit_placeholder")
            self.eda.write(self.work + "/verify-wlm-callbacks.py", callback)
            asset = asset.replace(b"@GEOMETRY_EDIT_SOURCE@", program)
        else:
            _g_need(b"@GEOMETRY_EDIT_SOURCE@" not in asset, "detached_edit_denied")
            _g_need(asset.count(b"@GEOMETRY_FIXED_HNL@") == 1, "missing_hnl_placeholder")
            asset = asset.replace(b"@GEOMETRY_FIXED_HNL@", hnl)
        _g_need(not re.search(b"@GEOMETRY_[A-Z_]+@", asset), "remaining_placeholder")
        script = directory + "/fixed.ocn"
        self.eda.write(script, asset)
        journal = type("GeometryPhaseJournal", (object,), dict(job=self.job, work=directory))()
        self.eda.program(
            session,
            journal,
            [
                executable,
                "-nograph",
                "-nocdsinit",
                "-cdslib",
                directory + "/cds.lib",
                "-log",
                directory + "/cadence.log",
                "-restore",
                script,
            ],
            "geometry",
            40,
            limit,
        )
        raw = _g_read(directory + "/geometry.stdout")
        expected = ("PRELAYOUT_GEOMETRY|" + phase + "|" + self.frame["scope_sha256"]).encode(
            "ascii"
        )
        lines = raw.splitlines()
        _g_need(
            lines.count(expected) == 1
            and self.ops.read_bytes(directory + "/geometry.stderr") == b"",
            "fixed_phase_marker",
        )
        _g_need(
            [line for line in lines if line.startswith(b"MCP_GENERIC_ADE_NETLIST|")]
            == [mode["marker"] for mode in verified],
            "fixed_mode_marker_order",
        )
        _g_need(
            not verified or lines.index(expected) < lines.index(verified[0]["marker"]),
            "hdl_before_independent_close",
        )
        return verified

    def _finish(self, directory, found, limit):
        for key, raw in found.items():
            suffix = ".scs" if key.endswith("_input") else ".json"
            self.eda.write(directory + "/" + key + suffix, raw)
        _g_need(max(self.eda.size(self.job)[:2]) + 16384 <= limit, "completed_geometry_capacity")
        self.eda.write(
            directory + "/complete.json",
            canonical(dict((key, digest(raw)) for key, raw in found.items())),
        )
        return found

    def _edit_assets(self):
        args, program = self.frame["arguments"], self.scope["program"]
        edit = _g_encoded(args["program_base64"], 262144)
        callback = _g_encoded(args["callback_base64"], 8192)
        _g_need(
            digest(edit) == program["edit_source_sha256"] and digest(callback) == _G_CALLBACK,
            "reviewed_edit_assets",
        )
        return edit, callback

    def _edit(self, session, domain, opening, routes, limit, assets):
        edit, callback = assets
        before = self._physical()
        _g_need(before["dut"] == self.binding["owned_view_tree_sha256"], "edit_initial_revision")
        _g_need(not os.path.lexists(self.job), "operation_already_used")
        directory = self._claim(session, "edit", None)
        self._run(session, directory, "edit", edit, callback, routes, limit)
        after = self._physical()
        _g_need(
            after["dut"] != before["dut"] and self._roots(session, domain) == opening,
            "saved_custody",
        )
        baseline = self._observed(directory, "baseline", before, None)
        saved = self._observed(directory, "saved", after, digest(baseline))
        _g_need(
            _g_doc(baseline)["footprint_sha256"] == _g_doc(saved)["footprint_sha256"],
            "saved_footprint",
        )
        return self._finish(directory, dict(baseline=baseline, saved=saved), limit)

    def _detach(self, session, domain, opening, routes, limit):
        save = self._receipt("edit", _G_SAVE)
        _g_need(save is not None, "original_save_required")
        prior = digest(save["saved"])
        _g_need(self.frame["arguments"]["original_save_sha256"] == prior, "saved_predecessor")
        before = self._physical()
        stored = _g_doc(save["saved"])
        _g_need(before["dut"] == stored["revision_sha256"], "reopen_revision")
        directory = self._claim(session, "detached", prior)
        modes = self._run(session, directory, "reopen", None, None, routes, limit)
        reopened = self._observed(directory, "reopened", before, prior)
        observed = _g_doc(reopened)
        _g_need(
            self._physical() == before
            and self._roots(session, domain) == opening
            and observed["devices"] == stored["devices"]
            and observed["footprint_sha256"] == stored["footprint_sha256"],
            "reopened_custody",
        )
        retained = {"reopened": reopened}
        for isolated, route in zip(modes, routes):
            mode = isolated["mode"]
            _g_need(
                self.copy.snapshot(isolated["bench"]) == isolated["bench_tree"]
                and self.copy.snapshot(isolated["state"]) == isolated["ade_tree"],
                "mode_trees",
            )
            path = self.eda.find_input(isolated["project"])
            _g_need(path.startswith(isolated["project"] + "/"), "mode_input_path")
            input_bytes = _g_read(path, 32768)
            includes = [(row["path"], row["section"]) for row in route["ade"]["model_includes"]]
            rendered = self.eda.normalize_model_includes(input_bytes, includes, route["libraries"])
            rendering = self.eda.rendering
            static = rendering.partition_input(rendered)[3]
            rendering.effective_input(
                rendered,
                isolated["variables"],
                includes,
                route["ade"]["inputs"],
                rendering.static_fingerprint(static),
            )
            self.gate.model_binding(route)
            retained[mode + "_input"] = input_bytes
            retained[mode + "_receipt"] = canonical(
                dict(
                    status="SUCCEEDED",
                    operation_id=self.op,
                    plan_sha256=self.binding["plan_sha256"],
                    scope_sha256=self.binding["scope_sha256"],
                    analysis=mode,
                    reopened_receipt_sha256=digest(reopened),
                    previous_receipt_sha256=digest(reopened),
                    revision_sha256=before["dut"],
                    testbench_revision_sha256=before["bench"],
                    input_sha256=digest(input_bytes),
                )
            )
        _g_need(retained["dc_input"] != retained["ac_input"], "same_two_mode_input")
        retained["terminal"] = canonical(
            dict(
                status="VERIFIED",
                operation_id=self.op,
                owned_copy_operation_id=self.binding["owned_copy_operation_id"],
                request_sha256=self.scope["request_sha256"],
                scope_sha256=self.binding["scope_sha256"],
                plan_sha256=self.binding["plan_sha256"],
                runner_sha256=self.expected,
                registration_sha256=self.scope["registration_sha256"],
                child_sha256=self.scope["child_sha256"],
                binding_sha256=digest(canonical(self.binding)),
                source_preservation_sha256=self.binding["source_preservation_sha256"],
                baseline_receipt_sha256=digest(save["baseline"]),
                saved_receipt_sha256=prior,
                reopened_receipt_sha256=digest(reopened),
                dc_receipt_sha256=digest(retained["dc_receipt"]),
                ac_receipt_sha256=digest(retained["ac_receipt"]),
            )
        )
        return self._finish(directory, retained, limit)

    def response(self, status, leaves=None):
        artifacts = dict(
            (name, base64.b64encode(raw).decode("ascii")) for name, raw in (leaves or {}).items()
        )
        raw = canonical(
            dict(
                schema_version=1,
                endpoint=_G_PREFIX,
                action=self.action,
                runtime_manifest_sha256=self.expected,
                identity_manifest_sha256=self.frame["identity_manifest_sha256"],
                context_sha256=self.frame["context_sha256"],
                scope_sha256=self.frame["scope_sha256"],
                operation_id=self.op,
                request_sha256=digest(self.request_raw),
                status=status,
                artifacts=artifacts,
            )
        )
        _g_need(len(raw) + 1 <= _G_MAX, "response_bytes")
        return raw

    def run(self):
        with self.acct.ReservationSession(self.root) as session:
            session.check()
            activation(self.profile, self.expected)
            history_guard(
                self.profile,
                self.expected,
                self.frame["identity_manifest_sha256"],
                self.confirmation,
            )
            root, domain, _, uid = self.confirmation.domain(
                self.profile, self.frame["identity_manifest_sha256"]
            )
            _g_need(
                uid == os.getuid()
                and root == self.root
                and domain["resource_domain_sha256"] == self.frame["resource_domain_sha256"]
                and _g_ledger_matches(self.frame["ledger_ref"], domain["ledger_ref"], self.acct),
                "resource_domain",
            )
            approval = self.root + "/prelayout-geometry-grants-v1/" + self.scope["approval_sha256"]
            if self.action == "preflight" and not os.path.lexists(approval):
                return self.response("UNAVAILABLE")
            self.approval_folder, self.grant = _g_approval(
                self.frame,
                self.root,
                self.ops,
                int(time.time()),
                self.live,
            )
            self._copy_custody()
            if self.action in ("lookup_save", "lookup_detached"):
                phase, keys = (
                    ("edit", _G_SAVE) if self.action == "lookup_save" else ("detached", _G_READ)
                )
                saved = self._receipt(phase, keys)
                return (
                    self.response("ORIGINAL", saved)
                    if saved is not None
                    else self.response("NOT_FOUND")
                )
            opening = self._roots(session, domain)
            _g_need(all(pair[1] is not None for pair in opening[1]), "unresolved_stock_reservation")
            _g_need(not self.gate.storage.active_eda(self.root, True), "busy")
            routes = (self._route("dc"), self._route("ac"))
            _g_need(
                routes[0]["source_cell"] == routes[1]["source_cell"]
                and routes[0]["source_state"] == routes[1]["source_state"]
                and routes[0]["variables"] == routes[1]["variables"],
                "controlled_analysis_pair",
            )
            limit = self.scope["writer_limit_bytes"]
            stats = os.statvfs(self.root)
            block = stats.f_frsize or stats.f_bsize
            ceil = self.profile["limits"]
            cap = max(
                ceil["disk_floor_bytes"],
                (stats.f_blocks * block * ceil["disk_floor_percent"] + 99) // 100,
            )
            _g_need(stats.f_bavail * block >= cap + limit, "available_disk")
            if self.action == "preflight":
                self._physical()
                return self.response("READY")
            os.umask(63)
            phase, keys = ("edit", _G_SAVE) if self.action == "edit_save" else ("detached", _G_READ)
            if phase == "edit":
                assets = self._edit_assets()
            else:
                saved = self._receipt("edit", _G_SAVE)
                _g_need(
                    saved is not None
                    and self.frame["arguments"]["original_save_sha256"] == digest(saved["saved"]),
                    "saved_predecessor",
                )
            result = self._receipt(phase, keys)
            if result is None:
                if self.action == "edit_save":
                    result = self._edit(session, domain, opening, routes, limit, assets)
                else:
                    result = self._detach(session, domain, opening, routes, limit)
            return self.response("ORIGINAL", result)


def geometry_dispatch(here, expected, manifest, assets, profile):
    """One compiled resident endpoint, dispatched explicitly by the verified provider."""
    raw = sys.stdin.read(_G_MAX + 1).encode("ascii")
    _g_need(0 < len(raw) <= _G_MAX, "request_limit")
    registration = closed(assets["registration.json"])
    loaded = verified_modules(here, assets)
    frame = _g_request(
        raw, expected, registration["identity_manifest_sha256"], loaded["operations"]
    )
    gate = loaded["gate"].ConfirmedGate(
        profile,
        assets["profile.json"],
        registration,
        expected,
        manifest["files"]["probe.py"]["sha256"],
        (
            loaded["reservations"],
            loaded["confirmation"],
            loaded["probe"],
            loaded["storage"],
            loaded["copying"],
        ),
        lambda: activation(profile, expected),
        loaded["modeltrust"],
    )
    eda = loaded["worker"].EdaWorker(
        gate, loaded["operations"], loaded["rendering"], loaded["copying"], loaded["installer"]
    )
    result = _GeometryAction(frame, raw, profile, expected, registration, gate, eda, loaded).run()
    sys.stdout.write(result.decode("ascii") + "\n")
