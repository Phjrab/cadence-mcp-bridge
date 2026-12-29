"""The offline example exercises real routing, OA inventory checks and paired readers."""

from __future__ import annotations

import asyncio
import importlib
import json
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
from mcp import Client

from cadence_mcp_bridge.personal_bindings import KINDS, bindings
from cadence_mcp_bridge.personal_campaign import Campaign
from cadence_mcp_bridge.personal_registration import Data, Grant, Refused, digest, enable, sha
from cadence_mcp_bridge.personal_server import create_server


@pytest.fixture
def example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # Import the checked-in fixture under a distinct name, never an operator's installed site.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    demo = importlib.import_module("examples.personal_vm.cadence_personal_site")
    monkeypatch.chdir(tmp_path)
    demo.prepare()
    return demo


def test_fresh_disabled_registration_and_local_binding(example: ModuleType) -> None:
    folder = Path.cwd() / "toy-personal-vm"
    grant = Grant.model_validate_json((folder / "registration.json").read_bytes())
    assert grant.controls == "none" and grant.current_capacity == "UNVERIFIED"
    assert grant.adapter_sha256 == digest(Path(str(example.__file__)).read_bytes())
    with pytest.raises(Refused, match="experimental_mode_disabled"):
        enable(folder / "personal.toml")
    with pytest.raises(FileExistsError):
        example.prepare()
    site = example.site()
    assert grant.site_sha256 == sha(site)
    assert set(bindings(site).values()) == KINDS
    assert {key[1] for key in bindings(site)} == {"Metal1", "Metal2", "Via"}
    site["rule_bindings"][0]["kind"] = "short"
    (folder / "site.json").write_text(json.dumps(site), encoding="ascii")
    with pytest.raises(Refused, match="toy_site_only"):
        example.site()


async def test_toy_mcp_verifies_a_fixed_internal_placement(example: ModuleType) -> None:
    folder = Path.cwd() / "toy-personal-vm"
    settings = folder / "personal.toml"
    settings.write_text("experimental_personal_vm = true\n", encoding="ascii")
    enable(settings)
    grant = Grant.model_validate_json((folder / "registration.json").read_bytes())
    site = example.site()
    campaign = Campaign(folder, grant, site, example.execute)
    try:
        async with Client(create_server(campaign)) as client:

            async def call(tool: str, **kw: str) -> Data:
                result = await client.call_tool("cadence_personal_" + tool, kw)
                assert not result.is_error and isinstance(result.structured_content, dict)
                return result.structured_content

            current = await call("inspect")
            assert {t.name for t in (await client.list_tools()).tools} == {
                "cadence_personal_" + name
                for name in ("inspect", "status", "result", "verify", "stop")
            }
            verdicts = []
            layout = None
            for phase in ("place", "drc", "lvs", "repeat-drc", "repeat-lvs"):
                assert current["phase"] == phase, current
                op = str(uuid4())
                args = {"operation": op, "target": current["target"]}
                if phase in ("place", "drc"):
                    tool = (
                        "cadence_personal_apply" if phase == "place" else "cadence_personal_verify"
                    )
                    for key in ("command", "site", "path", "deck", "options"):
                        rejected = await client.call_tool(tool, args | {key: "x"})
                        assert rejected.is_error
                    assert await call("inspect") == current
                if phase == "place":
                    assert (await client.call_tool("cadence_personal_apply", args)).is_error
                    assert await call("inspect") == current and current["operations"] == []
                    campaign.submit(op, current["target"], "apply")
                else:
                    await call("verify", **args)
                async with asyncio.timeout(15):
                    while (await call("status", operation=op))["status"] == "pending":
                        await asyncio.sleep(0.005)
                reply = await call("result", operation=op)
                assert reply["status"] == "complete", reply
                if phase == "place":
                    assert (await client.call_tool("cadence_personal_apply", args)).is_error
                    assert campaign.submit(op, current["target"], "apply")["status"] == "complete"
                else:
                    assert (await call("verify", **args))["status"] == "complete"
                answer = reply["result"]
                assert "proposal" not in answer
                if phase == "place":
                    assert answer["observed"]["vias"]
                    layout = answer["layout_sha256"]
                else:
                    report = answer["report"]
                    assert report["complete"] and report["total"] == 0
                    assert not report["markers"] and not report["unbound_pins"]
                    verdicts.append(report["verdict"])
                assert not answer["mandatory_failures"] and answer["layout_sha256"] == layout
                current = await call("inspect")
            assert verdicts == ["CLEAN", "MATCH", "CLEAN", "MATCH"]
            assert current["phase"] == "complete" and current["accepted_revision"] == 1
            assert current["revisions"] == 1 and current["checks"] == 4
            assert current["current_capacity"] == "UNVERIFIED"
    finally:
        campaign.close()


def test_corrupt_projection_stops_the_example(example: ModuleType) -> None:
    folder = Path.cwd() / "toy-personal-vm"
    grant = Grant.model_validate_json((folder / "registration.json").read_bytes())

    def damaged(q: Data) -> Data:
        with pytest.raises(Refused, match="toy_request"):
            example.execute(q | {"command": "invalid"})
        with pytest.raises(Refused, match="toy_plan"):
            example.execute(q | {"create": b"invalid"})
        result: Data = example.execute(q)
        if q["kind"] == "drc":
            result["guest"]["capture"]["native_files"].pop()
        return result

    for action in ("apply", "verify"):
        session = Campaign(folder, grant, example.site(), damaged)
        op = str(uuid4())
        try:
            session.submit(op, session.inspect()["target"], action)
        finally:
            session.close()
        assert session.lookup(op, False)["status"] == (
            "complete" if action == "apply" else "failed"
        )
    assert session.inspect()["phase"] == "stopped"
    assert session.inspect()["accepted_revision"] is None
