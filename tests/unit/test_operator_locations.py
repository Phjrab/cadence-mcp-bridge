"""Synthetic location binding for local exports, schematic receivers and runtime assets."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_generic_schematic_display import cells
from test_operator_setup import invoke, runtime_args, snapshot
from test_runtime_context import make_settings

from cadence_mcp_bridge.config import BridgeConfig
from cadence_mcp_bridge.errors import ConfigurationError
from cadence_mcp_bridge.generic_schematic_native import compile_native_cells
from cadence_mcp_bridge.native_runtime import source_assets
from cadence_mcp_bridge.onboarding import export_starter
from cadence_mcp_bridge.operator_locations import DesignLocation, vm_directory
from cadence_mcp_bridge.runtime_context import load_runtime
from cadence_mcp_bridge.ssh_backend import OpenSshBackend
from cadence_mcp_bridge.storage_runtime import reference_storage_bundle


@pytest.mark.parametrize(
    "root",
    [
        "",
        "/",
        "../tmp",
        "/a/../b",
        "/vm//work",
        "/vm/.",
        "/vm/work/",
        "/vm/a\n",
        "/vm/a;test",
        "/vm/$USER",
    ],
)
def test_canonical_workspace_required(root):
    with pytest.raises(ValueError):
        vm_directory(root)


@pytest.mark.parametrize(
    "name",
    [
        "",
        "0x",
        "a/b",
        "a..",
        'a"b',
        "a b",
        "a\n",
        "@LIB@",
        "a" * 65,
        "AnalogLIB",
        "basic",
        "MCP_GREL_Work",
        "cdsDefTechLib",
    ],
)
def test_invalid_and_reserved_libraries_are_rejected(name):
    with pytest.raises(ValueError, match="design_library"):
        DesignLocation("/vm/work", name)


def test_original_context_resolves_only_the_unambiguous_registered_seed(tmp_path):
    one, two = load_runtime(make_settings(tmp_path))
    assert DesignLocation.from_context(one, "TestCell1").library_path == "/srv/project/ExampleLib"
    with pytest.raises(ValueError, match="design_library"):
        DesignLocation.from_context(two, "TestCell1")
    with pytest.raises(ValueError, match="workspace"):
        DesignLocation.from_context(
            replace(one, transport=replace(one.transport, remote_root="/other/.cadence_mcp")),
            "TestCell1",
        )
    conflicting = SimpleNamespace(
        binding=SimpleNamespace(cell="TestCell1", view="schematic", library="Other")
    )
    ambiguity = SimpleNamespace(
        binding=one.binding,
        transport=one.transport,
        contracts=SimpleNamespace(
            environment=one.contracts.environment,
            designs=SimpleNamespace(designs=(*one.contracts.designs.designs, conflicting)),
        ),
    )
    with pytest.raises(ValueError, match="design_library"):
        DesignLocation.from_context(ambiguity, "TestCell1")


def test_bind_one_preserves_original_domains_other_identities_and_journals(tmp_path, capsys):
    runtime = make_settings(tmp_path)
    previous = load_runtime(runtime)
    before = snapshot(tmp_path)
    output = tmp_path / "bound.json"
    args = [
        "operator-setup",
        "bind-design-library",
        "--settings",
        str(runtime),
        "--context",
        "context-1",
        "--design-library",
        "LIB",
        "--output",
        str(output),
    ]
    result = invoke(args, capsys)
    assert snapshot(tmp_path) == {**before, output.name: output.read_bytes()}
    new = load_runtime(output)
    assert new[0].context_sha256 != previous[0].context_sha256
    assert new[0].context_sha256 == result["context_sha256"]
    assert new[1].context_sha256 == previous[1].context_sha256
    assert DesignLocation.from_context(new[0], "OtherCell").design_library == "LIB"
    for old, updated in zip(previous, new, strict=True):
        assert old.resource_domain_sha256 == updated.resource_domain_sha256
        assert old.binding.analysis_journal == updated.binding.analysis_journal
        assert old.binding.sweep_journal == updated.binding.sweep_journal
    expected = json.loads(runtime.read_bytes())
    expected["contexts"][0]["design_library"] = "LIB"
    assert json.loads(output.read_bytes()) == expected
    saved = snapshot(tmp_path)
    for path in [output, runtime, previous[0].binding.analysis_journal]:
        invoke([*args[:-1], str(path)], capsys, expected=1)
    assert snapshot(tmp_path) == saved


def test_export_option_is_additive_and_does_not_inherit_terminal_environment(
    tmp_path, monkeypatch, capsys
):
    starter = tmp_path / "starter"
    export_starter(starter)
    monkeypatch.setenv("CADENCE_MCP_DESIGN_LIBRARY", "Ignored")
    args = runtime_args(starter)
    invoke(args, capsys)
    assert (
        "design_library" not in json.loads((starter / "runtime.json").read_bytes())["contexts"][0]
    )
    output = starter / "with-library.json"
    invoke([*args[:-1], str(output), "--design-library", "LIB"], capsys)
    assert load_runtime(output)[0].binding.design_library == "LIB"
    bad = starter / "bad.json"
    invoke([*args[:-1], str(bad), "--design-library", "../other"], capsys, expected=1)
    assert not bad.exists()


@pytest.mark.parametrize("stage", ["save", "reopen"])
def test_receiver_isolates_two_operator_locations(stage):
    design = cells("common-source-r2")
    op = "00000000-0000-4000-8000-000000000012"
    for site, other in [("First", "Second"), ("Second", "First")]:
        location = DesignLocation(f"/vm/work/{site}", site + "Lib")
        program, _ = compile_native_cells(design, stage, op, location=location)
        assert location.library_path.encode() in program
        assert f'"{site}Lib"'.encode() in program
        assert other.encode() + b"Lib" not in program
        assert b"@DESIGN_" not in program


def test_storage_pin_includes_registered_locations():
    pins = []
    for workspace in ("/vm/work", "/vm/other"):
        managed = workspace + "/.cadence_mcp"
        pin, bundle = reference_storage_bundle(managed)
        pins.append(pin)
        assert managed.encode() in bundle["run.sh"]
        worker = bundle[f"runtime/{pin}/storage.py"]
        assert managed.encode() in worker and b"@VM_WORK_ROOT@" not in worker
        assert worker == source_assets(workspace_root=workspace)["storage.py"]
    assert len(set(pins)) == 2


async def test_unset_legacy_transport_is_blocked_before_launch(monkeypatch):
    monkeypatch.setattr("cadence_mcp_bridge.ssh_backend.shutil.which", lambda _: "ssh.exe")
    denied = Mock(side_effect=AssertionError("no launch"))
    monkeypatch.setattr("cadence_mcp_bridge.ssh_backend.subprocess.run", denied)
    legacy = OpenSshBackend(BridgeConfig(remote_root="", runner_path=""))
    for action in (legacy.health, legacy.storage_snapshot):
        with pytest.raises(ConfigurationError, match="CADENCE_MCP_REMOTE_ROOT"):
            await action()
    denied.assert_not_called()


def test_retired_generated_operator_pair_is_discarded_never_used(tmp_path, monkeypatch):
    from cadence_mcp_bridge import config
    from cadence_mcp_bridge.runtime_context import select_context

    settings = make_settings(tmp_path)
    root = "/vm/unused/.cadence_mcp"
    runner = root + "/bin/cadence-runner"
    prior = hashlib.sha256((root + "\0" + runner).encode("ascii")).hexdigest()
    monkeypatch.setattr(config, "_RETIRED_CLIENT_PAIR", prior)
    monkeypatch.setenv("CADENCE_MCP_REMOTE_ROOT", root)
    monkeypatch.setenv("CADENCE_MCP_RUNNER_PATH", runner)
    monkeypatch.setenv("CADENCE_MCP_RUNTIME_SETTINGS_PATH", str(settings))
    monkeypatch.setenv("CADENCE_MCP_RUNTIME_CONTEXT_ID", "context-1")
    cfg = BridgeConfig(runtime_mode="operator")
    assert cfg.remote_root == cfg.runner_path == ""
    loaded = select_context(cfg)
    assert loaded.transport.remote_root == "/srv/project/.cadence_mcp"
    assert loaded.transport.runner_path == "/srv/project/.cadence_mcp/bin/cadence-operator-runner"
    alternate = root + "-other"
    for r, path in [
        (root, runner + "2"), ("/other", runner), (root, ""), ("", runner),
        (alternate, alternate + "/bin/cadence-runner"),
    ]:
        with pytest.raises(ValueError, match="must resolve"):
            BridgeConfig(runtime_mode="operator", remote_root=r, runner_path=path)
    monkeypatch.delenv("CADENCE_MCP_RUNTIME_SETTINGS_PATH")
    monkeypatch.delenv("CADENCE_MCP_RUNTIME_CONTEXT_ID")
    legacy = BridgeConfig(runtime_mode="legacy_reference")
    assert (legacy.remote_root, legacy.runner_path) == (root, runner)


def test_hierarchical_readback_rejects_different_library():
    from reference_fixture import ROOT

    from cadence_mcp_bridge.generic_schematic_readback import expected_rows, verify_readback
    from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase

    definition = GenericSchematicCase.model_validate_json(
        (ROOT / "docs/examples/generic-schematic/common-source-r2.json").read_bytes()
    ).definition
    op = "00000000-0000-4000-8000-000000000012"
    rows = expected_rows(definition, design_library="LIB")
    frame = [f"GENERIC_READBACK|{op}", *("|".join(k + v) for k, v in rows.items()), "COMPLETE"]
    raw = ("\n".join(frame) + "\n").encode()
    verify_readback(definition, op, raw, design_library="LIB")
    with pytest.raises(ValueError, match="native OA or effective CDF"):
        verify_readback(definition, op, raw, design_library="Other")
    with pytest.raises(ValueError, match="design_library"):
        verify_readback(definition, op, raw, design_library=None)


def test_stock_site_uses_the_pinned_release_and_blocks_envelope_drift(tmp_path, monkeypatch):
    from reference_fixture import ROOT

    from cadence_mcp_bridge import generic_schematic_operator as operator
    from cadence_mcp_bridge.generic_schematic_site import SchematicSite
    from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase, stage_request

    def leaf(path):
        return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    forbidden = Mock(side_effect=AssertionError("refuse before submitting"))
    monkeypatch.setattr(operator, "run_fixed", forbidden)
    runtime = make_settings(tmp_path)
    ctx = load_runtime(runtime)[0]
    program = tmp_path / "fixture.py"
    program.write_bytes(b"# synthetic")
    release = tmp_path / "release.json"
    release.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "context": {
                    "settings": str(runtime),
                    "context_id": ctx.binding.context_id,
                    "context_sha256": ctx.context_sha256,
                },
                "runtime_sha256": ctx.binding.runner_sha256,
                "provider_sha256": "a" * 64,
                "native_route_count": 1,
                "witness_route": "example",
                "loader": leaf(program),
                "inventory": leaf(program),
                "state_copy": leaf(program),
                "seed_dir": "/srv/project/state",
                "seed_cell": "TestCell1",
                "seed_sha256": "b" * 64,
                "campaign_id": "example",
                "reservation_count": 0,
                "reserved_bytes": 0,
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "site.json"
    config.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "evidence_root": str(tmp_path),
                "receiver": leaf(program),
                "bindings": [leaf(release)],
                "model_include": "example.scs",
                "runtime_sha256": ctx.binding.runner_sha256,
            }
        ),
        encoding="utf-8",
    )
    old_site = SchematicSite(config)
    assert old_site.design_library == "ExampleLib"
    bindings = operator.OperatorRelease.model_validate_json(release.read_bytes())
    case = GenericSchematicCase.model_validate_json(
        (ROOT / "docs/examples/generic-schematic/common-source-r2.json").read_bytes()
    )
    request = stage_request(case, "save", None, old_site.identity_sha256)
    with pytest.raises(ValueError, match="registered design library disagree"):
        operator.operator_reply(
            {
                "action": "run",
                "evidence_root": str(tmp_path),
                "request": request,
                "design_library": "Other",
            },
            bindings,
        )
    assert not list(tmp_path.rglob("*-claim.json"))
    forbidden.assert_not_called()
    release.write_bytes(release.read_bytes() + b" ")
    with pytest.raises(ValueError, match="design_library or pinned"):
        _ = old_site.design_library
