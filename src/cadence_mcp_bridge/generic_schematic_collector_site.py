"""Fixed operator endpoint for a terminal stock solve and its original read-only PSF."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from cadence_mcp_bridge.generic_schematic_collector import (
    CollectorBinding,
    collector_artifacts,
    collector_program,
)
from cadence_mcp_bridge.generic_schematic_psf import GenericSolveBinding
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase
from cadence_mcp_bridge.operator_confirmation import _ssh
from cadence_mcp_bridge.operator_transport import run_fixed, run_repair_inventory
from cadence_mcp_bridge.prelayout_operator import ContextPin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes
from cadence_mcp_bridge.runtime_context import resource_lock
from cadence_mcp_bridge.ssh_backend import OpenSshBackend
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class CollectorEnrollment(VariableModel):
    """Inputs measured at registration, before the paid operation is claimed."""

    schema_version: Literal[1]
    context: ContextPin
    case_sha256: Digest
    native_operation_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    plan_sha256: Digest
    runtime_loader: ReportLeaf
    runtime_sha256: Digest
    provider_sha256: Digest
    active_route_count: int = Field(ge=1, le=256)
    analysis_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,120}$")
    source_cell_sha256: Digest
    state_sha256: Digest
    jobs_root: str


_DISCOVER = rb"""
rt,reg=load_native(dict(runner=p["runtime_sha256"],provider_sha256=p["provider_sha256"],
                        registered_route_count=p["active_route_count"]))
base=ROOT+"/"+rt.accounting.JOBS;op=p["native_operation_id"];assert base==p["jobs_root"]
job=base+"/"+op;work=job+"/work"
with rt.accounting.ReservationSession(ROOT) as lock:
    lock.check();ident=reg["identity_manifest_sha256"]
    rt.native.activation(rt.profile,p["runtime_sha256"])
    rt.native.history_guard(rt.profile,p["runtime_sha256"],ident,rt.modules["confirmation"])
    _,domain,_,uid=rt.modules["confirmation"].domain(rt.profile,ident);assert uid==500
    ledger=lock.observe(domain)
    row,=[(r,e) for r,e in ledger[1] if r["operation_id"]==op]
    assert row[1]["operation_id"]==op and row[0]["binding"]["plan_sha256"]==p["plan_sha256"]
    admission=json.loads(private_file(work+"/operation/admission.json",8192))
    assert sha(canonical(admission["plan"]))==p["plan_sha256"]
    assert admission["plan"]["request"]["analysis_id"]==p["analysis_id"]
    journal=rt.operations.OperationJournal(ROOT,op,admission["plan"],rt.accounting)
    adm,events=journal.events();assert adm==admission and events[-1]["phase"]=="SUCCEEDED"
    raw=private_file(work+"/input.scs",524288);io=rt.gate.storage.PosixIO();fd=io.root(work)
    try:psf=rt.gate.storage.tree(io,fd,"psf",[0])[2]
    finally:os.close(fd)
    route,=[r for r in reg["routes"] if r["analysis_id"]==p["analysis_id"]]
    assert rt.copying.snapshot(route["source_cell"])["tree_sha256"]==p["source_cell_sha256"]
    assert rt.copying.snapshot(route["source_state"])["tree_sha256"]==p["state_sha256"]
    rt.gate.library_binding(route);rt.gate.model_binding(route)
    assert lock.observe(domain)==ledger
    sys.stdout.write(canonical(dict(terminal_sha256=sha(canonical(events[-1])),
        psf_tree_sha256=psf,input_sha256=sha(raw),native_operation_id=op,
        plan_sha256=sha(canonical(admission["plan"])))))
"""


def collect_enrolled(
    envelope: dict[str, Any],
    enrollment: CollectorEnrollment,
) -> dict[str, Any]:
    """Consume the validated fixed-site envelope on its operator process's stdin."""
    q = envelope["request"]
    case = GenericSchematicCase.model_validate_json(json.dumps(q["case"]))
    result = q["stock_result"]
    if (
        (q["native_operation_id"], q["plan_sha256"])
        != (enrollment.native_operation_id, enrollment.plan_sha256)
        or q["case_sha256"] != enrollment.case_sha256
        or case.acquisition_sha256 != enrollment.case_sha256
        or q["stage"] not in ("solve_dc", "solve_ac", "solve_tran")
        or (result["operation_id"], result["plan_sha256"])
        != (enrollment.native_operation_id, enrollment.plan_sha256)
        or envelope["action"] not in ("run", "status")
    ):
        raise ValueError("stock operation differs from this collector enrollment")
    loader = leaf_bytes(enrollment.runtime_loader)
    ctx = enrollment.context.resolve()
    if ctx.binding.runner_sha256 != enrollment.runtime_sha256:
        raise ValueError("collector context runtime changed")
    args = _ssh(ctx.contracts.environment) + ["-"]
    env = OpenSshBackend._ssh_environment()
    payload = enrollment.model_dump_json(exclude={"runtime_loader", "context"}).encode()
    prefix = base64.b64encode(payload).decode("ascii")
    wire = loader + f"\np=json.loads(base64.b64decode({prefix!r}))\n".encode() + _DISCOVER
    with resource_lock(ctx):
        rc, facts, errors = run_fixed(args, wire, env, timeout=45, limit=1048576)
    if rc or errors:
        raise ValueError("registered original PSF discovery failed")
    actual = json.loads(facts)
    binding = GenericSolveBinding(
        case_sha256=case.acquisition_sha256,
        stage_operation_id=q["operation_id"],
        native_operation_id=enrollment.native_operation_id,
        analysis=q["stage"][6:],
        input_sha256=actual["input_sha256"],
        psf_tree_sha256=actual["psf_tree_sha256"],
        plan_sha256=enrollment.plan_sha256,
    )
    authority = CollectorBinding(
        **enrollment.model_dump(include=set(CollectorBinding.model_fields)),
        terminal_sha256=actual["terminal_sha256"],
    )
    if (actual["native_operation_id"], actual["plan_sha256"]) != (
        binding.native_operation_id,
        binding.plan_sha256,
    ):
        raise ValueError("stock discovery returned another solve")
    wire = collector_program(
        case,
        binding,
        authority,
        jobs_root=enrollment.jobs_root,
        runtime_loader=loader,
        lookup_only=envelope["action"] == "status",
    )
    with resource_lock(ctx):
        rc, receipt, errors = run_repair_inventory(args, wire, env)
    if rc or errors:
        raise ValueError("registered OCEAN reader stopped; look up its original receipt")
    answer = {
        k: q[k]
        for k in ("stage", "operation_id", "site_sha256", "case_sha256", "predecessor_sha256")
    }
    answer["artifacts"] = {}
    status = json.loads(receipt)["status"]
    if status in ("absent", "unknown"):
        return dict(answer, status=status)
    evidence = collector_artifacts(
        case, binding, authority, jobs_root=enrollment.jobs_root, original_receipt=receipt
    )
    evidence["terminal_custody"] = facts
    return persist_collection(Path(envelope["evidence_root"]), answer, evidence)


def persist_collection(
    root: Path, answer: dict[str, Any], evidence: dict[str, bytes]
) -> dict[str, Any]:
    folder = root / answer["operation_id"]
    folder.mkdir(exist_ok=True)
    for name, data in evidence.items():
        dest = folder / (name + ".bin")
        if dest.exists():
            if dest.read_bytes() != data:
                raise ValueError("retained stock results changed")
        else:
            with dest.open("xb") as f:
                f.write(data)
        answer["artifacts"][name] = {
            "path": dest.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    return dict(answer, status="succeeded")
