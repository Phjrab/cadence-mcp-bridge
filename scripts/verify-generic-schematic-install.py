"""Exercise the installed CLI and stdio server, or compare an existing enrollment by lookup."""

import argparse
import asyncio
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4, uuid5

from mcp import Client
from mcp.client.stdio import StdioServerParameters

import cadence_mcp_bridge
from cadence_mcp_bridge.generic_schematic_readback import expected_rows
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cli_result(catalog, case, action):
    args = ["--catalog", str(catalog), "--case", case]
    if action == "run":
        args.extend(["--wait-seconds", "0"])
    process = subprocess.run(
        [sys.executable, "-I", "-m", "cadence_mcp_bridge", "schematic", action, *args],
        cwd=catalog.parent,
        capture_output=True,
        timeout=120,
        check=False,
    )
    require(process.returncode in (0, 2), "installed CLI returned no stage result")
    return json.loads(process.stdout)


def absolute_leaf(path):
    return dict(path=str(path.resolve()), sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def document(path, value):
    path.write_text(json.dumps(value, allow_nan=False), encoding="utf-8")
    return absolute_leaf(path)


def same_stage(left, right):
    for key in (
        "operation_id",
        "status",
        "stage",
        "detail",
        "receipts",
        "evidence_verified",
        "complete",
        "acquisition_sha256",
        "measurement_sha256",
        "measurements",
        "functional_pass",
    ):
        require(left[key] == right[key], f"installed CLI and MCP disagree on {key}")


# Independently written fixture netlist. No model file, solver, PDK, VM or private enrollment.
AC = b"""simulator lang=spectre
global 0
include "/synthetic/models.scs" section=NN
subckt GsCommonSourceA2 gate drain vdd vss
MAMP (drain gate vss vss) gpdk090_nmos1v w=1.5u l=250n as=420f ad=420f ps=3.56u \\
    pd=3.56u m=(1)*(1) simM=(1)*(1)
RLOAD (vdd drain) resistor r=10k
CLOAD (drain vss) capacitor c=100f
ends GsCommonSourceA2
XCORE (vin vout vdd 0) GsCommonSourceA2
VSUP (vdd 0) vsource dc=1 type=dc
VDRIVE (vin 0) vsource dc=400m mag=1 type=dc
simulatorOptions options temp=27
ac ac start=1000 stop=1000000 dec=4
saveOptions options save=allpub
"""


def make_fixture(workspace, example):
    workspace.mkdir(parents=True, exist_ok=False)
    evidence = workspace / "evidence"
    evidence.mkdir()
    case = json.loads(example.read_bytes())
    case["operation_id"] = str(uuid4())
    case["definition"]["analyses"] = [
        a for a in case["definition"]["analyses"] if a["kind"] == "ac"
    ]
    case["rules"] = [r for r in case["rules"] if r["analysis"] == "ac"]
    spec = GenericSchematicCase.model_validate_json(json.dumps(case))
    enrolled = document(workspace / "original.json", case)
    case["rules"][0].update(start=1e6, stop=1e6)
    shifted = document(workspace / "shifted.json", case)
    cases = dict(original=enrolled, shifted=shifted)
    unavailable = {}
    for status in ("blocked", "failed"):
        case_id = uuid4()
        cases[status] = document(
            workspace / f"{status}.json", dict(case, operation_id=str(case_id))
        )
        unavailable[str(uuid5(case_id, "save"))] = status

    def artifact(name, value):
        path = evidence / name
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
        return dict(path=name, sha256=absolute_leaf(path)["sha256"])

    views = {
        f"{c.name}/{view}": hashlib.sha256(f"fixture:{c.name}/{view}".encode()).hexdigest()
        for c in spec.definition.circuits
        for view in (["schematic", "symbol"] if c.symbol else ["schematic"])
    }
    oa = artifact("views.json", views)

    def native(stage):
        return str(uuid5(UUID(spec.operation_id), stage))

    frame = [f"GENERIC_READBACK|{native('reopen')}"]
    frame.extend(
        "|".join((*key, *value))
        for key, value in expected_rows(spec.definition, design_library="LIB").items()
    )
    detached = artifact("detached.txt", "\n".join([*frame, "COMPLETE"]).encode())
    deck = artifact("circuit.scs", AC)
    trace = artifact(
        "trace.json",
        dict(
            analysis="ac",
            axis=[1000, 1e6],
            signals={
                "/vin": dict(unit="V", real=[1, 1], imag=[0, 0]),
                "/vout": dict(unit="V", real=[-3, -0.5], imag=[0, 0]),
            },
        ),
    )
    psf = dict(
        operation_id=native("solve_ac"),
        input_sha256=deck["sha256"],
        trace_sha256=trace["sha256"],
        psf_tree_sha256=hashlib.sha256(b"synthetic-psf").hexdigest(),
    )
    bundle = {
        "unavailable": unavailable,
        "save": dict(oa=oa),
        "reopen": dict(oa=oa, readback=detached),
        "netlist": dict(oa=oa, ac=deck),
        "solve_ac": dict(input=deck, trace=trace, psf=artifact("psf.json", psf)),
        "other-input": artifact("different.scs", AC.replace(b"r=10k", b"r=20k")),
        "other-psf": artifact("other-psf.json", dict(psf, operation_id=str(uuid4()))),
    }
    bindings = document(evidence / "fixture-artifacts.json", bundle)
    receiver = Path(__file__).parent / "fixtures" / "schematic-acceptance-site.py"
    site = document(
        workspace / "site.json",
        dict(
            schema_version=1,
            evidence_root=str(evidence),
            receiver=absolute_leaf(receiver),
            bindings=[bindings],
            design_library="LIB",
            model_include="/synthetic/models.scs",
            runtime_sha256=bindings["sha256"],
        ),
    )
    catalog = workspace / "catalog.json"
    document(
        catalog,
        dict(
            schema_version=1,
            site=site,
            journal=str(workspace / "fixture.sqlite"),
            cases=cases,
        ),
    )
    return catalog, evidence, spec


async def acceptance(workspace, example):
    catalog, evidence, spec = make_fixture(workspace.resolve(), example)
    scenario = evidence / "scenario"

    def set_mode(mode):
        scenario.write_text(mode, encoding="utf-8")

    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-m", "cadence_mcp_bridge", "schematic", "serve", "--catalog", str(catalog)],
        cwd=str(workspace.resolve()),
    )
    async with Client(params) as client:
        names = sorted(t.name for t in (await client.list_tools()).tools)
        require(names == ["cadence_schematic_lookup", "cadence_schematic_run"], "unexpected tools")

        async def call(action, case="original"):
            reply = await client.call_tool("cadence_schematic_" + action, {"case": case})
            require(
                not reply.is_error and reply.structured_content is not None,
                "MCP returned no stage result",
            )
            return reply.structured_content

        set_mode("pending")
        pending = cli_result(catalog, "original", "run")
        require(
            pending["status"] == "running" and pending["stage"] == "solve_ac",
            f"expected a pending solve: {pending}",
        )
        seen = await call("lookup")
        same_stage(pending, seen)
        require(seen["cost"]["site_submissions"] == 0, "lookup dispatched pending solve")
        for status in ("blocked", "failed"):
            response = await call("run", status)
            require(
                response["status"] == status and response["cost"]["site_submissions"] == 0,
                f"unexpected dispatch of {status} fixture",
            )
        set_mode("lost")
        response = await call("run")
        require(
            response["status"] == "unknown" and response["cost"]["site_submissions"] == 0,
            "resubmitted an already claimed ID after a lost reply",
        )
        for mode, reason in (("mixed-input", "RLOAD"), ("mixed-psf", "does not belong")):
            set_mode(mode)
            rejected = cli_result(catalog, "original", "lookup")
            require(
                rejected["status"] == "rejected" and reason in rejected["reason"],
                f"unexpected response to {mode}: {rejected}",
            )

        set_mode("ready")
        recovered = await call("lookup")
        require(
            recovered["complete"]
            and recovered["functional_pass"]
            and recovered["operation_id"] == spec.operation_id
            and recovered["evidence_verified"] == list(spec.stages)
            and recovered["cost"]["site_submissions"] == 0,
            "original completion not recovered",
        )
        cached = cli_result(catalog, "original", "lookup")
        same_stage(recovered, cached)
        resumed = await call("run")
        same_stage(cached, resumed)
        shifted = await call("lookup", "shifted")
        remeasured = cli_result(catalog, "shifted", "lookup")
        same_stage(shifted, remeasured)
        require(
            remeasured["receipts"] == cached["receipts"]
            and remeasured["complete"]
            and remeasured["acquisition_sha256"] == cached["acquisition_sha256"]
            and remeasured["measurement_sha256"] != cached["measurement_sha256"]
            and not remeasured["functional_pass"]
            and [x["measurements"][0]["value"] for x in (cached, remeasured)] == [-3, -0.5],
            "retained frequency-window remeasurement mismatch",
        )
        require(
            all(out["cost"]["site_calls"] == 0 for out in (cached, resumed, shifted, remeasured)),
            "completed measurement contacted site",
        )
        claims = [p.read_text(encoding="utf-8") for p in evidence.glob("*.claim")]
        require(sorted(claims) == sorted(spec.stages), "unexpected fixture dispatches")
    return dict(
        mode="synthetic_host_only",
        operation_id=spec.operation_id,
        stages=list(spec.stages),
        statuses=["running", "blocked", "failed", "unknown", "succeeded"],
        tools=names,
        rejected=["mixed-input", "mixed-psf"],
        receipts=cached["receipts"],
        original_gain=-3,
        changed_window_gain=-0.5,
        gain_unit="V/V",
        fixture_dispatches=len(claims),
        completed_lookup_submissions=0,
        native_calls=0,
    )


async def verify(catalog: Path, case: str) -> dict[str, object]:
    catalog = catalog.resolve(strict=True)
    base = ["-I", "-m", "cadence_mcp_bridge", "schematic"]
    start = perf_counter()
    local = cli_result(catalog, case, "lookup")
    command_seconds = perf_counter() - start
    params = StdioServerParameters(
        command=sys.executable,
        args=[*base, "serve", "--catalog", str(catalog)],
        cwd=str(catalog.parent),
    )
    start = perf_counter()
    async with Client(params) as client:
        listing = await client.list_tools()
        names = sorted(tool.name for tool in listing.tools)
        if names != ["cadence_schematic_lookup", "cadence_schematic_run"]:
            raise ValueError("unexpected tools in isolated schematic server")
        reply = await client.call_tool("cadence_schematic_lookup", {"case": case})
    remote = reply.structured_content
    if reply.is_error or remote is None:
        raise ValueError("isolated MCP lookup did not return evidence")
    if local["cost"]["site_submissions"] or remote["cost"]["site_submissions"]:
        raise ValueError("lookup submitted a native operation")
    same_stage(local, remote)
    if local["complete"] and (local["cost"]["site_calls"] or remote["cost"]["site_calls"]):
        raise ValueError("completed lookup contacted the site")
    return dict(
        case=case,
        operation_id=local["operation_id"],
        status=local["status"],
        stage=local["stage"],
        verified=local["evidence_verified"],
        receipts=local["receipts"],
        complete=local["complete"],
        measurements=local["measurements"],
        functional_pass=local["functional_pass"],
        cli_site_calls=local["cost"]["site_calls"],
        mcp_site_calls=remote["cost"]["site_calls"],
        tools=names,
        cli_seconds=command_seconds,
        mcp_seconds=perf_counter() - start,
        submissions=0,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--catalog", type=Path)
    mode.add_argument("--workspace", type=Path, help="Fresh synthetic acceptance directory")
    parser.add_argument("--example", type=Path)
    parser.add_argument("--case")
    args = parser.parse_args()
    origin = Path(cadence_mcp_bridge.__file__).resolve()
    if not origin.is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("run from the installed wheel environment")
    if args.catalog and args.case and not args.example:
        result = asyncio.run(verify(args.catalog, args.case))
    elif args.workspace and args.example and not args.case:
        result = asyncio.run(acceptance(args.workspace, args.example))
    else:
        parser.error("supply --catalog and --case, or --workspace and --example")
    print(json.dumps(result, sort_keys=True))
