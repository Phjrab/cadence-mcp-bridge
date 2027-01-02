"""In-process MCP with a synthetic site driver and replacement report parser.

The campaign, journal, drawing checks, inventory comparison, marker-to-object
lookup, revision acceptance and MCP transport are real. No native tool is run.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from mcp import Client
from test_personal_campaign import Site, registration, synthetic_check
from test_personal_draw_connectivity import _pair

from cadence_mcp_bridge import personal_reports
from cadence_mcp_bridge.personal_campaign import Campaign
from cadence_mcp_bridge.personal_draw_data import plan_schema
from cadence_mcp_bridge.personal_registration import Data, Grant, Refused, sha
from cadence_mcp_bridge.personal_server import create_server

_PREFIX = "cadence_personal_"
_COMMON = {"inspect", "status", "result", "verify", "stop"}
_MANUAL = {"drawing_inputs", "preview", "draw"}


def _master(key: str) -> Data:
    return {"geometry_sha256": sha(["tile", key]), "parameters_sha256": sha(["fixed", key])}


def _fixture(**limits: int) -> tuple[Grant, Data]:
    grant, site = registration(controls="none", **limits)
    spec, _ = _pair()
    spec["layers"] = {"Metal1": spec["layers"]["Low"], "Metal2": spec["layers"]["High"]}
    spec["vias"]["Jump"].update(lower="Metal1", upper="Metal2")
    for key, pin, layer in (("A", "Start", "Metal1"), ("B", "Stop", "Metal2")):
        spec["instances"][key]["variant"] = "Tile" + key
        spec["instances"][key]["access"][0]["layer"] = layer
        spec["pins"][pin]["layers"] = [layer]
    site["drawing"] = spec
    site["drawing_bindings"] = dict(
        source_sha256=site["source_sha256"],
        pack_sha256=site["geometry"]["rule_pack"],
        spec_sha256=sha(spec),
        source_library=site["reports"]["schematic_library"],
        cell=site["cell"],
        source_path="/fixtures/source",
        variants={"Tile" + key: dict(_master(key), kind="primitive") for key in ("A", "B")},
    )
    return grant.model_copy(update={"site_sha256": sha(site)}), site


def _plan(rev: int = 1) -> Data:
    _, plan = _pair()
    for i, layer in enumerate(("Metal1", "Metal2")):
        plan["routes"][i].update(layer=layer, width=4 if rev > i + 1 else 2)
        plan["pins"][i]["layer"] = layer
    return plan


def _observed(rev: int) -> Data:
    """Enumerate fictional captures by hand, independently of the expansion."""
    first = [5, 5, 21, 7] if rev == 1 else [4, 4, 22, 8]
    second = [19, 5, 35, 7] if rev < 3 else [18, 4, 36, 8]
    return dict(
        instances=[
            dict(id="B", at=[36, 4], orientation="MY"),
            dict(id="A", at=[4, 4], orientation="R0"),
        ],
        pins=[
            dict(id="Stop", net="N", layer="Metal2", box=[32, 4, 36, 8]),
            dict(id="Start", net="N", layer="Metal1", box=[4, 4, 8, 8]),
        ],
        rectangles=[
            dict(id="V0_cut", kind="cut", net="N", layer="Opening", box=[19, 5, 21, 7]),
            dict(id="V0_top", kind="top", net="N", layer="Metal2", box=[18, 4, 22, 8]),
            dict(id="V0_bottom", kind="bottom", net="N", layer="Metal1", box=[18, 4, 22, 8]),
            dict(id="W1_0", kind="wire", net="N", layer="Metal2", box=second),
            dict(id="W0_0", kind="wire", net="N", layer="Metal1", box=first),
        ],
    )


class _Driver(Site):
    fault: str = ""

    def __call__(self, q: Data) -> Data:
        assert not {"create", "reopen", "expected"}.intersection(q)
        rev = q["revision"]
        target = self.site["targets"][rev - 1]["library"]
        assert q["destination"] == target and q["site_sha256"] == sha(self.site)
        assert q["source_sha256"] == self.site["source_sha256"]
        # Only the legacy fixture needs a placeholder for its text frames.
        response = super().__call__(dict(q, expected=[]))
        guest = response["guest"]
        del guest["create-clean"], guest["reopen-clean"]
        guest["stage"] = q["kind"]
        if q["kind"] != "oa":
            if self.fault == "deck":
                guest["registered_input"]["closure_sha256"] = sha("other")
            return response
        guest.update(
            created_exclusive=True,
            target_absent_before=True,
            copy_revision=rev,
            copy_target=target,
            copy_cell=self.site["cell"],
            plan_sha256=sha(q["plan"]["drawing"]),
            binding_sha256=sha(self.site["drawing_bindings"]),
        )
        for stage in ("saved", "reopened"):
            guest[stage] = dict(
                complete=True,
                errors=[],
                target=target,
                cell=self.site["cell"],
                layout_sha256=sha(rev),
                session_sha256=sha([stage, rev]),
                masters={key: _master(key) for key in ("A", "B")},
                inventory=_observed(rev),
                other_objects=[],
            )
        reopened = guest["reopened"]
        if self.fault in (
            "backup_verified",
            "previous_preserved",
            "source_preserved",
            "target_absent_before",
            "created_exclusive",
            "separate_reopen",
        ):
            guest[self.fault] = False
        elif self.fault == "disk":
            guest["actual_remaining"] = 0
        elif self.fault == "session":
            reopened["session_sha256"] = guest["saved"]["session_sha256"]
        elif self.fault == "reuse":
            guest["saved"]["session_sha256"] = sha(["reopened", rev - 1])
        elif self.fault == "master":
            reopened["masters"]["A"]["parameters_sha256"] = sha("different")
        elif self.fault == "missing":
            guest["saved"]["inventory"]["rectangles"].pop(0)
        elif self.fault == "extra":
            rows = reopened["inventory"]["rectangles"]
            rows.append(dict(rows[-1], id="Extra"))
        elif self.fault == "duplicate":
            rows = reopened["inventory"]["pins"]
            rows.append(deepcopy(rows[-1]))
        elif self.fault == "object":
            reopened["other_objects"] = ["foreign"]
        elif self.fault == "changed":
            reopened["inventory"]["instances"][0]["orientation"] = "R0"
        return response


def _parse(site: Data, guest: Data, raw: Data, kind: str, rev: int, *, drawing: bool) -> Data:
    """Synthetic parser boundary. A measured width fault, then an unbound pin."""
    assert drawing is True
    assert raw["readback_layout_sha256"] == sha(rev)
    assert raw["reopened"]["inventory"] == _observed(rev)
    assert raw["create-clean"]["lines"] == raw["reopen-clean"]["lines"]
    assert raw["reopened"]["cell"] == site["cell"]
    wires = {r["id"]: r["box"] for r in raw["reopened"]["inventory"]["rectangles"]}
    markers: list[Data] = []
    pins: list[Data] = []
    if kind == "drc" and wires["W0_0"] == [5, 5, 21, 7]:
        markers.append(dict(rule="Fictional.Breadth", layer="Metal1", box=[10, 5, 12, 7]))
    if kind == "lvs" and wires["W1_0"] == [19, 5, 35, 7]:
        pins.append(dict(side="layout", pin="Stop"))
    verdict = (
        ("VIOLATIONS" if markers else "CLEAN")
        if kind == "drc"
        else ("MISMATCH" if pins else "MATCH")
    )
    return dict(
        complete=True,
        verdict=verdict,
        total=len(markers) + len(pins),
        markers=markers,
        unbound_pins=pins,
        report_sha256=sha([rev, guest["stage"], markers, pins]),
    )


@asynccontextmanager
async def _open(path: Path, grant: Grant, site: Data, driver: Site) -> AsyncIterator[Client]:
    session = Campaign(path, grant, site, driver)
    try:
        async with Client(create_server(session)) as client:
            yield client
    finally:
        session.close()


async def _call(client: Client, name: str, args: Data | None = None) -> Data:
    result = await client.call_tool(_PREFIX + name, args or {})
    assert not result.is_error, result.content
    assert isinstance(result.structured_content, dict)
    return result.structured_content


async def _reject(client: Client, name: str, args: Data) -> None:
    result = await client.call_tool(_PREFIX + name, args)
    assert result.is_error, result.content


def _request(target: str, plan: Data | None = None) -> Data:
    args: Data = dict(target=target, operation=str(uuid4()))
    if plan is not None:
        args["plan"] = plan
    return args


async def _run(
    client: Client, name: str, args: Data | None = None, *, failed: bool = False
) -> Data:
    if args is None:
        args = _request((await _call(client, "inspect"))["target"])
    key = {"operation": args["operation"]}
    ack = await _call(client, name, args)
    assert ack == dict(key, status="pending")
    for _ in range(500):
        status = await _call(client, "status", key)
        if status["status"] != "pending":
            break
        await asyncio.sleep(0.01)
    assert status == dict(key, status="failed" if failed else "complete")
    response = await _call(client, "result", key)
    assert response["status"] == status["status"] and response["operation"] == key["operation"]
    assert isinstance(response["result"], dict)
    return response["result"]


async def test_manual_cycle_and_restart_keep_history_and_pins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _parse)
    grant, site = _fixture()
    driver = _Driver(site)
    async with _open(tmp_path, grant, site, driver) as client:
        tools = {t.name.removeprefix(_PREFIX): t for t in (await client.list_tools()).tools}
        assert set(tools) == _COMMON | _MANUAL
        for name in _MANUAL:
            tool = tools[name]
            assert tool.annotations is not None
            assert tool.annotations.read_only_hint is (name != "draw")
            assert tool.input_schema["additionalProperties"] is False
            if name != "drawing_inputs":
                fields = (
                    {"plan", "target"} if name == "preview" else {"operation", "target", "plan"}
                )
                assert set(tool.input_schema["required"]) == fields
                assert set(tool.input_schema["properties"]) == fields
                assert tool.input_schema["properties"]["plan"] == plan_schema()
        start = await _call(client, "inspect")
        inputs = await _call(client, "drawing_inputs")
        assert inputs == dict(
            version=1,
            spec=site["drawing"],
            spec_sha256=sha(site["drawing"]),
            source_sha256=site["source_sha256"],
            pack_sha256=site["geometry"]["rule_pack"],
        )
        first = _request(start["target"], _plan())
        preview = await _call(client, "preview", dict(target=start["target"], plan=_plan()))
        assert preview["plan_sha256"] == sha(_plan())
        assert preview["inventory_sha256"] == sha(preview["inventory"])
        assert preview["placement"]["devices"] == 2 and preview["wiring"]["terminals"] == 2
        assert await _call(client, "inspect") == start and not driver.calls
        answer = await _run(client, "draw", first)
        assert answer["observed"] == _observed(1)
        assert answer["design_review"] == preview["design_review"]
        assert "symmetry_unregistered" in answer["design_review"]["warnings"]
        assert answer["library_visibility"]["status"] == "unverified"
        assert answer["plan_sha256"] == preview["plan_sha256"]
        assert answer["next"] == "drc" and answer["parent"] is None
        drc = await _run(client, "verify")
        assert drc["design_review"] == preview["design_review"]
        assert drc["next"] == "repair" and "proposal" not in drc
        assert drc["report"]["markers"] == [
            dict(
                rule="Fictional.Breadth",
                layer="Metal1",
                box=[10, 5, 12, 7],
                object_ids=["route.W0_0"],
            )
        ]
        saved = await _call(client, "inspect")
        assert saved["revisions"] == saved["checks"] == 1 and saved["edits"] == 0

    async with _open(tmp_path, grant, site, driver) as client:
        assert await _call(client, "inspect") == saved
        assert (await _call(client, "draw", first))["status"] == "complete"
        await _reject(client, "draw", dict(first, plan=_plan(2)))
        await _reject(client, "draw", _request(first["target"], _plan(2)))
        await _reject(client, "preview", dict(target=first["target"], plan=_plan(2)))
        await _reject(client, "apply", _request(saved["target"]))
        await _reject(client, "draw", _request(saved["target"], _plan()))
        assert await _call(client, "inspect") == saved and len(driver.calls) == 2
        second = await _run(client, "draw", _request(saved["target"], _plan(2)))
        assert second["parent"] == 1 and second["observed"] == _observed(2)
        assert (await _run(client, "verify"))["next"] == "lvs"
        mismatch = await _run(client, "verify")
        assert mismatch["report"]["unbound_pins"] == [dict(side="layout", pin="Stop")]
        assert mismatch["next"] == "repair" and "proposal" not in mismatch
        token = (await _call(client, "inspect"))["target"]
        await _reject(client, "apply", _request(token))
        await _reject(client, "repair", _request(token))
        await _reject(client, "verify", _request(token))
        assert (await _call(client, "inspect"))["target"] == token and len(driver.calls) == 5
        await _reject(client, "draw", _request(token, _plan(1)))
        third = await _run(client, "draw", _request(token, _plan(3)))
        assert third["parent"] == 2 and third["layout_sha256"] == sha(3)
        for kind in ("drc", "lvs", "repeat-drc", "repeat-lvs"):
            result = await _run(client, "verify")
            check = kind.removeprefix("repeat-")
            assert result["kind"] == kind and result["revision"] == 3
            assert result["report"]["verdict"] == ("CLEAN" if check == "drc" else "MATCH")
            assert result["report"]["total"] == 0
            assert result["layout_sha256"] == third["layout_sha256"]
            assert result["deck_sha256"] == site["deck_sha256"][check]
            assert result["runset_sha256"] == site["runset_sha256"][check]
            assert result["pack_sha256"] == inputs["pack_sha256"]
        final = await _call(client, "inspect")
        assert final["phase"] == "complete" and final["accepted_revision"] == 3
        assert (final["checks"], final["revisions"], final["edits"]) == (7, 3, 2)
        assert final["operations"] == [q["operation"] for q in driver.calls]
        assert len(driver.calls) == 10
        assert final["dedicated_bytes"] == 500 and final["remaining_bytes"] == grant.max_bytes - 700
        for operation, expected in zip(saved["operations"], (answer, drc), strict=True):
            prior = await _call(client, "result", dict(operation=operation))
            assert prior["result"] == expected
        await _reject(client, "verify", _request(final["target"]))
        assert len(driver.calls) == 10


async def test_explicit_revision_after_lvs_cannot_introduce_a_drc_regression(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def regression(
        site: Data, guest: Data, raw: Data, kind: str, rev: int, *, drawing: bool
    ) -> Data:
        report = _parse(site, guest, raw, kind, rev, drawing=drawing)
        if rev == 3 and kind == "drc":
            marker = dict(rule="Fictional.Breadth", layer="Metal1", box=[10, 5, 12, 7])
            report.update(
                markers=[marker], verdict="VIOLATIONS", total=1, report_sha256=sha(marker)
            )
        return report

    monkeypatch.setattr(personal_reports, "parse", regression)
    grant, site = _fixture()
    driver = _Driver(site)
    async with _open(tmp_path, grant, site, driver) as client:
        for rev in (1, 2, 3):
            token = (await _call(client, "inspect"))["target"]
            await _run(client, "draw", _request(token, _plan(rev)))
            drc = await _run(client, "verify")
            if rev == 2:
                assert drc["next"] == "lvs"
                mismatch = await _run(client, "verify")
                assert mismatch["report"]["verdict"] == "MISMATCH"
                assert "proposal" not in mismatch and mismatch["next"] == "repair"
        assert drc["report"]["markers"][0]["object_ids"] == ["route.W0_0"]
        assert drc["next"] == "stopped" and drc["reason"] == "rejected_regression"
        info = await _call(client, "inspect")
        assert info["accepted_revision"] == 2 and info["revisions"] == 3
        await _reject(client, "verify", _request(info["target"]))
        assert len(driver.calls) == 7


async def test_rejections_before_reserving_an_operation(tmp_path: Path) -> None:
    grant, site = _fixture()
    driver = _Driver(site)
    async with _open(tmp_path, grant, site, driver) as client:
        before = await _call(client, "inspect")
        target = before["target"]
        for key in ("command", "path", "source", "options", "deck", "waiver", "output", "cell"):
            await _reject(client, "draw", _request(target, _plan()) | {key: "extra"})
        for field in ("routes", "vias", "pins", "devices"):
            bad = _plan()
            bad[field][0]["expression"] = "foreign()"
            await _reject(client, "preview", dict(target=target, plan=bad))
            await _reject(client, "draw", _request(target, bad))
        for layer in ("Missing", "a/b", "x()"):
            bad = _plan()
            bad["routes"][0]["layer"] = layer
            await _reject(client, "draw", _request(target, bad))
        bad = _plan()
        bad["devices"][0]["at"][0] = True
        await _reject(client, "draw", _request(target, bad))
        await _reject(client, "draw", dict(_request(target, _plan()), operation="not-an-id"))
        await _reject(client, "preview", dict(target=target, plan=dict(_plan(), vias=[])))
        await _reject(client, "verify", _request(target))
        assert await _call(client, "inspect") == before and not driver.calls


def _auto_marker(site: Data, guest: Data, raw: Data, kind: str, rev: int) -> Data:
    report = synthetic_check(site, guest, raw, kind, rev)
    wire = guest["test_plan"]["wires"][0]
    marker = dict(rule="Fictional.Breadth", layer=wire["layer"], box=wire["box"])
    return dict(report, markers=[marker], total=1, verdict="VIOLATIONS", report_sha256=sha(marker))


@pytest.mark.parametrize("mode", ["plain", "control", "opted_in"])
async def test_fixed_revision_cannot_switch_to_a_drawing_after_a_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _auto_marker)
    grant, site = registration(controls="none") if mode == "plain" else _fixture()
    if mode == "control":
        grant = grant.model_copy(update={"controls": "blind_and_limit"})
    driver = Site(site)
    # A retained internal placement can still be inspected and checked over MCP.
    prior = Campaign(tmp_path, grant, site, driver)
    operation = str(uuid4())
    try:
        prior.submit(operation, prior.inspect()["target"], "apply")
    finally:
        prior.close()
    assert prior.lookup(operation, True)["result"]["next"] == "drc"
    async with _open(tmp_path, grant, site, driver) as client:
        expected = _COMMON | _MANUAL if mode == "opted_in" else _COMMON
        assert {t.name for t in (await client.list_tools()).tools} == {
            _PREFIX + t for t in expected
        }
        initial = await _call(client, "inspect")
        await _reject(client, "apply", _request(initial["target"]))
        assert await _call(client, "inspect") == initial
        finding = await _run(client, "verify")
        assert finding["next"] == "stopped" and finding["reason"] == "verification_findings"
        assert finding["report"]["markers"][0]["object_ids"] and "proposal" not in finding
        before = await _call(client, "inspect")
        for action in ("apply", "repair", "verify"):
            await _reject(client, action, _request(before["target"]))
        if mode == "opted_in":
            await _reject(client, "draw", _request(before["target"], _plan(2)))
            await _reject(client, "preview", dict(target=before["target"], plan=_plan(2)))
        assert await _call(client, "inspect") == before and len(driver.calls) == 2
        assert all("drawing" not in q and "create" in q for q in driver.calls)


@pytest.mark.parametrize("fault", ["source", "variant", "geometry", "pack", "spec", "alias"])
def test_mismatched_bindings_prevent_enrollment(tmp_path: Path, fault: str) -> None:
    grant, site = _fixture()
    bindings = site["drawing_bindings"]
    if fault == "variant":
        del bindings["variants"]["TileA"]
    elif fault == "geometry":
        bindings["variants"]["TileA"]["geometry_sha256"] = "0" * 64
    elif fault == "alias":
        bindings["source_path"] = site["targets"][0]["path"]
    else:
        bindings[fault + "_sha256"] = sha("different")
    grant = grant.model_copy(update={"site_sha256": sha(site)})
    driver = _Driver(site)
    with pytest.raises(Refused, match="draw_"):
        Campaign(tmp_path, grant, site, driver).close()
    assert not driver.calls


@pytest.mark.parametrize(
    "fault",
    [
        "backup_verified",
        "previous_preserved",
        "source_preserved",
        "target_absent_before",
        "created_exclusive",
        "separate_reopen",
        "master",
        "session",
        "disk",
        "missing",
        "extra",
        "duplicate",
        "object",
        "changed",
    ],
)
async def test_protection_or_inventory_failure_stops_before_verification(
    tmp_path: Path, fault: str
) -> None:
    grant, site = _fixture()
    driver = _Driver(site)
    driver.fault = fault
    async with _open(tmp_path, grant, site, driver) as client:
        token = (await _call(client, "inspect"))["target"]
        args = _request(token, _plan())
        error = await _run(client, "draw", args, failed=True)
        stopped = await _call(client, "inspect")
        assert stopped["phase"] == "stopped" and stopped["checks"] == 0
        assert error == {"error": stopped["reason"]}
        assert stopped["reason"] != "unverified_execution"
        assert (await _call(client, "draw", args))["status"] == "failed"
        await _reject(client, "verify", _request(stopped["target"]))
        assert len(driver.calls) == 1


@pytest.mark.parametrize("fault", ["deck", "reuse"])
async def test_verification_cannot_switch_decks_or_reuse_prior_observation_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _parse)
    grant, site = _fixture()
    driver = _Driver(site)
    async with _open(tmp_path, grant, site, driver) as client:
        first = _request((await _call(client, "inspect"))["target"], _plan())
        await _run(client, "draw", first)
        driver.fault = fault
        if fault == "deck":
            error = await _run(client, "verify", failed=True)
            assert error == dict(error="verification_binding")
        else:
            assert (await _run(client, "verify"))["next"] == "repair"
            token = (await _call(client, "inspect"))["target"]
            error = await _run(client, "draw", _request(token, _plan(2)), failed=True)
            assert error["error"].startswith("draw_")
        assert (await _call(client, "inspect"))["phase"] == "stopped"
        original = await _call(client, "result", dict(operation=first["operation"]))
        assert original["result"]["observed"] == _observed(1)


@pytest.mark.parametrize(
    ("limits", "reason", "revisions", "checks"),
    [
        ({"max_revisions": 1}, "revision_limit", 1, 1),
        ({"max_checks": 2}, "check_limit", 2, 2),
        ({"max_edits": 1}, "edit_limit", 2, 3),
    ],
)
async def test_manual_limits_survive_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    limits: dict[str, int],
    reason: str,
    revisions: int,
    checks: int,
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _parse)
    grant, site = _fixture(**limits)
    driver = _Driver(site)
    async with _open(tmp_path, grant, site, driver) as client:
        for _ in range(revisions + checks):
            state = await _call(client, "inspect")
            if state["phase"] in ("place", "repair"):
                await _run(client, "draw", _request(state["target"], _plan(state["revisions"] + 1)))
            else:
                await _run(client, "verify")
        final = await _call(client, "inspect")
        assert final["phase"] == "stopped" and final["reason"] == reason
        assert (final["revisions"], final["checks"]) == (revisions, checks)
    async with _open(tmp_path, grant, site, driver) as client:
        assert await _call(client, "inspect") == final
        await _reject(client, "draw", _request(final["target"], _plan(3)))
        assert len(driver.calls) == revisions + checks


def test_released_campaign_allows_receipt_replay_only(tmp_path: Path) -> None:
    from cadence_mcp_bridge.personal_registration import reserve

    grant, site = _fixture()
    folder = tmp_path / grant.campaign
    folder.mkdir()
    enrollment = dict(scope=sha(grant.model_dump()), solver="a"*64, seeds=["a","b"],
        drawing_engine="dc5371fc40695f194595281e763b67d5e65395d948083dc25be3d25fa734ef69")
    reserve(folder / "enrollment.json", enrollment)
    key = str(uuid4())
    token = sha(enrollment)
    command = dict(action="draw", operation=key, target=token, drawing=_plan())
    reserve(folder / "0001.intent", command)
    reserve(folder / "0001.receipt", dict(request=command, status="complete",
            result={"revision":1}, state={"phase":"drc","items":[{}]}))
    before = {p.name:p.read_bytes() for p in folder.iterdir()}
    driver = _Driver(site)
    session = Campaign(tmp_path, grant, site, driver)
    try:
        assert session.submit(key,token,"draw",_plan())["status"] == "complete"
        assert session.lookup(key,True)["result"] == {"revision":1}
        with pytest.raises(Refused, match="draw_code_changed"):
            session.submit(str(uuid4()),session.token,"verify")
        assert not driver.calls and {p.name:p.read_bytes() for p in folder.iterdir()} == before
    finally:
        session.close()
