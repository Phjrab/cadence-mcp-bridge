"""Collect original output from an enrolled VM solver operation in a separate OCEAN reader."""

from __future__ import annotations

import base64
import hashlib
import json
from typing import Literal
from uuid import UUID, uuid5

from pydantic import Field

from cadence_mcp_bridge.generic_schematic_psf import (
    GenericSolveBinding,
    build_reader,
    export_results,
)
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class CollectorBinding(VariableModel):
    runtime_sha256: Digest
    provider_sha256: Digest
    active_route_count: int = Field(ge=1, le=256)
    terminal_sha256: Digest
    source_cell_sha256: Digest
    state_sha256: Digest
    analysis_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,120}$")


class ExtractionFailure(VariableModel):
    """Original successful DC solver followed by a failed stock reader."""

    native_phase: Literal["EXTRACTION_FAILED"]
    terminal_sha256: Digest
    extracting_sha256: Digest
    spectre_log_sha256: Digest
    stock_frame_sha256: Digest
    stock_reader_sha256: Digest


def collector_program(
    case: GenericSchematicCase,
    binding: GenericSolveBinding,
    authority: CollectorBinding,
    *,
    jobs_root: str,
    runtime_loader: bytes,
    lookup_only: bool,
    recovery: ExtractionFailure | None = None,
) -> bytes:
    """Bind a site-authenticated terminal and PSF to the exact native read program."""
    reader = build_reader(case, binding, jobs_root=jobs_root)
    doc = dict(
        solution=binding.model_dump(mode="json"),
        authority=authority.model_dump(mode="json"),
        jobs_root=jobs_root,
        read_id=str(uuid5(UUID(binding.native_operation_id), "generic-psf-read")),
        reader_sha256=hashlib.sha256(reader).hexdigest(),
        reader=base64.b64encode(reader).decode("ascii"),
        lookup=lookup_only,
    )
    if recovery is not None:
        if binding.analysis != "dc" or authority.terminal_sha256 != recovery.terminal_sha256:
            raise ValueError("DC extraction recovery does not match the original terminal")
        doc["recovery"] = recovery.model_dump(mode="json")
        doc["read_id"] = str(uuid5(UUID(binding.native_operation_id), "recover-dc-extraction"))
    packet = base64.b64encode(json.dumps(doc, sort_keys=True).encode()).decode()
    return runtime_loader + f"\np=json.loads(base64.b64decode({packet!r}))\n".encode() + _GUEST


def collector_artifacts(
    case: GenericSchematicCase,
    binding: GenericSolveBinding,
    authority: CollectorBinding,
    *,
    jobs_root: str,
    original_receipt: bytes,
) -> dict[str, bytes]:
    """Validate and transfer the original receipt, native observation frame and current input."""
    if len(original_receipt) > 12 << 20:
        raise ValueError("collector receipt exceeds the transport bound")
    data = json.loads(original_receipt)
    if (
        data["status"] != "succeeded"
        or data["solution"] != binding.model_dump(mode="json")
        or data["authority"] != authority.model_dump(mode="json")
        or data["terminal_sha256"] != authority.terminal_sha256
    ):
        raise ValueError("stock PSF collector scope or terminal changed")
    frame = base64.b64decode(data["frame"], validate=True)
    actual_input = base64.b64decode(data["input"], validate=True)
    result = export_results(
        case,
        binding,
        jobs_root=jobs_root,
        raw_frame=frame,
        executed_input=actual_input,
        reader_sha256=data["reader_sha256"],
    )
    return dict(result, raw_frame=frame, collector=original_receipt)


_GUEST = rb"""
s=p["solution"];a=p["authority"]
rt,reg=load_native(dict(runner=a["runtime_sha256"],provider_sha256=a["provider_sha256"],
                        registered_route_count=a["active_route_count"]))
op=s["native_operation_id"];base=ROOT+"/"+rt.accounting.JOBS
assert base==p["jobs_root"] and re.match(r"^[a-f0-9-]{36}$",op)
job=base+"/"+op;work=job+"/work";tmp="/tmp/cadence-mcp-generic-psf-"+p["read_id"]
def pf():
    io=rt.gate.storage.PosixIO();fd=io.root(work)
    try:return rt.gate.storage.tree(io,fd,"psf",[0])[2]
    finally:os.close(fd)
def run():
    with rt.accounting.ReservationSession(ROOT) as lock:
        lock.check();ident=reg["identity_manifest_sha256"]
        rt.native.activation(rt.profile,a["runtime_sha256"])
        rt.native.history_guard(rt.profile,a["runtime_sha256"],ident,rt.modules["confirmation"])
        _,dom,_,uid=rt.modules["confirmation"].domain(rt.profile,ident);assert uid==500
        ledger=lock.observe(dom)
        row,=[(r,e) for r,e in ledger[1] if r["operation_id"]==op]
        assert row[1]["operation_id"]==op and row[0]["binding"]["plan_sha256"]==s["plan_sha256"]
        adm=json.loads(private_file(work+"/operation/admission.json",8192))
        jr=rt.operations.OperationJournal(ROOT,op,adm["plan"],rt.accounting)
        admission,ev=jr.events()
        assert admission==adm and sha(canonical(adm["plan"]))==s["plan_sha256"]
        assert adm["plan"]["request"]["analysis_id"]==a["analysis_id"]
        assert sha(canonical(ev[-1]))==a["terminal_sha256"]
        recover=p.get("recovery")
        if recover:
            assert s["analysis"]=="dc" and recover["native_phase"]=="EXTRACTION_FAILED"
            assert [v["phase"] for v in ev]==["RESERVED","DISPATCHED","RUNNING","EXTRACTING","EXTRACTION_FAILED"]
            assert sha(canonical(ev[-2]))==recover["extracting_sha256"]
            assert a["terminal_sha256"]==recover["terminal_sha256"]
            log=private_file(work+"/spectre.log",1048576)
            assert sha(log)==recover["spectre_log_sha256"]
            assert "Convergence achieved" in log and "dcOpInfo: writing operating point" in log
            assert re.search(r"(?m)^spectre completes with 0 errors?,",log)
            assert sha(private_file(work+"/reader.ocn",524288))==recover["stock_reader_sha256"]
            assert sha(private_file(work+"/generic-frame.txt",262144))==recover["stock_frame_sha256"]
        else:
            assert ev[-1]["phase"]=="SUCCEEDED"
        route,=[r for r in reg["routes"] if r["analysis_id"]==a["analysis_id"]]
        def protected():
            assert rt.copying.snapshot(route["source_cell"])["tree_sha256"]==a["source_cell_sha256"]
            assert rt.copying.snapshot(route["source_state"])["tree_sha256"]==a["state_sha256"]
            rt.gate.library_binding(route);rt.gate.model_binding(route)
        protected();assert pf()==s["psf_tree_sha256"]
        raw=private_file(work+"/input.scs",524288);assert sha(raw)==s["input_sha256"]
        before=rt.eda.size(job)
        if os.path.lexists(tmp):
            if os.path.isfile(tmp+"/receipt.json"):return private_file(tmp+"/receipt.json",12582912)
            return canonical(dict(status="unknown"))
        if p["lookup"]:return canonical(dict(status="absent"))
        os.umask(63);os.mkdir(tmp,448)
        reader=decode64(p["reader"]);assert sha(reader)==p["reader_sha256"]
        rt.eda.write(tmp+"/reader.ocn",reader)
        journal=type("ReadJob",(object,),dict(job=tmp,work=tmp))()
        t=rt.profile["tools"]["ocean"]
        assert rt.modules["probe"].digest_file(os.path.realpath(t["path"]))==t["sha256"]
        cdslib=work+"/cds.lib" if os.path.isfile(work+"/cds.lib") else job+"/cds.lib"
        assert os.path.isfile(cdslib) and os.path.realpath(cdslib)==cdslib
        rt.eda.program(lock,journal,[t["path"],"-nograph","-nocdsinit","-cdslib",cdslib,
                       "-log",tmp+"/cds.log","-restore",tmp+"/reader.ocn"],"reader",39,12582912)
        frame=private_file(tmp+"/generic-observed-frame.txt",8388608)
        assert frame.startswith("GS_PSF_V1|") and frame.splitlines()[-1].startswith("END|")
        protected();assert lock.observe(dom)==ledger and rt.eda.size(job)==before
        assert pf()==s["psf_tree_sha256"] and sha(private_file(work+"/input.scs",524288))==sha(raw)
        data=dict(status="succeeded",solution=s,authority=a,
            reader_sha256=sha(reader),terminal_sha256=sha(canonical(ev[-1])),
            input=base64.b64encode(raw),frame=base64.b64encode(frame))
        if recover:data.update(recovery=recover,read_id=p["read_id"])
        receipt=canonical(data)
        rt.eda.write(tmp+"/receipt.json",receipt);return receipt
sys.stdout.write(run())
"""
