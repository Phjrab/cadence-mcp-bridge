"""No native endpoint. Check the public schema, Python SDK and CLI on the same fixtures."""

import hashlib
import json
from pathlib import Path

import pytest
from layout_v2_fixtures import approved
from mcp import Client
from test_layout_mcp_cli import route_data
from test_layout_mcp_cli import server as v1_server
from test_layout_v2_worker import Synthetic
from test_shared_reservations import root as root_fixture

from cadence_mcp_bridge import __main__ as cli
from cadence_mcp_bridge.config import BridgeConfig
from cadence_mcp_bridge.errors import ConfigurationError
from cadence_mcp_bridge.layout_cli import V2_MODELS, dispatch_v2
from cadence_mcp_bridge.layout_models import (
    LayoutDiffRequest,
    LayoutInspectRequest,
    LayoutSelectRequest,
)
from cadence_mcp_bridge.layout_server import ALL_LAYOUT_TOOLS, LAYOUT_TOOLS, LAYOUT_V2_TOOLS
from cadence_mcp_bridge.layout_v2_server import LazyLayoutV2, create_layout_v2_server
from cadence_mcp_bridge.layout_v2_service import LayoutServiceV2
from cadence_mcp_bridge.server import create_default_server

root = root_fixture
CONTRACTS = Path(__file__).resolve().parents[2] / "docs" / "contracts"


def offline_server():
    return create_layout_v2_server(
        BridgeConfig(
            runtime_mode="operator",
            runtime_settings_path=None,
            runtime_context_id=None,
        )
    )


async def test_v2_snapshot_is_strictly_additive_and_default_stays_v1():
    original = (CONTRACTS / "MCP_LAYOUT_EDIT_V1_SNAPSHOT.json").read_text(encoding="utf-8")
    new = json.loads((CONTRACTS / "MCP_LAYOUT_EDIT_V2_SNAPSHOT.json").read_text(encoding="utf-8"))
    assert new["schema_version"] == 2
    assert hashlib.sha256(original.encode()).hexdigest() == new["v1_snapshot_sha256"]
    assert set(json.loads(original)["tools"]) == LAYOUT_TOOLS
    assert set(new["tools"]) == LAYOUT_V2_TOOLS
    current = create_default_server(operator_mode=True, layout_v2=True)
    actual = {t.name: t.model_dump(mode="json", by_alias=True) for t in await current.list_tools()}
    assert actual == {**json.loads(original)["tools"], **new["tools"]}
    # Inject the ordinary synthetic service. Schema checks need no platform transport.
    default = v1_server()
    names = {t.name for t in await default.list_tools()}
    assert names >= LAYOUT_TOOLS and names.isdisjoint(LAYOUT_V2_TOOLS)
    for item in new["tools"].values():
        assert item["inputSchema"]["required"] == ["request"]
        assert item["inputSchema"]["additionalProperties"] is False
        assert item["outputSchema"]["additionalProperties"] is False


async def test_missing_context_and_rejected_extra_arguments(tmp_path):
    fixture = Synthetic(tmp_path)
    request = fixture.plan.model_dump(mode="json")
    async with Client(offline_server()) as client:
        assert {t.name for t in (await client.list_tools()).tools} == ALL_LAYOUT_TOOLS
        result = await client.call_tool("cadence_layout_plan_v2", {"request": request})
        assert result.is_error
        assert result.structured_content["error"]["details"]["reason"] == (
            "layout_development_context_required"
        )
        for bad in (
            {"request": request, "script": "not-an-option"},
            {"request": dict(request, rule_pack="/not-an-option")},
            {"request": dict(request, edits=[{"kind": "unreviewed"}])},
        ):
            assert (await client.call_tool("cadence_layout_plan_v2", bad)).is_error


def test_operator_profile_requires_exclusive_launch(monkeypatch):
    with pytest.raises(ConfigurationError):
        create_default_server(layout_v2=True)
    with pytest.raises(ConfigurationError):
        create_default_server(operator_mode=True, layout_v2=True, registered_mos_edit=True)
    captured = {}
    monkeypatch.setattr(cli, "run_stdio_server", lambda **kwargs: captured.update(kwargs))
    assert cli.main(["serve-operator", "--layout-v2"]) == 0
    assert captured["operator_mode"] and captured["layout_v2"]


def test_layout_requires_the_full_profile_option(monkeypatch, capsys):
    launches = []
    monkeypatch.setattr(cli, "run_stdio_server", lambda **kw: launches.append(kw))
    for flag in ("--l", "--layout", "--layout-v", "--layout-v2=false"):
        with pytest.raises(SystemExit) as error:
            cli.main(["serve-operator", flag])
        assert error.value.code == 2
    assert not launches
    for args in ([], ["serve-operator"], ["serve"]):
        assert cli.main(args) == 0
    assert launches == [
        {"operator_mode": True}, {"operator_mode": True}, {"operator_mode": False},
    ]
    for args in ([], ["serve-operator"], ["layout"]):
        with pytest.raises(SystemExit) as help_exit:
            cli.main([*args, "--help"])
        assert help_exit.value.code == 0
        assert "experimental" in capsys.readouterr().out.lower()
    assert len(launches) == 3


async def test_ordinary_operator_discovery_does_not_enable_layout(monkeypatch):
    for key in ("RUNTIME_SETTINGS_PATH", "RUNTIME_CONTEXT_ID"):
        monkeypatch.delenv("CADENCE_MCP_" + key, raising=False)
    # A profile is chosen at launch. Unrecognized environment flags grant nothing.
    monkeypatch.setenv("CADENCE_MCP_LAYOUT_V2", "true")
    monkeypatch.setenv("CADENCE_MCP_EXPERIMENTAL_PERSONAL_VM", "true")
    ordinary = create_default_server(operator_mode=True)
    assert "experimental" in ordinary.instructions.lower()
    async with Client(ordinary) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert names & ALL_LAYOUT_TOOLS == LAYOUT_TOOLS
        assert not any(n.startswith("cadence_personal_") for n in names)
        assert "cadence_cmos_delay_result" in names
        for name, args in (
            ("cadence_layout_inspect_v2", {"request": {}}),
            ("cadence_personal_inspect", {}),
        ):
            rejected = await client.call_tool(name, args)
            assert rejected.is_error
            assert rejected.content[0].text == f"Unknown tool: {name}"
        for action, (request, _) in route_data().items():
            response = await client.call_tool(
                "cadence_layout_" + action, {"request": request.model_dump(mode="json")},
            )
            assert response.is_error
            assert response.structured_content["error"]["details"]["reason"] == (
                "layout_development_context_required"
            )
    explicit = create_default_server(operator_mode=True, layout_v2=True)
    assert "experimental" in explicit.instructions.lower()
    assert {t.name for t in await explicit.list_tools()} == ALL_LAYOUT_TOOLS


def test_cli_schemas_local_only(capsys):
    assert cli.main(["layout", "schema", "--action", "geometry-catalog"]) == 0
    assert "schematic_tree_sha256" in json.loads(capsys.readouterr().out)["required"]
    for name, model in V2_MODELS.items():
        assert cli.main(["layout", "schema", "--action", name]) == 0
        assert json.loads(capsys.readouterr().out) == model.model_json_schema()
    assert cli.main(["layout", "schema"]) == 0
    assert set(json.loads(capsys.readouterr().out)).isdisjoint(V2_MODELS)


async def test_sdk_cli_and_durable_replay(root, monkeypatch):
    fixture = Synthetic(root)
    service = LayoutServiceV2(fixture)
    monkeypatch.setattr(LazyLayoutV2, "get", lambda self: service)
    lazy = LazyLayoutV2(BridgeConfig(runtime_mode="operator"))
    async with Client(offline_server()) as client:

        async def check(name, request):
            result = await client.call_tool(
                "cadence_layout_" + name + "_v2", {"request": request.model_dump(mode="json")}
            )
            assert not result.is_error, result.content
            typed = await dispatch_v2(lazy, name + "-v2", request.model_dump_json().encode())
            fields = typed.model_dump(mode="json", by_alias=True)
            if name in {"apply", "fork"}:
                assert typed.replayed and not typed.executed
                fields.update(executed=True, replayed=False)
            assert result.structured_content == fields
            return typed

        await check("fork", fixture.fork)
        await check("inspect", LayoutInspectRequest(binding=fixture.binding))
        plan = await check("plan", fixture.plan)
        receipt = await check("apply", approved(plan))
        await check(
            "diff",
            LayoutDiffRequest(
                binding=fixture.binding,
                before_revision_id=fixture.binding.parent_revision_id,
                expected_before_sha256=fixture.fork.expected_baseline_sha256,
            ),
        )
        await check(
            "select",
            LayoutSelectRequest(
                binding=fixture.binding,
                expected_baseline_sha256=receipt.snapshot.semantic_sha256,
            ),
        )
    assert fixture.writes == 2
