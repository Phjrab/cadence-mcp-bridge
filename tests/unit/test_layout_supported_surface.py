"""Synthetic discovery, denial, and caller-directed layout revision checks."""

import json
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from mcp import Client
from test_personal_campaign import Site
from test_personal_draw_campaign import (
    _call,
    _Driver,
    _fixture,
    _open,
    _plan,
    _reject,
    _request,
    _run,
)
from test_personal_multilayer import toy

from cadence_mcp_bridge import personal_planes, personal_repair, personal_reports
from cadence_mcp_bridge.personal_campaign import Campaign
from cadence_mcp_bridge.personal_registration import Data, Refused, sha
from cadence_mcp_bridge.personal_server import create_server
from cadence_mcp_bridge.runtime_context import OperatorService
from cadence_mcp_bridge.server import create_default_server
from cadence_mcp_bridge.server import create_server as operator_server
from cadence_mcp_bridge.service import CadenceService

_PREFIX = "cadence_personal_"
_COMMON = {"inspect", "status", "result", "verify", "stop"}
_DRAW = {"drawing_inputs", "preview", "draw"}


async def test_no_automatic_entry_in_operator_profiles() -> None:
    for server in (
        operator_server(cast(CadenceService, OperatorService(None))),
        create_default_server(operator_mode=True, layout_v2=True),
    ):
        async with Client(server) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert not any(name.startswith(_PREFIX) for name in names)
            for name in ("cadence_personal_apply", "cadence_layout_repair"):
                assert name not in names
                assert (await client.call_tool(name, _request(sha("unused")))).is_error


@pytest.mark.parametrize(
    "mode", ["none", "blind_and_limit", *sorted(personal_planes.SINGLE_CONTROLS)]
)
async def test_no_grant_enables_an_implicit_edit(tmp_path: Path, mode: str) -> None:
    grant, site = toy(mode)
    driver = Site(site)
    session = Campaign(tmp_path, grant, site, driver)
    try:
        async with Client(create_server(session)) as client:
            assert {t.name for t in (await client.list_tools()).tools} == {
                _PREFIX + name for name in _COMMON
            }
            # Include the old journal state, even if a new run cannot enter it.
            for phase in ("place", "blind", "limit", "repair"):
                session.state["phase"] = phase
                before = await _call(client, "inspect")
                args = _request(before["target"])
                for name in ("apply", "repair", "verify", "draw"):
                    await _reject(client, name, args)
                assert await _call(client, "inspect") == before
            with pytest.raises(Refused, match="unexpected_phase"):
                session.submit(str(uuid4()), session.token, "apply")
            with pytest.raises(Refused, match="unexpected_phase"):
                session._prepare(session.state)
            assert not driver.calls and not list(session.folder.glob("*.intent"))
    finally:
        session.close()


def _report(site: Data, guest: Data, raw: Data, kind: str, rev: int, *, drawing: bool) -> Data:
    """A synthetic external check on the reopened geometry, independent of the plan."""
    assert drawing and raw["readback_layout_sha256"] == sha(rev)
    shapes = raw["reopened"]["inventory"]["rectangles"]
    (wire,) = [shape for shape in shapes if shape["id"] == "W0_0"]
    markers = []
    if kind == "drc" and wire["box"] == [5, 5, 21, 7]:
        markers.append(dict(rule="Fictional.Breadth", layer="Metal1", box=[10, 5, 12, 7]))
    return dict(
        complete=True,
        verdict="VIOLATIONS" if markers else ("CLEAN" if kind == "drc" else "MATCH"),
        total=len(markers),
        markers=markers,
        unbound_pins=[],
        report_sha256=sha([rev, guest["stage"], markers]),
    )


async def test_report_one_location_then_require_explicit_redraw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _report)
    monkeypatch.setattr(personal_repair, "proposal", lambda *_: pytest.fail("implicit edit"))
    grant, site = _fixture()
    driver = _Driver(site)
    async with _open(tmp_path, grant, site, driver) as client:
        assert {t.name for t in (await client.list_tools()).tools} == {
            _PREFIX + name for name in _COMMON | _DRAW
        }
        first = await _call(client, "inspect")
        await _run(client, "draw", _request(first["target"], _plan(1)))
        prior = await _call(client, "inspect")
        finding = await _run(client, "verify")
        assert finding["report"]["total"] == 1 and "proposal" not in finding
        assert finding["report"]["markers"] == [
            dict(
                rule="Fictional.Breadth",
                layer="Metal1",
                box=[10, 5, 12, 7],
                object_ids=["route.W0_0"],
            )
        ]
        before = await _call(client, "inspect")
        receipt = json.loads((tmp_path / grant.campaign / "0002.receipt").read_bytes())
        assert receipt["result"] == finding and before["target"] == sha(receipt)
        assert before["pending"] is None and before["phase"] == "repair"
        args = _request(before["target"])
        for name in ("apply", "repair", "verify", "draw"):
            await _reject(client, name, args)
        for name in ("draw", "preview", "verify"):
            request = {"target": before["target"]} if name == "preview" else args
            await _reject(client, name, dict(request, plan=_plan(2), repair=True))
        await _reject(client, "draw", dict(args, plan=dict(_plan(2), repair=True)))
        await _reject(client, "draw", _request(prior["target"], _plan(2)))
        await _reject(client, "draw", dict(args, plan=_plan(1)))
        assert await _call(client, "inspect") == before
        assert len(driver.calls) == 2 and not list(tmp_path.rglob("*.proposal"))
        revised = _plan(2)
        preview = await _call(client, "preview", dict(target=before["target"], plan=revised))
        assert preview["plan_sha256"] == sha(revised) and len(driver.calls) == 2
        drawn = await _run(client, "draw", dict(args, plan=revised))
        assert drawn["parent"] == 1 and drawn["plan_sha256"] == sha(revised)
        assert driver.calls[2]["plan"]["drawing"] == revised
        for verdict in ("CLEAN", "MATCH", "CLEAN", "MATCH"):
            report = (await _run(client, "verify"))["report"]
            assert report["verdict"] == verdict and report["total"] == 0
        final = await _call(client, "inspect")
        assert final["phase"] == "complete" and final["accepted_revision"] == 2
        assert [q["kind"] for q in driver.calls] == [
            "oa",
            "drc",
            "oa",
            "drc",
            "lvs",
            "repeat-drc",
            "repeat-lvs",
        ]
