"""Render a fixed OA/HNL request for a pinned site receiver and its installed provider.

The site supplies its measured stock runtime loader, ordinary-library inventory
and ADE-state copy routines. Caller circuit data is encoded as JSON only.
"""

from __future__ import annotations

import base64
import json

# The workstation verifies these exact Python 2.6 program bytes.
GUEST = r"""
# Fixed stock guest for the generic schematic receiver (Cadence workstation CPython 2.6).
rt,registry=load_native(dict(runner=p["runtime"],registered_route_count=p["route_count"],provider_sha256=p["provider_sha256"]))
library=p["design_library"]
assert re.match(r"^[a-zA-Z][a-zA-Z0-9_]{0,63}\Z",library)
assert library.lower() not in ("mcp_grel_work","basic","analoglib","cdsdeftechlib")
assert p["seed_design"][0]==library
assert p["workspace_root"]==work==rt.profile["paths"]["workspace_root"]
assert rt.profile["paths"]["managed_root"]==work+"/.cadence_mcp"
root=work+"/"+library;targets={library:root}
ident=registry["identity_manifest_sha256"]
case=p["cells"];stage=p["stage"];op=p["op"];lease=p["native_op"]
assert os.path.realpath(root)==root and 2<=len(case)<=12 and len(set(case))==len(case)
stage_dir="/tmp/cadence-mcp-declared-"+op
assert all(re.match(r"^[A-Za-z][A-Za-z0-9_]{0,55}$",n) for n in case)
assert re.match(r"^[0-9a-f-]{36}$",op) and re.match(r"^[0-9a-f-]{36}$",lease)
def localwrite(loc,raw):
    fd=os.open(loc,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,384)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    return sha(raw)
def vues():
    out={}
    for n in case:
        for v in p["views"][n]:
            loc=n+"/"+v
            out[loc]=sha(read(root+"/"+loc+("/sch.oa" if v=="schematic" else "/symbol.oa"),1048576)[0])
    return out
def result(d):
    v=canonical(d);localwrite(stage_dir+"/receipt.json",v);return v
def phase():
    with rt.accounting.ReservationSession(ROOT) as lock:
        lock.check();rt.native.activation(rt.profile,p["runtime"]);rt.native.history_guard(rt.profile,p["runtime"],ident,rt.modules["confirmation"])
        _,domain,_,uid=rt.modules["confirmation"].domain(rt.profile,ident);assert uid==500
        ledger=lock.observe(domain);assert ledger[0]==p["ledger"] and all(end is not None for row,end in ledger[1])
        if os.path.lexists(stage_dir):
            assert json.loads(private_file(stage_dir+"/intent.json",8192))==dict(key=p["request_pin"],stage=stage)
            if os.path.isfile(stage_dir+"/receipt.json"):return private_file(stage_dir+"/receipt.json",1048576)
            return canonical(dict(status="unknown",detail="native intent exists without terminal evidence"))
        if p["action"]=="status":return canonical(dict(status="absent"))
        ordinary=library_report()
        if ordinary["resolved_targets"]!={library:[root]}:
            return canonical(dict(status="blocked",detail="Check the ordinary Virtuoso library mapping. Preserve conflicting definitions. If absent, obtain approval before adding DEFINE "+library+" <persistent OA directory> to the active cds.lib, then refresh Library Manager."))
        assert all(proc["name"]=="virtuoso" for proc in processes())
        fs=os.statvfs(root);assert fs.f_bavail*fs.f_frsize>rt.profile["limits"]["disk_floor_bytes"]+4194304
        competitors=dict((n,rt.eda.size(root+"/"+n)[2]) for n in sorted(os.listdir(root)) if os.path.isdir(root+"/"+n) and not n in case)
        if stage=="save":assert all(not os.path.lexists(root+"/"+n) for n in case)
        else:assert vues()==p["saved_views"]
        os.umask(63);os.mkdir(stage_dir,448);localwrite(stage_dir+"/intent.json",canonical(dict(key=p["request_pin"],stage=stage)))
        try:
            inc,=[r for r in registry["routes"] if r["analysis_id"]==p["model_route"]]
            rt.gate.model_binding(inc);rt.gate.library_binding(inc)
            libs=[(r["name"],r["path"]) for r in inc["libraries"] if r["name"]!=library]
            if stage in ("save","reopen"):
                run=stage_dir;tool=rt.profile["tools"]["virtuoso"]
                assert rt.modules["probe"].digest_file(os.path.realpath(tool["path"]))==tool["sha256"]
                localwrite(run+"/cds.lib","".join("DEFINE %s %s\n"%(k,v) for k,v in libs+[(library,root)]))
                source=decode64(p["payload"]);assert sha(source)==p["program"] and len(source)<=786432
                localwrite(run+"/main.il",source)
                temp=type("NativeRead",(object,),{})();temp.job=temp.work=run
                rt.eda.program(lock,temp,[tool["path"],"-nograph","-nocdsinit","-cdslib",run+"/cds.lib","-log",run+"/cds.log","-restore",run+"/main.il"],"virtuoso",40,2097152)
                log=read(run+"/cds.log",262144)[0]
                assert read(run+"/virtuoso.stdout",262144)[0].splitlines().count(p["marker"].encode("ascii"))==1 or log.splitlines().count("\\o "+p["marker"].encode("ascii"))==1
                data=dict(views=vues(),program=p["program"],log=sha(log))
                if stage=="reopen":
                    frame=private_file(run+"/reopened.txt",262144);assert frame.endswith("COMPLETE\n")
                    data["readback"]=base64.b64encode(frame)
                    data["ordinary_library"]=library
                    data["ordinary_path_sha256"]=sha(ordinary["resolved_targets"][library][0].encode("utf8"))
            else:
                assert stage in ("dc","ac","tran")
                job=ROOT+"/"+rt.accounting.JOBS+"/"+lease
                assert not os.path.lexists(job);os.mkdir(job,448)
                for tail in ("work","project","library","state-root","state-root/MCP_GREL_Work","observed"):
                    os.mkdir(job+"/"+tail,448)
                bench=p["bench"];anchor="Grel_"+lease.replace("-","_")
                for tail in ("state-root/MCP_GREL_Work/"+anchor,"state-root/MCP_GREL_Work/"+anchor+"/spectre"):
                    os.mkdir(job+"/"+tail,448)
                stash=dict((n,snapshot(root+"/"+n)) for n in case)
                seed=p["seed"];seedpin=p["seed_pin"];assert snapshot(seed)["tree_sha256"]==seedpin
                debt=dict(stash,detached_bench=stash[bench],seed= snapshot(seed));rt.eda.copy_capacity(debt,job,4194304-131072)
                for name in ("cdsinfo.tag","data.dm","tech.db","prop.xx"):
                    if os.path.isfile(root+"/"+name):localwrite(job+"/observed/"+name,read(root+"/"+name,262144)[0])
                for n,v in stash.items():
                    rt.copying.copy_owned(root+"/"+n,job+"/observed/"+n,v["tree_sha256"]);assert snapshot(job+"/observed/"+n)["content_sha256"]==v["content_sha256"]
                rt.copying.copy_owned(root+"/"+bench,job+"/library/"+anchor,stash[bench]["tree_sha256"])
                statepath=job+"/state-root/MCP_GREL_Work/"+anchor+"/spectre/state1"
                seed_copy(seed,statepath,seedpin,tuple(p["seed_design"]),("MCP_GREL_Work",anchor,"schematic"),job+"/project")
                localwrite(job+"/work/cds.lib","".join("DEFINE %s %s\n"%(k,v) for k,v in libs+[(library,job+"/observed"),("MCP_GREL_Work",job+"/library")]))
                prog=rt.modules["rendering"].netlist(os.path.dirname(job),"schematic","state1",[],p["inputs"],p["request_pin"],lease)
                localwrite(job+"/work/netlist.ocn",prog)
                tool=rt.profile["tools"]["ocean"];assert rt.modules["probe"].digest_file(os.path.realpath(tool["path"]))==tool["sha256"]
                temp=type("NativeHnl",(object,),{})();temp.job=job;temp.work=job+"/work"
                rt.eda.program(lock,temp,[tool["path"],"-nograph","-nocdsinit","-cdslib",temp.work+"/cds.lib","-log",temp.work+"/cds.log","-restore",temp.work+"/netlist.ocn"],"ocean",39,4194304)
                raw=read(rt.eda.find_input(job+"/project"),524288)[0]
                log=private_file(temp.work+"/ocean.stdout",131072)
                assert log.splitlines().count(("MCP_GENERIC_ADE_NETLIST|"+p["request_pin"]+"|"+lease).encode("ascii"))==1
                assert vues()==p["saved_views"] and all(stash[n]==snapshot(root+"/"+n) for n in case)
                localwrite(job+"/original-input.scs",raw)
                data=dict(views=vues(),raw=base64.b64encode(raw),program=sha(prog),original_input_sha256=sha(raw),cdf_seed=seedpin,native_hnl_id=lease,log=sha(log))
            assert sum(max(rt.eda.size(root+"/"+n)[:2]) for n in case) <= 2097152
            assert all(rt.eda.size(root+"/"+n)[2]==v for n,v in competitors.items())
            assert lock.observe(domain)==ledger and library_report()==ordinary
            return result(dict(status="succeeded",evidence=data,case_sha256=p["case_sha256"],stage=stage,request_pin=p["request_pin"],operation=op))
        except Exception as err:
            diags={}
            for folder in (stage_dir,ROOT+"/"+rt.accounting.JOBS+"/"+lease+"/work"):
                for leaf in ("cds.log","virtuoso.stdout","ocean.stdout","ocean.stderr"):
                    loc=folder+"/"+leaf
                    if os.path.isfile(loc):diags[leaf]=read(loc,262144)[0][-6000:].decode("latin1")
            return result(dict(status="failed",detail=str(err),diagnostics=diags,operation=op,stage=stage,request_pin=p["request_pin"]))
snapshot=rt.copying.snapshot
sys.stdout.write(phase())


"""  # noqa: E501


def stage_program(
    loader: bytes, inventory: bytes, state_copy: bytes, request: dict[str, object]
) -> bytes:
    encoded = base64.b64encode(
        json.dumps(
            request, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
        ).encode()
    ).decode("ascii")
    binding = f"\np=json.loads(base64.b64decode({encoded!r}))\n".encode("ascii")
    return b"\n".join((loader, inventory, state_copy, binding, GUEST.encode("ascii")))
