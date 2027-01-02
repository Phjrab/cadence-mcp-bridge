"""Isolated, offline-EDA published/candidate package transition verification.

Supply an independently hash-verified published wheel and its runtime lock, plus
the frozen candidate wheel and lock. No developer/real operator files are read.
Dependency downloads may occur; no SSH, EDA, native activation or real app runs.
All disposable evidence is retained, including on failure.
"""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from email.parser import BytesParser
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

# Each transition starts at the exact published wheel and runtime lock.
REPAIR_CANDIDATE = "2.3.0"
DESIGN_CANDIDATE = "2.4.0"
CHECK_SURFACES = (REPAIR_CANDIDATE, DESIGN_CANDIDATE)
PUBLISHED_PINS = {
    ("2.0.0", "2.1.0"): (
        "4633549b869ba8e6fc3b900454dbd96d96d51dd6e52d04bde3a78400d548203c",
        "272f9ba4528ee335b13bd838f582f141691b6a6c4afc8f4175ced14e5cc0831f",
    ),
    ("2.1.0", "2.2.0"): (
        "765086c9d173872d6512c96076431ab49b0b7d572dd40dd14b43a1f3eb28dfd3",
        "1a2078817a079d9935cfc349cb6ed2bf91ee2b67761ae47a4e3d6ae99299df5f",
    ),
    ("2.2.0", REPAIR_CANDIDATE): (
        "300c4fea553f6aeac4a88279520a6d09da7677ae8c376ddb7d10640d0f651535",
        "988a6b2a9f808d982df94f82626a41d13f76614088164379283457d0a377eddc",
    ),
    (REPAIR_CANDIDATE, DESIGN_CANDIDATE): (
        "cc81aea8489c40157ae1d1e37a62fecf225dc4f00cc27d5fd093d3190086c583",
        "988a6b2a9f808d982df94f82626a41d13f76614088164379283457d0a377eddc",
    ),
}
ADDITIONS_2_2 = frozenset({
    "cadence_cmos_delay_result", "cadence_layout_apply", "cadence_layout_diff",
    "cadence_layout_fork", "cadence_layout_inspect", "cadence_layout_plan",
    "cadence_layout_select", "cadence_storage_summary_v2",
})
OPERATION_ID = "8c3bb876-4c6a-4cc2-bf4a-0ec2977f7919"
LEGACY_SWEEP_KEY = "7f354fe5-655b-42bc-b25a-7fb66d519fbe"
NATIVE_SWEEP_ID = "b5ae8b42-1d27-47ae-86c4-ff59276d1d6e"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wheel_version(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        if len(names) != 1:
            raise ValueError("one wheel metadata member required")
        metadata = BytesParser().parsebytes(archive.read(names[0]))
        if metadata["Name"] != "cadence-mcp-bridge" or not metadata["Version"]:
            raise ValueError("bridge wheel required")
        return str(metadata["Version"])


def snapshot(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise ValueError("disposable state links are forbidden")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = sha(path)
    return result


def write_json(path: Path, value: Any) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, sort_keys=True, indent=2) + "\n")


@contextmanager
def ordinary_fixture_owner() -> Iterator[None]:
    """Use user ownership for this process's disposable Windows fixtures only.

    An elevated CI token can otherwise create administrator-owned files. This
    changes the process token's default object owner, never OS accounts, existing
    objects, ACLs or product guards; restore the token before leaving the probe.
    """
    if os.name != "nt":
        yield
        return
    from ctypes import wintypes as w

    api = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    api.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    api.GetTokenInformation.argtypes = [
        w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
    ]
    api.SetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    token = w.HANDLE()
    if not api.OpenProcessToken(kernel.GetCurrentProcess(), 0x88, ctypes.byref(token)):
        raise ValueError("cannot obtain fixture process token")

    def information(kind: int) -> Any:
        size = w.DWORD()
        api.GetTokenInformation(token, kind, None, 0, ctypes.byref(size))
        data = ctypes.create_string_buffer(size.value)
        if not api.GetTokenInformation(token, kind, data, size, ctypes.byref(size)):
            raise ValueError("cannot read fixture process token")
        return data

    previous = information(4)
    user = information(1)
    sid = ctypes.c_void_p.from_buffer(user)
    changed = False
    try:
        if not api.SetTokenInformation(token, 4, ctypes.byref(sid), ctypes.sizeof(sid)):
            raise ValueError("cannot set fixture object owner")
        changed = True
        yield
    finally:
        try:
            if changed and not api.SetTokenInformation(token, 4, previous, ctypes.sizeof(previous)):
                raise ValueError("cannot restore fixture object owner")
        finally:
            kernel.CloseHandle(token)


def clean_environment(workspace: Path) -> dict[str, str]:
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith("CADENCE_MCP_")
        and key.upper() not in {"PYTHONPATH", "PYTHONHOME", "PATH"}
    }
    # No external SSH/EDA executable can be located by the child bridge.
    env.update(PATH=str(workspace / "no-external-programs"), PYTHONUTF8="1")
    return env


def installed_files(wheel: Path) -> int:
    import cadence_mcp_bridge

    origin = Path(cadence_mcp_bridge.__file__).resolve()
    if not origin.is_relative_to(Path(sys.prefix).resolve()):
        raise ValueError("bridge must originate from the isolated environment")
    installed = Path(sysconfig.get_path("purelib"))
    with zipfile.ZipFile(wheel) as archive:
        names = [name for name in archive.namelist() if name.startswith("cadence_mcp_bridge/")]
        if not names:
            raise ValueError("empty bridge wheel")
        for name in names:
            if (installed / name).read_bytes() != archive.read(name):
                raise ValueError("installed source differs from the selected wheel")
        installed_sources = {
            path.relative_to(installed).as_posix()
            for path in (installed / "cadence_mcp_bridge").rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        }
        if installed_sources != set(names):
            raise ValueError("untracked package source remained after transition")
    return len(names)


def create_state(root: Path) -> None:
    from cadence_mcp_bridge.analysis_store import AnalysisStore
    from cadence_mcp_bridge.operator_operations import OperationPlan, OperationProgress

    root.mkdir(mode=0o700)
    frozen = OperationPlan.model_validate_json(json.dumps({
        "resource_domain_sha256": "a" * 64, "runner_sha256": "b" * 64,
        "ledger_ref": "synthetic-retained-ledger", "environment_sha256": "c" * 64,
        "design_sha256": "d" * 64, "pdk_sha256": "e" * 64, "grant_sha256": "f" * 64,
        "analysis": "dc", "request": {
            "schema_version": 1, "design_id": "synthetic-design", "analysis_id": "synthetic-dc",
            "values": [], "result_reservation_bytes": 1048576,
        },
    }))
    store = AnalysisStore(root / "analysis.sqlite3")
    if not store.admit_operation(OPERATION_ID, frozen):
        raise ValueError("fresh disposable admission failed")
    current = store.operation(OPERATION_ID)
    current = store.advance_operation(
        OPERATION_ID, current.progress, OperationProgress(phase="UNKNOWN_OUTCOME")
    )
    store.advance_operation(
        OPERATION_ID, current.progress,
        OperationProgress(phase="SUCCEEDED", remote_revision=1, provider_receipt_sha256="a" * 64),
    )
    seed_sweeps(root, frozen, store)
    values = {
        "operation-plan.json": json.loads(frozen.model_dump_json()),
        "context.json": {"synthetic": True, "journal": "analysis.sqlite3", "context": "retained"},
        "grant.json": {"synthetic": True, "spent": True, "execution_authorized": False},
        "shared-ledger.json": {"synthetic": True, "attempts": 7, "reserved_bytes": 7340032},
        "result.json": {"synthetic": True, "operation_id": OPERATION_ID, "retained": True},
        "client.json": {"mcpServers": {
            "unrelated-user-server": {"command": "preserve-me", "args": ["--keep"]},
            "cadence": {"command": "python", "args": ["-m", "cadence_mcp_bridge", "serve"]},
        }},
        # An existing durable account-scoped marker must survive an older package
        # which has no physical metadata API. This is a synthetic claim, not a
        # new claim in the actual OS account home or permission to collect.
        "account-home/.cadence-mcp-physical-intents-v1/spent.private.json": {
            "schema_version": 1, "status": "ATTEMPT_SPENT_NO_RETRY",
            "identity_sha256": "a" * 64, "plan_sha256": "b" * 64,
            "request_sha256": "c" * 64,
        },
    }
    for name, value in values.items():
        target = root / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(target, value)


def seed_sweeps(root: Path, frozen: Any, analysis_store: Any) -> None:
    """Use real installed stores, with disposable failed/unfinished fixtures."""
    from uuid import UUID

    from cadence_mcp_bridge.native_sweeps import (
        NativeSweepPlan,
        NativeSweepQuery,
        NativeSweepRequest,
        NativeSweepStore,
    )
    from cadence_mcp_bridge.operator_operations import OperationProgress, OperationRequest
    from cadence_mcp_bridge.sweeps import SweepRequest, SweepStore, SweepSubmission, make_plan

    legacy = SweepStore(root / "sweep.sqlite3")
    submission = SweepSubmission(
        plan=make_plan(SweepRequest.model_validate({
            "profile_id": "fixture-rc-transient", "axis": "resistance_ohm", "unit": "ohm",
            "values": ("900", "1000"),
            "fixed": {"capacitance_f": "1e-12", "stop_time_s": "1e-9"},
        })), experiment_key=UUID(LEGACY_SWEEP_KEY),
    )
    record = legacy.create_or_get(submission)
    record["points"][0].update(
        state="FAILED", measurement_value=False, quality="invalid",
        error="synthetic retained failure", phase="complete",
    )
    legacy.put(record)
    write_json(root / "legacy-sweep.json", {
        "synthetic": True, "submission": submission.model_dump(mode="json"), "record": record,
    })
    request = NativeSweepRequest.model_validate_json(json.dumps({
        "template": {**frozen.request.model_dump(mode="json"), "values": [
            {"logical_id": "synthetic-axis", "unit": "V", "value": "0.4"},
        ]}, "variable_id": "synthetic-axis", "values": ["0.4", "0.6"],
    }))
    plan = NativeSweepPlan(request=request, points=tuple(
        frozen.model_copy(update={"request": OperationRequest.model_validate_json(
            request.point_request(index).model_dump_json()
        )}) for index in range(2)
    ))
    query = NativeSweepQuery(sweep_id=NATIVE_SWEEP_ID, expected_plan_sha256=plan.plan_sha256)
    native = NativeSweepStore(analysis_store).admit(query, plan)
    for index, identity in enumerate(native.operation_ids):
        if not analysis_store.admit_operation(
            identity, plan.points[index], dispatch_intent=True, sweep_id=NATIVE_SWEEP_ID,
        ):
            raise ValueError("fresh disposable sweep child already admitted")
        if index == 0:
            progress = analysis_store.operation(identity).progress
            analysis_store.advance_operation(identity, progress, OperationProgress(
                phase="SUCCEEDED", remote_revision=1, provider_receipt_sha256="b" * 64,
            ))
    write_json(root / "native-sweep.json", {
        "synthetic": True, "query": query.model_dump(mode="json"),
        "record": native.model_dump(mode="json"),
    })


def state_replay(root: Path) -> None:
    from uuid import UUID

    from cadence_mcp_bridge.analysis_store import AnalysisStore
    from cadence_mcp_bridge.native_sweeps import (
        NativeSweepQuery,
        NativeSweepRecord,
        NativeSweepStore,
    )
    from cadence_mcp_bridge.operator_operations import OperationPlan
    from cadence_mcp_bridge.sweeps import SweepStore, SweepSubmission

    frozen = OperationPlan.model_validate_json((root / "operation-plan.json").read_bytes())
    store = AnalysisStore(root / "analysis.sqlite3")
    if store.operation(OPERATION_ID).progress.phase != "SUCCEEDED":
        raise ValueError("retained result state changed")
    if store.admit_operation(OPERATION_ID, frozen):
        raise ValueError("same-ID replay admitted duplicate work")
    legacy = json.loads((root / "legacy-sweep.json").read_bytes())
    sweeps = SweepStore(root / "sweep.sqlite3")
    submission = SweepSubmission.model_validate_json(json.dumps(legacy["submission"]))
    if sweeps.get(UUID(legacy["record"]["sweep_id"])) != legacy["record"] or (
        sweeps.create_or_get(submission) != legacy["record"]
    ):
        raise ValueError("retained legacy sweep or same-ID replay changed")
    native = json.loads((root / "native-sweep.json").read_bytes())
    query = NativeSweepQuery.model_validate_json(json.dumps(native["query"]))
    expected = NativeSweepRecord.model_validate_json(json.dumps(native["record"]))
    native_store = NativeSweepStore(store)
    if native_store.read(query) != expected or native_store.admit(query, expected.plan) != expected:
        raise ValueError("retained native sweep parent/child identities changed")
    for index, identity in enumerate(expected.operation_ids):
        phase = "SUCCEEDED" if index == 0 else "UNKNOWN_OUTCOME"
        if store.operation(identity).progress.phase != phase or store.admit_operation(
            identity, expected.plan.points[index], sweep_id=expected.sweep_id,
        ):
            raise ValueError("native sweep child replay admitted work or changed progress")


def account_claim(workspace: Path, state: Path, first: bool) -> None:
    """Run the installed durable API against a substituted disposable home.

    Only the OS-home lookup is substituted. Real owner/mode/namespace/fsync and
    exclusive-claim guards remain active. No real account-home path is accessed.
    """
    from cadence_mcp_bridge import physical_metadata as physical
    from cadence_mcp_bridge.environments import EnvironmentProfile

    profile = Path(physical.__file__).parent / "operator_starter/environment.json"
    environment = EnvironmentProfile.model_validate_json(profile.read_bytes())
    previous_home = physical._operator_home
    physical._operator_home = lambda: state / "account-home"
    try:
        if first:
            before = snapshot(state)
            physical._claim_intent(environment, "a" * 64, "b" * 64, "c" * 64)
            after = snapshot(state)
            if len(after) != len(before) + 1 or any(after.get(k) != v for k, v in before.items()):
                raise ValueError("explicit synthetic claim changed unrelated state")
            write_json(workspace / "preserved-with-claim.json", after)
        try:
            physical._claim_intent(environment, "a" * 64, "different-plan", "d" * 64)
        except FileExistsError:
            pass
        else:
            raise ValueError("installed durable intent admitted a duplicate claim")
    finally:
        physical._operator_home = previous_home


async def protocol(workspace: Path) -> dict[str, Any]:
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters

    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-X", "utf8", "-m", "cadence_mcp_bridge", "serve-operator"],
        env=clean_environment(workspace), cwd=str(workspace),
    )
    async with Client(parameters) as client:
        tools = await client.list_tools()
        declarations = {
            tool.name: tool.model_dump(mode="json", by_alias=True) for tool in tools.tools
        }
        version = wheel_version(workspace / "selected.whl")
        expected = 93 if version in ("2.2.0", *CHECK_SURFACES) else 85
        if len(declarations) != expected or len(declarations) != len(tools.tools):
            raise ValueError("v2 public tool inventory changed")
        identity = client.server_info
        if identity is None or identity.version != version:
            raise ValueError("handshake server version changed")
        designs = await client.call_tool("cadence_list_designs")
        if designs.is_error or designs.structured_content is None or (
            designs.structured_content["designs"] != []
        ):
            raise ValueError("unconfigured server inherited a circuit")
        # Unconfigured operator mode creates no backend or SSH executable lookup.
        # Its runtime and remote routes must reject instead of selecting a legacy
        # reference or any real operator journal from the process environment.
        for name in ("cadence_runtime_info_v2", "cadence_health"):
            denied = await client.call_tool(name)
            if not denied.is_error or "SETUP_REQUIRED" not in str(denied.content):
                raise ValueError("unconfigured operator route did not remain blocked")
    return declarations


def seed_settings(state: Path) -> None:
    """Create a 2.2 operator context using only the installed fictional starter."""
    import cadence_mcp_bridge

    starter = Path(cadence_mcp_bridge.__file__).parent / "operator_starter"
    binding = {
        "context_id": "preserved", "runner_sha256": "a" * 64,
        "authority_ref": "unverified", "ledger_ref": "preserved",
        "analysis_journal": str(state / "analysis.sqlite3"),
        "sweep_journal": str(state / "sweep.sqlite3"),
    }
    for key, field, filename in (
        ("environment", "environment_profile", "environment.json"),
        ("design", "design_registry", "designs.json"),
        ("pdk", "pdk_registry", "pdks.json"),
    ):
        path = state / filename
        shutil.copyfile(starter / filename, path)
        binding[field] = str(path)
        binding[key + "_sha256"] = sha(path)
    write_json(state / "runtime.json", {
        "schema_version": 1, "resource_state_root": str(state), "contexts": [binding],
    })


def cli_surface(parser: argparse.ArgumentParser) -> dict[str, Any]:
    commands: dict[str, Any] = {}

    def visit(node: argparse.ArgumentParser, command: str) -> None:
        arguments: dict[str, Any] = {}
        for arg in node._actions:
            if isinstance(arg, argparse._SubParsersAction):
                for name, child in arg.choices.items():
                    visit(child, (command + " " + name).strip())
                continue
            key = " ".join(arg.option_strings) or "@" + arg.dest
            arguments[key] = {
                "action": type(arg).__name__, "required": arg.required, "dest": arg.dest,
                "default": str(arg.default), "nargs": arg.nargs, "const": str(arg.const),
                "type": getattr(arg.type, "__name__", str(arg.type)),
                "choices": sorted(map(str, arg.choices)) if arg.choices is not None else None,
            }
        commands[command] = arguments

    visit(parser, "")
    return commands


# Only the published defaults may migrate to empty strings. Keep retired
# location strings out of the source tree and transition receipt.
_RETIRED_DEFAULTS = {
    "remote_root": "1137e1db163296aa4521ca89bd0a38842158c9a543e7be25fe819f16445abe90",
    "runner_path": "65840da774c55cfb0d2ed9800ebb88c190e84cafa65f651c09ccc08ec6d05260",
}


def retired_defaults(schema: dict[str, Any]) -> dict[str, str]:
    defaults = {}
    for name, pin in _RETIRED_DEFAULTS.items():
        value = schema["properties"][name].get("default")
        if not isinstance(value, str) or hashlib.sha256(value.encode()).hexdigest() != pin:
            raise ValueError("unexpected published config default: " + name)
        defaults[name] = value
    return defaults


def check_config_transition(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Compare the full schema after applying only the reviewed 2.2 to 2.3 delta."""
    expected = json.loads(json.dumps(old))
    for name in retired_defaults(old):
        expected["properties"][name]["default"] = ""
    if json.dumps(expected, sort_keys=True) != json.dumps(new, sort_keys=True):
        raise ValueError("installed compatibility mismatch: config")


def compatibility_probe(workspace: Path, state: Path, label: str) -> None:
    from cadence_mcp_bridge.__main__ import build_parser
    from cadence_mcp_bridge.config import BridgeConfig
    from cadence_mcp_bridge.runtime_context import OperatorService
    from cadence_mcp_bridge.server import create_server
    from cadence_mcp_bridge.service import CadenceService

    env = clean_environment(workspace)
    env.update(CADENCE_MCP_RUNTIME_MODE="operator",
               CADENCE_MCP_RUNTIME_SETTINGS_PATH=str(state / "runtime.json"),
               CADENCE_MCP_RUNTIME_CONTEXT_ID="preserved")
    result = run(
        [sys.executable, "-I", "-X", "utf8", "-m", "cadence_mcp_bridge", "config-check"],
        workspace, label + "-settings", environment=env, timeout=60,
    )
    observation = json.loads(result.stdout)
    if (
        observation["context_id"] != "preserved" or observation["remote_contact"] is not False
        or observation["execution_authorized"] is not False
        or observation["status"] != "RUNNER_SETUP_REQUIRED"
    ):
        raise ValueError("old settings did not resolve to an unverified, isolated context")
    # Replay the old generated client environment against each installed wheel.
    # The registered operator context must still win without enabling transport.
    schema = BridgeConfig.model_json_schema()
    published = schema if label == "published-before" else json.loads(
        (workspace / "published-before-compat.json").read_bytes()
    )["config"]
    # The published 2.3 wheel already has empty transport defaults.
    cleared = all(published["properties"][k].get("default") == "" for k in _RETIRED_DEFAULTS)
    defaults = {} if cleared else retired_defaults(published)
    env.update({"CADENCE_MCP_" + k.upper(): v for k, v in defaults.items()})
    replay = run(
        [sys.executable, "-I", "-X", "utf8", "-m", "cadence_mcp_bridge", "config-check"],
        workspace, label + "-legacy-settings", environment=env, timeout=60,
    )
    if json.loads(replay.stdout) != observation:
        raise ValueError("retired operator defaults changed the registered context")
    # Only ask for declarations. Never admit a native operation or load a real profile.
    service = OperatorService(None)
    service.native_operations = MagicMock()
    tools = asyncio.run(create_server(cast(CadenceService, service)).list_tools())
    native = {t.name: t.model_dump(mode="json", by_alias=True) for t in tools}
    if len(tools) != len(native) or len(native) != 113:
        raise ValueError("conditional tool inventory changed")
    write_json(workspace / (label + "-compat.json"), {
        "cli": cli_surface(build_parser()), "config": schema,
        "context_sha256": observation["context_sha256"], "native": native,
    })


# Compare every declaration including the v5 readability definition shared
# by the three conditional research tools. No unrelated change is allowed.
_LAYOUT = {f"cadence_layout_{action}" for action in (
    "apply", "diff", "fork", "inspect", "plan", "select"
)}
_SCHEMATIC = {"cadence_plan_registered_mos_change"}
_RESEARCH_PINS = {
    "cadence_plan_research_mos_block": (
        "87ed8e04928713c6399028ce489ea5c52eb0c30f2d94fba4df583490b6b97821",
        "cdda80fe7e6ae2e1a5aad628ab18697596dce0abb59e02b7454d1649f190f5ed",
    ),
    "cadence_validate_research_circuit": (
        "713762251f32e7b182dd620396c2135638f2ad4f8e9aca8fbe4afea4b469c9b8",
        "2e5b7c4e6b268aea941073bb67f87f38d66bfe51eb532d3a5f17af4f8bb23b80",
    ),
    "cadence_verify_research_mos_block": (
        "b6d1b8c64664da3faea647683b79a18cbf7fe34be36ced3039afcee0a139bd1f",
        "b72dd72a797f21a79dae623a03c629a8a5953c9fff966598ba744a50218ad0cb",
    ),
}


def check_design_declarations(old: dict[str, Any], new: dict[str, Any], *, native: bool) -> None:
    def pin(tool: Any) -> str:
        raw = json.dumps(tool, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(raw).hexdigest()

    expected = dict(old)
    if native:
        for name, pins in _RESEARCH_PINS.items():
            if (pin(old.get(name)), pin(new.get(name))) != pins:
                raise ValueError("unexpected planning declaration: " + name)
            expected[name] = new[name]
    for name in _LAYOUT | (_SCHEMATIC if native else set()):
        prefix = (
            "Read cadence://rules/layout and cadence://rules/power-ground first. "
            if name in _LAYOUT else "Read cadence://rules/schematic first. "
        )
        if name not in old:
            raise ValueError("missing published declarations")
        expected[name] = dict(old[name], description=prefix + old[name]["description"])
    if expected != new:
        raise ValueError("published declarations changed outside reviewed design rules")


def compare_surfaces(
    surfaces: list[dict[str, Any]], candidate: str = REPAIR_CANDIDATE,
) -> dict[str, Any]:
    old, new, rollback, restored = surfaces
    if old != rollback or new != restored:
        raise ValueError("installed command or settings replay differs")
    design = candidate == DESIGN_CANDIDATE
    if design:
        if json.dumps(old["config"], sort_keys=True) != json.dumps(new["config"], sort_keys=True):
            raise ValueError("installed compatibility mismatch: config")
        check_design_declarations(old["native"], new["native"], native=True)
    else:
        check_config_transition(old["config"], new["config"])
        if old["native"] != new["native"]:
            raise ValueError("installed compatibility mismatch: native")
    if old["context_sha256"] != new["context_sha256"]:
        raise ValueError("installed compatibility mismatch: context_sha256")
    for command, options in old["cli"].items():
        if command not in new["cli"]:
            raise ValueError("published command missing")
        after = new["cli"][command]
        if any(v["required"] for k, v in after.items() if k not in options):
            raise ValueError("published command gained a required argument")
        for key, value in options.items():
            actual = after.get(key)
            if actual is None:
                raise ValueError("published argument missing")
            if value["choices"] is not None and actual["choices"] is not None and (
                set(value["choices"]) <= set(actual["choices"])
            ):
                actual = {**actual, "choices": value["choices"]}
            if value != actual:
                raise ValueError("published argument changed")
    return {
        "preserved_parser_nodes": len(old["cli"]), "candidate_parser_nodes": len(new["cli"]),
        "conditional_declarations_equal": sum(
            v == new["native"][k] for k, v in old["native"].items()
        ),
        "settings_schema_and_context_digest_equal": design,
        "settings_schema_equal_except_retired_defaults": True,
        "settings_defaults_cleared": [] if design else sorted(_RETIRED_DEFAULTS),
        "context_digest_equal": True,
    }


def probe(workspace: Path, wheel: Path, label: str, compatibility: bool) -> None:
    with ordinary_fixture_owner():
        installed_probe(workspace, wheel, label, compatibility)


def installed_probe(workspace: Path, wheel: Path, label: str, compatibility: bool) -> None:
    import cadence_mcp_bridge

    version = wheel_version(wheel)
    if importlib.metadata.version("cadence-mcp-bridge") != version:
        raise ValueError("distribution version differs")
    if cadence_mcp_bridge.__version__ != version:
        raise ValueError("runtime version differs")
    matched = installed_files(wheel)
    state = workspace / "state"
    if not state.exists():
        if label != "published-before":
            raise ValueError("retained state is missing; never reinitialize after transition")
        create_state(state)
        if compatibility:
            seed_settings(state)
        write_json(workspace / "preserved.json", snapshot(state))
    extended = workspace / "preserved-with-claim.json"
    baseline = extended if extended.exists() else workspace / "preserved.json"
    expected = json.loads(baseline.read_bytes())
    if snapshot(state) != expected:
        raise ValueError("transition modified operator files before probe")
    state_replay(state)
    if version in ("2.1.0", "2.2.0", *CHECK_SURFACES):
        account_claim(workspace, state, first=not extended.exists())
        expected = json.loads(extended.read_bytes())
    # Wheel selection is a disposable probe input outside protected state.
    (workspace / "selected.whl").write_bytes(wheel.read_bytes())
    declarations = asyncio.run(protocol(workspace))
    write_json(workspace / (label + "-tools.json"), declarations)
    if compatibility:
        compatibility_probe(workspace, state, label)
    if snapshot(state) != expected:
        raise ValueError("probe modified retained operator state")
    result = run(
        [sys.executable, "-I", "-X", "utf8", "-m", "cadence_mcp_bridge", "--version"],
        workspace, label + "-cli-version", environment=clean_environment(workspace), timeout=30,
    )
    if result.stdout.decode("utf-8").strip() != version:
        raise ValueError("CLI version differs")
    write_json(workspace / (label + "-receipt.json"), {
        "status": "PASS", "version": version, "wheel_sha256": sha(wheel),
        "installed_package_files_equal": matched, "retained_state_files": len(expected),
        "duplicate_operation_admitted": False, "public_tools": len(declarations),
        "remote_contact": False, "native_runtime_activated": False,
        "protocol_mode": "UNCONFIGURED_OPERATOR_EMPTY_CATALOG_SETUP_REQUIRED",
        "populated_sweep_replay": "LEGACY_FAILED_NOT_RUN_NATIVE_SUCCEEDED_UNKNOWN_SAME_IDS",
        "scope": "ISOLATED_INSTALLED_SYNTHETIC_HOST_TRANSITION_NOT_VM_OR_APP",
        "account_claim_scope": (
            "INSTALLED_DURABLE_API_SYNTHETIC_HOME_DUPLICATE_DENIED"
            if version != "2.0.0" else "PRESERVED_MARKERS_NO_METADATA_API_IN_2_0"
        ),
    })


def _captured_bytes(value: bytes | str | None) -> bytes:
    return value.encode("utf-8") if isinstance(value, str) else value or b""


def run(
    command: list[str], workspace: Path, label: str, *,
    environment: dict[str, str] | None = None, timeout: float = 600,
) -> subprocess.CompletedProcess[bytes]:
    try:
        result = subprocess.run(
            command, cwd=workspace, env=environment, capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as error:
        (workspace / (label + ".stdout.log")).write_bytes(_captured_bytes(error.stdout))
        (workspace / (label + ".stderr.log")).write_bytes(_captured_bytes(error.stderr))
        write_json(workspace / (label + ".timeout.json"), {
            "status": "TIMEOUT", "timeout_seconds": timeout,
            "partial_output_preserved": True,
        })
        raise ValueError("transition step timed out; retained logs: " + label) from None
    except OSError as error:
        (workspace / (label + ".stdout.log")).write_bytes(b"")
        (workspace / (label + ".stderr.log")).write_bytes(b"")
        write_json(workspace / (label + ".launch-error.json"), {
            "status": "START_FAILED", "error_type": type(error).__name__,
            "errno": error.errno, "winerror": getattr(error, "winerror", None),
            "captured_output_available": False,
        })
        raise ValueError("transition step could not start; retained logs: " + label) from None
    (workspace / (label + ".stdout.log")).write_bytes(result.stdout)
    (workspace / (label + ".stderr.log")).write_bytes(result.stderr)
    if result.returncode:
        raise ValueError("transition step failed; retained logs: " + label)
    return result


def compare_catalogs(catalogs: list[dict[str, Any]], candidate_version: str) -> list[str]:
    """Compare complete old declarations and both legs of the installed replay."""
    published, upgraded, rollback, restored = catalogs
    if published != rollback or upgraded != restored:
        raise ValueError("rollback or restored declarations differ")
    if candidate_version == DESIGN_CANDIDATE:
        if len(published) != 93:
            raise ValueError("published declarations missing")
        check_design_declarations(published, upgraded, native=False)
        return []
    count = 93 if candidate_version == REPAIR_CANDIDATE else 85
    if len(published) != count or any(upgraded.get(k) != v for k, v in published.items()):
        raise ValueError("published declarations changed or missing")
    additions = upgraded.keys() - published.keys()
    expected = ADDITIONS_2_2 if candidate_version == "2.2.0" else frozenset()
    if additions != expected:
        raise ValueError("unreviewed public tool additions")
    return sorted(additions)


def verify(args: argparse.Namespace) -> None:
    published = args.published_wheel.resolve(strict=True)
    candidate = args.candidate_wheel.resolve(strict=True)
    old_lock = args.published_lock.resolve(strict=True)
    new_lock = args.candidate_lock.resolve(strict=True)
    pair = (wheel_version(published), wheel_version(candidate))
    if pair not in PUBLISHED_PINS:
        raise ValueError("unsupported published/candidate version pair")
    if (sha(published), sha(old_lock)) != PUBLISHED_PINS[pair]:
        raise ValueError("published wheel/lock identity differs")
    inputs = {path: sha(path) for path in (published, candidate, old_lock, new_lock)}
    workspace = args.workspace.absolute()
    workspace.mkdir(mode=0o700, parents=False, exist_ok=False)
    (workspace / "no-external-programs").mkdir(mode=0o700)
    interpreter = workspace / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    run([sys.executable, "-I", "-m", "venv", "--copies", str(workspace / "venv")],
        workspace, "create-venv")
    transitions = (
        ("published-before", published, old_lock), ("candidate-upgrade", candidate, new_lock),
        ("published-rollback", published, old_lock), ("candidate-restored", candidate, new_lock),
    )
    # An exact dependency sync removes the bridge itself. With the same hash-locked
    # runtime, sync once and replace each installed wheel directly in the same venv.
    in_place = pair[1] in CHECK_SURFACES and sha(old_lock) == sha(new_lock)
    for label, wheel, lock in transitions:
        if any(sha(path) != digest for path, digest in inputs.items()):
            raise ValueError("a frozen transition input changed")
        if not in_place or label == "published-before":
            run([args.uv, "pip", "sync", "--python", str(interpreter), "--require-hashes",
                 "--link-mode", "copy", str(lock)], workspace, label + "-dependencies")
        run([args.uv, "pip", "install", "--python", str(interpreter), "--no-deps",
             "--link-mode", "copy", str(wheel)], workspace, label + "-wheel")
        if in_place:
            run([args.uv, "pip", "check", "--python", str(interpreter)],
                workspace, label + "-dependency-check")
        run([str(interpreter), "-I", "-X", "utf8", str(Path(__file__).resolve()),
             "--probe", "--workspace", str(workspace), "--candidate-wheel", str(wheel),
             "--label", label, *(["--compatibility"] if pair[1] in CHECK_SURFACES else [])],
            workspace, label + "-probe", environment=clean_environment(workspace))
        if any(sha(path) != digest for path, digest in inputs.items()):
            raise ValueError("a frozen transition input changed")
    catalogs = [json.loads((workspace / (label + "-tools.json")).read_bytes())
                for label, _, _ in transitions]
    additions = compare_catalogs(catalogs, pair[1])
    compatibility = {}
    if pair[1] in CHECK_SURFACES:
        compatibility = compare_surfaces([
            json.loads((workspace / (label + "-compat.json")).read_bytes())
            for label, _, _ in transitions
        ], pair[1])
    write_json(workspace / "transition-receipt.json", {
        **compatibility,
        **({"legacy_operator_defaults_replayed": pair[1] == REPAIR_CANDIDATE}
           if compatibility else {}),
        "status": "PASS", "versions": list(pair) * 2,
        "published_wheel_sha256": sha(published), "candidate_wheel_sha256": sha(candidate),
        "published_lock_sha256": sha(old_lock), "candidate_lock_sha256": sha(new_lock),
        "full_public_declarations_equal": sum(v == catalogs[1][k] for k, v in catalogs[0].items()),
        "reviewed_public_description_changes": sorted(
            k for k, v in catalogs[0].items() if v != catalogs[1][k]
        ),
        "new_public_tools": additions,
        "protocol_mode": "UNCONFIGURED_OPERATOR_EMPTY_CATALOG_SETUP_REQUIRED",
        "populated_sweep_replay": "LEGACY_FAILED_NOT_RUN_NATIVE_SUCCEEDED_UNKNOWN_SAME_IDS",
        "retained_state_files": len(snapshot(workspace / "state")),
        "dependencies": (
            "IDENTICAL_HASH_LOCK_IN_PLACE_WHEEL_REPLACEMENT"
            if in_place else "EACH_VERSION_HASH_LOCKED_SYNC_NOT_LATEST_RESOLUTION"
        ),
        "remote_contact": False, "new_simulations": 0, "new_reservations": 0,
        "native_activation": "NOT_PERFORMED_HOST_PACKAGE_TRANSITION_ONLY",
        "scope": "SYNTHETIC_HOST_INSTALL_NOT_ACTUAL_CLIENT_OR_VM_UPGRADE",
        "account_claim_scope": (
            "INSTALLED_DURABLE_API_SYNTHETIC_HOME_DOWNGRADE_UPGRADE_DUPLICATE_DENIED"
        ),
    })
    print(json.dumps({"status": "PASS", "receipt": str(workspace / "transition-receipt.json")}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published-wheel", type=Path)
    parser.add_argument("--candidate-wheel", type=Path, required=True)
    parser.add_argument("--published-lock", type=Path)
    parser.add_argument("--candidate-lock", type=Path)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--compatibility", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--label", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.probe:
        probe(args.workspace, args.candidate_wheel, args.label, args.compatibility)
    else:
        if not all((args.published_wheel, args.published_lock, args.candidate_lock)):
            parser.error("published wheel and both hash-locked runtime files are required")
        verify(args)


if __name__ == "__main__":
    main()
