"""One private grant, one ordered journal and one charged operation per transition."""

from __future__ import annotations

import json
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from cadence_mcp_bridge import (
    personal_draw,
    personal_draw_oa,
    personal_oa,
    personal_planes,
    personal_reports,
    personal_routing,
)
from cadence_mcp_bridge import personal_geometry as geometry
from cadence_mcp_bridge.library_visibility import check_visibility
from cadence_mcp_bridge.personal_bindings import bindings, semantic_markers
from cadence_mcp_bridge.personal_registration import (
    Data,
    Driver,
    Grant,
    Refused,
    digest,
    encode,
    read_local,
    require,
    reserve,
    sha,
)
from cadence_mcp_bridge.personal_repair import control, engine, related
from cadence_mcp_bridge.personal_solver import accept, lvs_findings

_FIXED_STEPS = ("place", "blind", "limit")
# Preserve the journal phase name for a caller-supplied replacement drawing.
_EDITS = (*_FIXED_STEPS, "repair", "manual")
_CHECKS = ("drc", "lvs", "repeat-drc", "repeat-lvs")


def now() -> datetime:
    return datetime.now(UTC)


def _pin(s: Any) -> str:
    require(isinstance(s, str) and re.fullmatch("[a-f0-9]{64}", s) and s != "0" * 64, "missing_pin")
    return str(s)


def _int(value: Any) -> int:
    require(type(value) is int and value >= 0, "counter_invalid")
    return int(value)


def _scope(site: Data, grant: Grant) -> None:
    require(sha(site) == grant.site_sha256, "site_changed")
    bindings(site)
    targets = site["targets"]
    require(grant.max_revisions <= len(targets) <= 99, "destinations")
    for key in ("library", "path"):
        require(len({s[key] for s in targets}) == len(targets), "destination_alias")
    cfg = site["reports"]
    for i, target in enumerate(targets, 1):
        require(
            target["library"] == f"{cfg['layout_prefix']}{i:02d}"
            and target["library"] != cfg["schematic_library"],
            "source_destination_collision",
        )
    require(
        site["cell"] == cfg["cell"]
        and _pin(site["source_sha256"]) == cfg["source_sha256"]
        and _pin(site["geometry"]["rule_pack"]) == cfg["pack_sha256"],
        "scope",
    )
    for key in ("deck_sha256", "runset_sha256"):
        for kind in ("drc", "lvs"):
            _pin(site[key][kind])


class Campaign:
    """A dedicated server serializes jobs. A pending on-disk intent blocks resends."""

    def __init__(self, base: Path, grant: Grant, site: Data, execute: Driver) -> None:
        _scope(site, grant)
        self.site = deepcopy(site)
        self.multi = "schematic" in site
        self.can_draw = "drawing" in site
        if self.can_draw:
            personal_draw.check_registration(self.site)
        require(
            self.multi or grant.controls not in personal_planes.SINGLE_CONTROLS, "control_profile"
        )
        self.audit = personal_planes.audit if self.multi else geometry.audit
        self.grant = grant
        self.execute = execute
        self.folder = base / grant.campaign
        self.guard = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.jobs: dict[str, Data] = {}
        self.pending: str | None = None
        self.token = sha(grant.model_dump())
        if not self.folder.exists():
            self.folder.mkdir(mode=0o700)
            reserve(
                self.folder / "enrollment.json",
                dict(
                    scope=self.token,
                    solver=digest(read_local(engine(site))),
                    seeds=[secrets.token_hex(16), secrets.token_hex(16)],
                    **({"drawing_engine": personal_draw.code_digest()} if self.can_draw else {}),
                ),
            )
        require(self.folder.resolve(strict=True) == self.folder, "campaign_path")
        self.enrolled = json.loads(read_local(self.folder / "enrollment.json"))
        require(self.enrolled["scope"] == self.token, "different_grant")
        # A released checker can read its receipts and acknowledge identical IDs.
        # A different checker must never extend the original campaign.
        self.replay_only = self.can_draw and self.enrolled.get("drawing_engine") == (
            "dc5371fc40695f194595281e763b67d5e65395d948083dc25be3d25fa734ef69"
        )
        if self.can_draw:
            require(
                self.replay_only
                or self.enrolled.get("drawing_engine") == personal_draw.code_digest(),
                "draw_code_changed",
            )
        self.token = sha(self.enrolled)
        self.state: Data = dict(
            phase="place",
            case="baseline",
            items=[],
            start=None,
            checks=0,
            edits=0,
            remaining=None,
            reason=None,
            accepted=None,
        )
        self._recover()

    def _recover(self) -> None:
        for p in sorted(self.folder.glob("*.intent")):
            cmd = json.loads(read_local(p))
            key = cmd["operation"]
            require(
                self.pending is None
                and p.stem == f"{len(self.jobs) + 1:04d}"
                and cmd["target"] == self.token
                and key not in self.jobs,
                "history_mismatch",
            )
            self.jobs[key] = dict(request=cmd, status="unresolved")
            q = p.with_suffix(".receipt")
            if not q.exists():
                self.pending = key
                self.state["reason"] = "unresolved"
                break
            item = json.loads(read_local(q, 64 << 20))
            require(item["request"] == cmd, "receipt_mismatch")
            self.token = sha(item)
            self.state = item["state"]
            self.jobs[key] = item
        require(
            len(list(self.folder.glob("*.receipt")))
            == len(self.jobs) - int(self.pending is not None),
            "history_mismatch",
        )

    def close(self) -> None:
        self.pool.shutdown(wait=True)

    def inspect(self) -> Data:
        with self.guard:
            s = self.state
            return dict(
                experimental=True,
                **({"replay_only": True} if self.replay_only else {}),
                phase=s["phase"],
                case=s["case"],
                target=self.token,
                current_capacity="UNVERIFIED",
                cell=self.site["cell"],
                source_sha256=self.site["source_sha256"],
                checks=s["checks"],
                revisions=len(s["items"]),
                edits=s["edits"],
                start=s["start"],
                remaining_bytes=s["remaining"],
                dedicated_bytes=s.get("dedicated"),
                volume_decrease_bytes=s.get("volume_changes"),
                accepted_revision=s["accepted"],
                limits={
                    k: v
                    for k, v in self.grant.model_dump().items()
                    if k not in ("adapter_sha256", "site_sha256", "campaign")
                },
                reason=s["reason"],
                pending=self.pending,
                operations=list(self.jobs),
                solver_sha256=self.enrolled["solver"],
                seed_commitments=[sha(x) for x in self.enrolled["seeds"]],
            )

    def lookup(self, key: str, full: bool) -> Data:
        with self.guard:
            require(key in self.jobs, "unknown_operation")
            job = self.jobs[key]
            info = dict(operation=key, status=job["status"])
            if full and "result" in job:
                info["result"] = deepcopy(job["result"])
            return info

    def drawing_inputs(self) -> Data:
        require(not self.replay_only, "draw_code_changed")
        require(self.can_draw, "draw_not_registered")
        return personal_draw.inputs(self.site, self.grant.site_sha256)

    def preview(self, target: str, plan: Data) -> Data:
        require(not self.replay_only, "draw_code_changed")
        with self.guard:
            require(
                self.can_draw
                and self.pending is None
                and target == self.token
                and self.grant.controls == "none"
                and (
                    self.state["phase"] == "place"
                    or (self.state["phase"] == "repair" and self.state.get("drawing"))
                ),
                "draw_not_available",
            )
            require(sha(self.site) == self.grant.site_sha256, "site_changed")
            candidate = personal_draw.compile_plan(self.site, plan)
            personal_draw.check_novel(self.state, candidate)
            return candidate

    def submit(self, operation: str, target: str, action: str, plan: Data | None = None) -> Data:
        require(str(UUID(operation, version=4)) == operation, "operation_id")
        cmd: Data = dict(operation=operation, target=target, action=action)
        require((plan is not None) == (action == "draw"), "draw_argument")
        if plan is not None:
            require(self.can_draw and self.grant.controls == "none", "draw_not_authorized")
            personal_draw.validate_plan(plan)
            cmd["drawing"] = deepcopy(plan)
        with self.guard:
            if operation in self.jobs:
                job = self.jobs[operation]
                require(cmd == job["request"], "operation_conflict")
                return dict(operation=operation, status=job["status"])
            require(self.pending is None and self.token == target, "stale_or_pending")
            phase = self.state["phase"]
            require(
                action == "stop"
                and phase in _EDITS + _CHECKS
                or (action == "apply" and phase in _FIXED_STEPS and not self.state.get("drawing"))
                or (
                    action == "draw"
                    and (phase == "place" or (phase == "repair" and self.state.get("drawing")))
                )
                or (action == "verify" and phase in _CHECKS),
                "unexpected_phase",
            )
            if plan is not None:
                # Invalid proposals never reserve a write or consume a revision.
                require(sha(self.site) == self.grant.site_sha256, "site_changed")
                candidate = personal_draw.compile_plan(self.site, cmd["drawing"])
                personal_draw.check_novel(self.state, candidate)
            return self._enqueue(cmd)

    def _enqueue(self, cmd: Data) -> Data:
        """Called under the campaign lock after validating a fresh request."""
        require(not self.replay_only, "draw_code_changed")
        operation = cmd["operation"]
        state = deepcopy(self.state)
        if state["start"] is None:
            state["start"] = now().isoformat()
        p = self.folder / f"{len(self.jobs) + 1:04d}.intent"
        reserve(p, cmd)
        self.pending = operation
        self.jobs[operation] = dict(request=cmd, status="pending")
        self.pool.submit(self._task, cmd, p, state)
        return dict(operation=operation, status="pending")

    def _reference_trial(self, s: Data) -> bool:
        """Only the registered single-gap qualification can await manual selection."""
        if not (
            self.multi
            and not self.can_draw
            and not s.get("drawing")
            and self.grant.controls == "metal_gap"
            and (self.grant.max_revisions, self.grant.max_checks, self.grant.max_edits) == (3, 9, 1)
            and (s["case"], s["checks"], s["edits"], s["accepted"]) == ("blind", 5, 0, 2)
            and len(s["items"]) == 2
        ):
            return False
        first, second = s["items"]
        report = second["drc"]
        clean, broken = first["plan"], second["plan"]
        if not (
            first.get("qualified") is True
            and not first["flags"]
            and (first["origin"], first["revision"], first["parent"]) == ("place", 1, None)
            and (second["origin"], second["revision"], second["parent"]) == ("blind", 2, 1)
            and report["complete"] is True
            and report["verdict"] == "VIOLATIONS"
            and type(report["total"]) is int
            and report["total"] == len(report["markers"]) == 1
            and report["unbound_pins"] == []
            and semantic_markers(self.site, report)[0]["rule"] == "spacing"
            and encode(dict(broken, wires=broken["wires"][:-1])) == encode(clean)
        ):
            return False
        wire = broken["wires"][-1]
        marker = report["markers"][0]
        # The control extends upward to the gap. A marker elsewhere on the
        # same conductor is insufficient. Inventory order can differ from plan order.
        x0, _, x1, end = wire["box"]
        left, bottom, right, top = marker["box"]
        measured = personal_planes.state(self.site, broken)
        return (
            marker["layer"] == wire["layer"] == "Metal2"
            and wire["id"] in marker["object_ids"]
            and all(type(value) is int for value in marker["box"])
            and left < right
            and bottom < top
            and max(x0, left) <= min(x1, right)
            and bottom <= end <= top
            and bool(measured.issues)
            and all(
                issue.kind == "spacing"
                and issue.layer == wire["layer"]
                and any(measured.metal[i].box == tuple(wire["box"]) for i in issue.indices)
                for issue in measured.issues
            )
        )

    def _check_reference(self, cmd: Data, s: Data) -> None:
        require(
            s["phase"] == "manual" and s["reason"] is None and self._reference_trial(s),
            "reference_not_available",
        )
        self._time(s)
        require(sha(self.site) == self.grant.site_sha256, "site_changed")
        token = sha(self.enrolled)
        require(
            self.enrolled["scope"] == sha(self.grant.model_dump())
            and sha(json.loads(read_local(self.folder / "enrollment.json"))) == token,
            "reference_enrollment",
        )
        # Recheck both physical readbacks and the complete chain, including
        # all four checks qualifying the baseline, before reserving a copy.
        first, second = s["items"]
        for item in (first, second):
            path = self.folder / f"readback-{item['revision']}.json"
            raw = json.loads(read_local(path, 32 << 20))
            require(
                sha(raw) == item["readback"]
                and raw["readback_layout_sha256"] == item["layout"]
                and personal_oa.observe(self.site, raw)
                == item["observed"]
                == personal_planes.inventory(item["plan"]),
                "reference_readback",
            )
        for index, kind in enumerate(("oa", *_CHECKS, "oa", "drc"), 1):
            path = self.folder / f"{index:04d}.intent"
            request = json.loads(read_local(path))
            receipt = json.loads(read_local(path.with_suffix(".receipt"), 64 << 20))
            result = receipt["result"]
            item = first if index <= 5 else second
            require(
                request["target"] == token
                and request == receipt["request"]
                and request["action"] == ("apply" if kind == "oa" else "verify")
                and receipt["status"] == "complete"
                and result["kind"] == kind
                and result["revision"] == item["revision"]
                and result["layout_sha256"] == item["layout"]
                and sha(receipt) == sha(self.jobs.get(request["operation"])),
                "reference_history",
            )
            if kind == "oa":
                require(result["plan_sha256"] == sha(item["plan"]), "reference_history")
            else:
                report = result["report"]
                require(report == item[kind] and report["complete"] is True, "reference_history")
                if index <= 5:
                    verdict = "CLEAN" if kind.endswith("drc") else "MATCH"
                    require(
                        report["total"] == 0 and report["verdict"] == verdict, "reference_check"
                    )
            token = sha(receipt)
        require(token == cmd["target"] and sha(receipt["state"]) == sha(s), "reference_receipt")
        require(
            cmd["baseline_plan_sha256"] == sha(first["plan"])
            and encode(cmd["plan"]) == encode(first["plan"])
            and not self.audit(self.site, cmd["plan"]),
            "reference_plan",
        )

    def submit_reference_redraw(
        self, operation: str, target: str, plan: Data, baseline_plan_sha256: str
    ) -> Data:
        """Internal qualification only. Require an explicit full baseline and both pins."""
        require(str(UUID(operation, version=4)) == operation, "operation_id")
        require(type(plan) is dict, "reference_plan")
        cmd = dict(
            operation=operation,
            target=_pin(target),
            action="reference_redraw",
            plan=deepcopy(plan),
            baseline_plan_sha256=_pin(baseline_plan_sha256),
        )
        with self.guard:
            if operation in self.jobs:
                job = self.jobs[operation]
                require(encode(cmd) == encode(job["request"]), "operation_conflict")
                return dict(operation=operation, status=job["status"])
            require(self.pending is None and self.token == target, "stale_or_pending")
            require(len(self.jobs) == 7, "reference_not_available")
            self._check_reference(cmd, self.state)
            return self._enqueue(cmd)

    def _task(self, cmd: Data, p: Path, s: Data) -> None:
        key = cmd["operation"]
        try:
            if cmd["action"] == "stop":
                self._stop(s, "operator_stop")
                result: Data = {"stopped": True}
            else:
                result = self._step(s, cmd)
            status = "complete"
        except Exception as exc:
            # Do not publish native stdout, paths or arbitrary exception text.
            reason = str(exc) if isinstance(exc, Refused) else "unverified_execution"
            self._stop(s, reason)
            result = {"error": reason}
            status = "failed"
        receipt = dict(request=cmd, state=s, result=result, status=status)
        with self.guard:
            try:
                reserve(p.with_suffix(".receipt"), receipt)
            except OSError:
                self.jobs[key]["status"] = "unresolved"
                return
            self.state = s
            self.token = sha(receipt)
            self.jobs[key] = receipt
            self.pending = None

    @staticmethod
    def _stop(s: Data, reason: str) -> None:
        s.update(phase="stopped", reason=reason)

    def _time(self, s: Data) -> None:
        elapsed = (now() - datetime.fromisoformat(s["start"])).total_seconds()
        require(0 <= elapsed < self.grant.seconds, "deadline")

    def _prepare(self, s: Data) -> Data:
        items = s["items"]
        phase = s["phase"]
        require(len(items) < self.grant.max_revisions, "revision_limit")
        parent = None
        if phase == "place":
            z = personal_routing.plan(self.site) if self.multi else geometry.plan(self.site)
            flags = self.audit(self.site, z)
            require(
                not flags,
                "initial_" + flags[0].split(":")[0] if flags and self.multi else "initial_analog",
            )
        elif phase in ("blind", "limit"):
            require(
                self.grant.controls != "none"
                and (phase == "blind" or self.grant.controls == "blind_and_limit")
                and items[0].get("qualified")
                and items[-1].get("qualified"),
                "control_not_authorized",
            )
            parent = 1
            s.update(case=phase, edits=0, accepted=1)
            if self.grant.controls in personal_planes.SINGLE_CONTROLS:
                z = personal_planes.single_control(
                    self.site, items[0]["plan"], self.enrolled["seeds"][0], self.grant.controls
                )
            else:
                z = control(
                    self.site, items[0]["plan"], self.enrolled["seeds"][int(phase == "limit")]
                )
                require(len(self.audit(self.site, z)) == 2, "control_unverified")
        else:
            raise Refused("unexpected_phase")
        revision = len(items) + 1
        item = dict(
            revision=revision,
            case=s["case"],
            origin=phase,
            parent=parent,
            flags=self.audit(self.site, z),
            plan=z,
        )
        items.append(item)
        return item

    def _limit(self, s: Data) -> int:
        return 1 if s["case"] == "limit" else self.grant.max_edits

    def _step(self, s: Data, cmd: Data) -> Data:
        key = cmd["operation"]
        plan = cmd.get("drawing")
        self._time(s)
        require(
            sha(self.site) == self.grant.site_sha256
            and digest(read_local(engine(self.site))) == self.enrolled["solver"],
            "binding_changed",
        )
        phase = s["phase"]
        kind = "oa" if phase in _EDITS else phase
        if cmd["action"] == "reference_redraw":
            self._check_reference(cmd, s)
            item = dict(
                revision=3,
                parent=2,
                case=s["case"],
                origin="manual",
                flags=[],
                plan=deepcopy(cmd["plan"]),
            )
            s["items"].append(item)
            s["edits"] += 1
        elif plan is not None:
            require(kind == "oa" and self.can_draw, "draw_not_available")
            s["drawing"] = True
            item = personal_draw.prepare(self.site, s, plan, self.grant)
        elif kind == "oa":
            item = self._prepare(s)
        else:
            item = s["items"][-1]
            require(s["checks"] < self.grant.max_checks, "check_limit")
            s["checks"] += 1
        rev = item["revision"]
        z = item["plan"]
        oa = personal_oa if self.multi else geometry
        custom = s.get("drawing") is True
        native_plan = custom and kind == "oa" and "drawing_oa" in self.site
        native_expected: list[str] = []
        if custom:
            require(
                self.can_draw and self.enrolled["drawing_engine"] == personal_draw.code_digest(),
                "draw_code_changed",
            )
            drawing = personal_draw.validate_geometry(self.site, z["drawing"])
            require(drawing == item["validated"], "draw_validation_changed")
            if native_plan:
                create, reopen, native_expected = personal_draw_oa.render(
                    self.site, z["drawing"], rev
                )
        else:
            create, reopen, expected = oa.render(self.site, z, rev)
        drc_key = "repeat-drc" if kind == "repeat-lvs" else "drc"
        if kind.endswith("lvs"):
            require(
                item[drc_key]["verdict"] == "CLEAN" and not item[drc_key]["total"], "drc_required"
            )
        request: Data = dict(
            kind=kind,
            revision=rev,
            operation=key,
            parent=item["parent"],
            start=s["start"],
            seconds=self.grant.seconds,
            max_revisions=self.grant.max_revisions,
            max_checks=self.grant.max_checks,
            max_bytes=self.grant.max_bytes,
            check_seconds=self.grant.check_seconds,
            layout_sha256=item.get("layout"),
            plan=z,
            mandatory_failures=item["flags"],
            drc=item.get(drc_key) if kind.endswith("lvs") else None,
        )
        if custom:
            request.update(
                drawing=drawing,
                destination=self.site["targets"][rev - 1]["library"],
                source_sha256=self.site["source_sha256"],
                site_sha256=self.grant.site_sha256,
            )
            if native_plan:
                # Only the operator's fixed driver gets these internally produced programs.
                request.update(create=create, reopen=reopen)
        else:
            request.update(create=create, reopen=reopen, expected=expected)
        self._time(s)
        observation = self.execute(deepcopy(request))
        self._time(s)
        g = self._verify(s, observation, key, rev, kind)
        result: Data = dict(
            kind=kind,
            revision=rev,
            parent=item["parent"],
            case=item["case"],
            mandatory_failures=item["flags"],
            pack_sha256=z["rule_pack"],
            current_capacity="UNVERIFIED",
            backup_sha256=s["backup"],
            source_sha256=self.site["source_sha256"],
            remaining_bytes=s["remaining"],
            dedicated_bytes=g["total_dedicated_charge"],
            volume_decrease_bytes=g["total_volume_decrease"],
            protected_sha256=s["pins"],
            evidence_sha256=sha(observation),
        )
        if custom and kind == "oa":
            if native_plan:
                personal_draw_oa.check_frames(native_expected, g["saved"], g["reopened"])
            physical = personal_draw.read_drawing(
                self.site, g, drawing, self.site["targets"][rev - 1]["library"], rev
            )
            sessions = [g[origin]["session_sha256"] for origin in ("saved", "reopened")]
            used_sessions = s.setdefault("draw_sessions", [])
            require(not set(sessions).intersection(used_sessions), "draw_session_reused")
            used_sessions.extend(sessions)
            item.update(layout=_pin(g["readback_layout_sha256"]), observed=physical)
            require(
                all(other.get("layout") != item["layout"] for other in s["items"][:-1]),
                "revision_alias",
            )
            reserve(self.folder / f"readback-{rev}.json", g)
            item["readback"] = sha(g)
            result.update(
                observed=physical,
                plan_sha256=drawing["plan_sha256"],
                placement=drawing["placement"],
                wiring=drawing["wiring"],
            )
            s["phase"] = "drc"
        elif kind == "oa":
            physical = oa.observe(self.site, g)
            rows = sorted(g["reopen-clean"]["lines"][1:-1])
            require(
                rows == sorted(expected) == sorted(g["create-clean"]["lines"][1:-1])
                and self.audit(self.site, z) == item["flags"]
                and (
                    physical == personal_planes.inventory(z)
                    if self.multi
                    else physical["conductors"] == sorted(w["box"] for w in z["wires"])
                ),
                "reopen_mismatch",
            )
            item.update(layout=_pin(g["readback_layout_sha256"]), observed=physical)
            require(
                all(other.get("layout") != item["layout"] for other in s["items"][:-1]),
                "revision_alias",
            )
            reserve(self.folder / f"readback-{rev}.json", g)
            item["readback"] = sha(g)
            result.update(rows=len(rows), observed=physical, plan_sha256=sha(z))
            if self.multi and self.site["geometry"]["rules"].get("bulk_areas"):
                result["bulk_contacts"] = personal_routing.bulk_contacts(self.site)
            s["phase"] = "drc"
        else:
            readback = json.loads(read_local(self.folder / f"readback-{rev}.json", 32 << 20))
            require(sha(readback) == item["readback"], "readback_changed")
            name = kind.removeprefix("repeat-")
            fixed = g["registered_input"]
            require(
                fixed["layout_sha256"] == item["layout"]
                and fixed["closure_sha256"] == self.site["deck_sha256"][name]
                and fixed["runset_sha256"] == self.site["runset_sha256"][name]
                and fixed["target"] == self.site["targets"][rev - 1]["library"]
                and fixed["source_sha256"] == self.site["source_sha256"]
                and fixed["pack_sha256"] == z["rule_pack"],
                "verification_binding",
            )
            if custom:
                report = personal_reports.parse(self.site, g, readback, name, rev, drawing=True)
            else:
                report = personal_reports.parse(self.site, g, readback, name, rev)
            require(
                report["complete"]
                and report["total"] == len(report["markers"]) + lvs_findings(report).total(),
                "incomplete_report",
            )
            semantic_markers(self.site, report)
            if custom:
                personal_draw.relate(self.site, report, item["observed"])
            elif self.multi:
                personal_planes.related(report, z, self.site)
            else:
                related(report, z, self.site["geometry"]["rules"]["width"])
            item[kind] = report
            result.update(
                report=report,
                deck_sha256=fixed["closure_sha256"],
                runset_sha256=fixed["runset_sha256"],
                elapsed=g["monitor"]["elapsed_sec"],
            )
            self._advance(s, item, kind)
        if s["phase"] in _CHECKS and s["checks"] >= self.grant.max_checks:
            self._stop(s, "check_limit")
        if s["phase"] in _EDITS and rev >= self.grant.max_revisions:
            self._stop(s, "revision_limit")
        if kind == "oa":
            dest = self.site["targets"][rev - 1]
            result["library_visibility"] = check_visibility(
                dest["library"],
                dest["path"],
                {self.site["cell"] + "/layout"},
                item["layout"],
                g.get("ordinary_inventory"),
            ).model_dump(mode="json")
        if custom:
            result["design_review"] = item["design_review"]
        result.update(layout_sha256=item["layout"], next=s["phase"], reason=s["reason"])
        return result

    def _verify(self, s: Data, obs: Data, key: str, rev: int, kind: str) -> Data:
        g = obs["guest"]
        require(
            obs["operation"] == key
            and obs["host_stable"] is True
            and obs["registered_bindings_preserved"] is True
            and obs["local_gate"]["released"]
            and obs["global_check_count"] == s["checks"]
            and obs["global_revision_count"] == rev
            and obs["target"] == self.site["targets"][rev - 1]["library"]
            and obs["rc"] == 0,
            "operator_evidence",
        )
        require(
            g["state"] == "complete"
            and not g.get("blocked")
            and g["coordination"]["own_descriptor_released"] is True
            and all(
                g[k] is True
                for k in (
                    "stable",
                    "source_preserved",
                    "backup_verified",
                    "previous_preserved",
                    "existing_inputs_preserved",
                    "job_pages_preserved",
                    "older_campaigns_unchanged",
                )
            ),
            "preservation_failed",
        )
        pins = g["pins_before"]
        for field in (
            "technology_tree_sha256",
            "ordinary_sha256",
            "include_sha256",
            "fixed_kit_sha256",
        ):
            _pin(pins[field])
        require(
            g["pins_after"] == pins
            and s.setdefault("pins", sha(pins)) == sha(pins)
            and g["target_before"] == g["target_after"]
            and g["target_before"]["source_sha256"] == self.site["source_sha256"]
            and s.setdefault("backup", _pin(g["backup_sha256"])) == g["backup_sha256"],
            "fingerprint_changed",
        )
        # The whole-volume delta is a conservative stop signal only.
        require(type(g["total_volume_decrease"]) is int, "counter_invalid")
        guard_bytes = max(_int(g["total_dedicated_charge"]), g["total_volume_decrease"])
        left = _int(g["actual_remaining"])
        require(0 < left <= self.grant.max_bytes - guard_bytes, "disk_limit")
        s["remaining"] = left
        s["dedicated"] = g["total_dedicated_charge"]
        s["volume_changes"] = g["total_volume_decrease"]
        require(
            g["assura_runs"] == int(kind != "oa") and g["layout_writes"] == int(kind == "oa"),
            "unexpected_execution",
        )
        if kind != "oa":
            m = g["monitor"]
            require(
                m["seconds_limit"] == self.grant.check_seconds
                and m["reaped"]
                and not m["time_stop"]
                and not m["disk_stop"]
                and m["samples"]
                and 0 < m["elapsed_sec"] < self.grant.check_seconds,
                "monitor_failed",
            )
        return dict(g)

    def _advance(self, s: Data, item: Data, kind: str) -> None:
        report = item[kind]
        if kind.startswith("repeat-") and report["total"]:
            self._stop(s, "final_check_changed")
            return
        if item["origin"] == "repair" and kind in ("drc", "lvs"):
            prev = s["items"][item["parent"] - 1]
            check = (kind == "drc" and (prev["drc"]["total"] or report["total"])) or (
                kind == "lvs" and not prev["drc"]["total"]
            )
            if check:
                args = dict(old_lvs=prev["lvs"], new_lvs=report) if kind == "lvs" else {}
                if not accept(prev["drc"], item["drc"], prev["flags"], item["flags"], **args):
                    self._stop(s, "rejected_regression")
                    return
        if item["origin"] in ("limit", "blind"):
            mode = self.grant.controls
            unexpected = False
            if kind == "drc":
                if mode == "blind_and_limit":
                    unexpected = report["total"] != 2
                elif mode in ("metal_open", "via_open"):
                    unexpected = bool(report["total"])
                elif mode != "short_bridge":
                    unexpected = not report["total"]
            if kind == "lvs" and not report["total"]:
                unexpected = True
            if unexpected:
                self._stop(s, "unexpected_control")
                return
        if report["total"]:
            s["accepted"] = item["revision"]
            recent = [r[kind] for r in s["items"] if r["case"] == s["case"] and kind in r][-3:]
            if len(recent) == 3:
                signatures = [
                    {(m["rule"], m["layer"], tuple(m["box"])) for m in r["markers"]}
                    | set(lvs_findings(r))
                    for r in recent
                ]
                if set.intersection(*signatures):
                    self._stop(s, "persistent_finding")
                    return
                if recent[0]["total"] < recent[1]["total"] < recent[2]["total"]:
                    self._stop(s, "increasing")
                    return
            if kind == "drc" and self._reference_trial(s):
                s["phase"] = "manual"
            elif not s.get("drawing"):
                self._stop(s, "verification_findings")
            elif s["edits"] >= self._limit(s):
                self._stop(s, "edit_limit")
            else:
                s["phase"] = "repair"
            return
        if kind != "repeat-lvs":
            s["phase"] = {"drc": "lvs", "lvs": "repeat-drc", "repeat-drc": "repeat-lvs"}[kind]
            return
        if item["flags"]:
            self._stop(s, "mandatory_analog")
            return
        item["qualified"] = True
        s["accepted"] = item["revision"]
        s["phase"] = (
            {"baseline": "blind", "blind": "limit"}.get(s["case"], "complete")
            if self.grant.controls == "blind_and_limit"
            else (
                "blind"
                if self.grant.controls in personal_planes.SINGLE_CONTROLS
                and s["case"] == "baseline"
                else "complete"
            )
        )
