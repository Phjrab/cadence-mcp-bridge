"""Standard fixed site receiver for native OA creation, independent reopen and ADE netlisting."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4, uuid5

from pydantic import Field

from cadence_mcp_bridge.generic_schematic_guest import stage_program
from cadence_mcp_bridge.generic_schematic_native import compile_native
from cadence_mcp_bridge.generic_schematic_workflow import (
    GenericSchematicCase,
    StageReceipt,
    digest,
    stage_request,
)
from cadence_mcp_bridge.operator_confirmation import _ssh
from cadence_mcp_bridge.operator_locations import DesignLocation
from cadence_mcp_bridge.operator_transport import run_fixed
from cadence_mcp_bridge.prelayout_operator import ContextPin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.runtime_context import resource_lock
from cadence_mcp_bridge.ssh_backend import OpenSshBackend
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class OperatorRelease(VariableModel):
    """Pinned site access, model route, original ADE seed and current accounting."""

    schema_version: Literal[1]
    context: ContextPin
    runtime_sha256: Digest
    provider_sha256: Digest
    native_route_count: int = Field(ge=1, le=256)
    witness_route: str = Field(pattern=r"^[A-Za-z0-9_-]{1,120}$")
    loader: ReportLeaf
    inventory: ReportLeaf
    state_copy: ReportLeaf
    seed_dir: str = Field(pattern=r"^/[A-Za-z0-9_./-]{1,512}$")
    seed_cell: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,80}$")
    seed_sha256: Digest
    campaign_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    reservation_count: int = Field(ge=0)
    reserved_bytes: int = Field(ge=0)

    def location(self) -> DesignLocation:
        ctx = self.context.resolve()
        if ctx.binding.runner_sha256 != self.runtime_sha256:
            raise ValueError("native runtime changed")
        return DesignLocation.from_context(ctx, self.seed_cell)


def _blob(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def _retain(path: Path, raw: bytes) -> None:
    try:
        with path.open("xb") as f:
            f.write(raw)
    except FileExistsError:
        if path.read_bytes() != raw:
            raise ValueError("site evidence changed") from None


def _perform(
    release: OperatorRelease,
    request: dict[str, Any],
    *,
    native_stage: str,
    stage_id: str,
    native_id: str,
    views: dict[str, str],
    action: str,
    case: GenericSchematicCase,
    location: DesignLocation,
) -> bytes:
    doc = case.definition
    data = dict(
        op=stage_id,
        native_op=native_id,
        stage=native_stage,
        action=action,
        case_sha256=case.acquisition_sha256,
        request_pin=digest({k: v for k, v in request.items() if k != "case"}),
        runtime=release.runtime_sha256,
        route_count=release.native_route_count,
        provider_sha256=release.provider_sha256,
        model_route=release.witness_route,
        ledger=dict(
            campaign_id=release.campaign_id,
            count=release.reservation_count,
            result_reserved_bytes=release.reserved_bytes,
        ),
        bench=doc.bench,
        cells=[c.name for c in doc.circuits],
        views={c.name: ["schematic"] + (["symbol"] if c.symbol else []) for c in doc.circuits},
        saved_views=views,
        seed=release.seed_dir,
        seed_pin=release.seed_sha256,
        workspace_root=location.workspace_root,
        design_library=location.design_library,
        seed_design=[location.design_library, release.seed_cell, "schematic"],
    )
    if native_stage in ("save", "reopen"):
        program, marker = compile_native(case, native_stage, stage_id, location=location)
        data.update(
            marker=marker,
            payload=base64.b64encode(program).decode("ascii"),
            program=hashlib.sha256(program).hexdigest(),
        )
    else:
        a = next(x for x in doc.analyses if x.kind == native_stage)
        if a.kind == "ac":
            inputs: dict[str, Any] = dict(
                analysis="ac",
                start_hz=a.start_hz,
                stop_hz=a.stop_hz,
                points_per_decade=a.points_per_decade,
            )
        elif a.kind == "tran":
            inputs = dict(
                analysis="tran", stop_s=a.stop_s, maxstep_s=a.max_step_s, method="gear2only"
            )
        else:
            inputs = dict(
                analysis="dc",
                mode="saved_operating_point",
                statement_sha256=hashlib.sha256(b"dcOp dc").hexdigest(),
            )
        data["inputs"] = inputs
    wire = stage_program(
        leaf_bytes(release.loader),
        leaf_bytes(release.inventory),
        leaf_bytes(release.state_copy),
        data,
    )
    ctx = release.context.resolve()
    if ctx.binding.runner_sha256 != release.runtime_sha256:
        raise ValueError("native runtime changed")
    if DesignLocation.from_context(ctx, release.seed_cell) != location:
        raise ValueError("operator design location changed")
    with resource_lock(ctx):
        rc, raw, err = run_fixed(
            _ssh(ctx.contracts.environment) + ["-"],
            wire,
            OpenSshBackend._ssh_environment(),
            timeout=50,
            limit=1048576,
        )
    if rc or err:
        raise ValueError("native transport stopped; reconcile the original stage")
    return raw


def operator_reply(envelope: dict[str, Any], release: OperatorRelease) -> dict[str, Any]:
    """Exchange a canonical stage request; reconcile each individual original UUID after restart."""
    q = envelope["request"]
    stage = q["stage"]
    action = envelope["action"]
    case = GenericSchematicCase.model_validate_json(_blob(q["case"]))
    root = Path(envelope["evidence_root"])
    if q != stage_request(case, stage, q["predecessor_sha256"], q["site_sha256"]) or action not in (
        "run",
        "status",
    ):
        raise ValueError("case or action differs from canonical stage binding")
    folder = root / q["operation_id"]
    folder.mkdir(exist_ok=True)
    reply = {
        k: q[k]
        for k in ("case_sha256", "site_sha256", "stage", "operation_id", "predecessor_sha256")
    }
    reply.update(artifacts={}, detail="")
    key = digest({k: v for k, v in q.items() if k != "case"})
    if stage.startswith("solve_"):
        return dict(
            reply, status="blocked", detail="Separate stock solve registration and grant required."
        )

    def phase_dir(s: str) -> Path:
        return root / str(uuid5(UUID(case.operation_id), s))

    if stage != "save":
        previous = phase_dir(case.stages[case.stages.index(stage) - 1]) / "terminal.json"
        if (
            not previous.exists()
            or digest(json.loads(previous.read_bytes())) != q["predecessor_sha256"]
        ):
            return dict(reply, status="blocked", detail="Missing authentic predecessor receipt")
        views = json.loads((phase_dir("save") / "oa.bin").read_bytes())
    else:
        views = {}
    existing = folder / "terminal.json"
    if existing.exists():
        sr = StageReceipt.model_validate_json(existing.read_bytes())
        if (sr.case_sha256, sr.site_sha256, sr.operation_id, sr.stage, sr.predecessor_sha256) != (
            case.acquisition_sha256,
            q["site_sha256"],
            q["operation_id"],
            stage,
            q["predecessor_sha256"],
        ):
            raise ValueError("prior terminal belongs to another scope")
        return sr.model_dump(mode="json")

    def artifact(role: str, raw: bytes) -> None:
        path = folder / (role + ".bin")
        _retain(path, raw)
        reply["artifacts"][role] = dict(
            path=path.relative_to(root).as_posix(), sha256=hashlib.sha256(raw).hexdigest()
        )

    location = release.location()
    if envelope.get("design_library", location.design_library) != location.design_library:
        raise ValueError("site and registered design library disagree")

    modes = [stage] if stage != "netlist" else [a.kind for a in case.definition.analyses]
    for index, mode in enumerate(modes):
        sid = q["operation_id"] if stage == mode else str(uuid5(UUID(q["operation_id"]), mode))
        slot = folder / (mode + "-claim.json")
        claimed = slot.exists()
        original = folder / (mode + "-native.json")
        if not claimed and (
            original.exists()
            or any((folder / (m + "-claim.json")).exists() for m in modes[index + 1 :])
        ):
            return dict(reply, status="unknown", detail="Incomplete native claim history")
        if not claimed and action == "status":
            if stage == "netlist" and index:
                return dict(
                    reply, status="running", detail=f"native_netlist_verified_prefix:{mode}"
                )
            return dict(reply, status="absent")
        if not claimed:
            try:
                with slot.open("xb") as f:
                    f.write(_blob(dict(id=str(uuid4()), scope=key)))
            except FileExistsError:
                claimed = True
        claim = json.loads(slot.read_bytes())
        nid = claim["id"]
        if claim["scope"] != key or UUID(nid).version != 4:
            raise ValueError("native slot differs from stage")
        if original.is_file():
            native = original.read_bytes()
        else:
            native = _perform(
                release,
                q,
                native_stage=mode,
                stage_id=sid,
                native_id=nid,
                views=views,
                action="status" if claimed else action,
                case=case,
                location=location,
            )
        record = json.loads(native)
        status = record["status"]
        if status in ("succeeded", "failed"):
            if (
                record["operation"] != sid
                or record["request_pin"] != key
                or record["stage"] != mode
            ):
                raise ValueError("native evidence differs from enrolled scope")
            _retain(original, native)
        if status != "succeeded":
            return dict(
                reply,
                status="unknown" if claimed and status == "absent" else status,
                detail=record.get("detail", "")[:480],
            )
        ev = record["evidence"]
        artifact("oa", _blob(ev["views"]))
        if stage == "reopen":
            # A historical job-local reopen alone cannot prove ordinary visibility.
            if "ordinary_library" in ev:
                expected_path = hashlib.sha256(location.library_path.encode("utf8")).hexdigest()
                if (
                    ev["ordinary_library"] != location.design_library
                    or ev.get("ordinary_path_sha256") != expected_path
                ):
                    raise ValueError("ordinary library differs from the persistent directory")
                artifact(
                    "ordinary",
                    _blob(dict(library=ev["ordinary_library"], views_sha256=digest(ev["views"]))),
                )
            artifact("readback", base64.b64decode(ev["readback"], validate=True))
        if stage == "netlist":
            raw = base64.b64decode(ev["raw"], validate=True)
            if hashlib.sha256(raw).hexdigest() != ev["original_input_sha256"]:
                raise ValueError("native HNL byte digest mismatch")
            artifact(mode, raw)
    reply["status"] = "succeeded"
    _retain(existing, _blob(reply))
    return reply


if __name__ == "__main__":
    envelope = globals()["envelope"]
    release = OperatorRelease.model_validate_json(
        leaf_bytes(ReportLeaf.model_validate(envelope["bindings"][0]))
    )
    print(json.dumps(operator_reply(envelope, release), ensure_ascii=True, allow_nan=False))
