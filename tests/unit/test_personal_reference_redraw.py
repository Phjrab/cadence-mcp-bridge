"""Internal qualification with fictional observations and no external driver."""

import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from mcp import Client
from test_personal_campaign import Site
from test_personal_multilayer import stub, toy

from cadence_mcp_bridge import personal_repair, personal_reports
from cadence_mcp_bridge.personal_campaign import Campaign
from cadence_mcp_bridge.personal_registration import Data, Grant, Refused, sha
from cadence_mcp_bridge.personal_server import create_server


def _op() -> str:
    return str(uuid4())


def _drive(folder: Path, grant: Grant, driver: Site, action: str) -> Data:
    campaign = Campaign(folder, grant, driver.site, driver)
    operation = _op()
    try:
        campaign.submit(operation, campaign.token, action)
    finally:
        campaign.close()
    result = campaign.lookup(operation, True)
    assert result["status"] == "complete", result
    return dict(result["result"])


def _trial(
    folder: Path, monkeypatch: pytest.MonkeyPatch, fault: str = ""
) -> tuple[Grant, Site, Data]:
    grant, site = toy("metal_gap")
    grant = grant.model_copy(update=dict(max_revisions=3, max_checks=9, max_edits=1))
    driver = Site(site)

    def parser(site: Data, guest: Data, raw: Data, kind: str, rev: int) -> Data:
        report = stub(site, guest, raw, kind, rev)
        if rev == 2:
            marker = report["markers"][0]
            if fault == "wrong_edge":
                marker["box"][3] = marker["box"][1] + 1
            if fault == "wrong_kind":
                marker["rule"] = "Toy_width"
            if fault == "multiple":
                report["markers"].append(deepcopy(marker))
                report["total"] = 2
        if rev == 3 and fault == "third":
            wire = guest["test_plan"]["wires"][-1]
            report.update(
                total=1,
                verdict="VIOLATIONS",
                markers=[dict(rule="Toy_width", layer="Metal2", box=wire["box"])],
            )
        return report

    monkeypatch.setattr(personal_reports, "parse", parser)
    monkeypatch.setattr(personal_repair, "proposal", lambda *_: pytest.fail("implicit edit"))
    for next_phase in ("drc", "lvs", "repeat-drc", "repeat-lvs", "blind", "drc"):
        action = "apply" if next_phase == "drc" else "verify"
        assert _drive(folder, grant, driver, action)["next"] == next_phase
    result = _drive(folder, grant, driver, "verify")
    assert result["revision"] == 2 and result["parent"] == 1
    assert result["report"]["verdict"] == "VIOLATIONS"
    assert len(driver.calls) == 7
    return grant, driver, result


async def test_only_explicit_bound_reference_creates_a_third_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grant, driver, violation = _trial(tmp_path, monkeypatch)
    assert violation["next"] == "manual" and violation["reason"] is None
    session = Campaign(tmp_path, grant, driver.site, driver)
    plan = deepcopy(driver.calls[0]["plan"])
    pin = sha(plan)
    target = session.token
    assert sha(json.loads((session.folder / "0007.receipt").read_bytes())) == target
    op = _op()
    try:
        async with Client(create_server(session)) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            args = dict(operation=op, target=target, plan=plan, baseline_plan_sha256=pin)
            for name in ("reference_redraw", "submit_reference_redraw", "apply", "draw"):
                tool = "cadence_personal_" + name
                assert tool not in names
                assert (await client.call_tool(tool, args)).is_error
        for action in ("apply", "verify", "reference_redraw", "manual"):
            with pytest.raises(Refused):
                session.submit(op, target, action)
        with pytest.raises(Refused):
            session.submit(op, target, "draw", plan)
        for token, selection, digest in (
            (sha("stale"), plan, pin),
            (target, plan, sha("wrong")),
            (target, driver.calls[5]["plan"], pin),
            (target, driver.calls[5]["plan"], sha(driver.calls[5]["plan"])),
            (target, dict(plan, extra=True), pin),
            (target, {}, pin),
        ):
            with pytest.raises(Refused):
                session.submit_reference_redraw(op, token, selection, digest)
        assert not (session.folder / "0008.intent").exists() and len(driver.calls) == 7
        assert session.submit_reference_redraw(op, target, plan, pin)["status"] == "pending"
        plan.clear()
    finally:
        session.close()
    answer = session.lookup(op, True)
    assert answer["status"] == "complete", answer
    third = answer["result"]
    assert third["revision"] == 3 and third["parent"] == 2 and third["case"] == "blind"
    assert third["plan_sha256"] == pin and "proposal" not in third
    assert driver.calls[7]["plan"] == driver.calls[0]["plan"]
    assert third["layout_sha256"] not in {sha(1), sha(2)}
    assert third["next"] == "drc"
    replay = Campaign(tmp_path, grant, driver.site, driver)
    try:
        original = driver.calls[0]["plan"]
        assert replay.submit_reference_redraw(op, target, original, pin)["status"] == "complete"
        with pytest.raises(Refused, match="operation_conflict"):
            replay.submit_reference_redraw(op, target, {}, pin)
        with pytest.raises(Refused):
            replay.submit_reference_redraw(_op(), replay.token, original, pin)
        assert replay.inspect()["edits"] == 1 and len(driver.calls) == 8
    finally:
        replay.close()
    for expected in ("CLEAN", "MATCH", "CLEAN", "MATCH"):
        result = _drive(tmp_path, grant, driver, "verify")
        assert result["report"]["verdict"] == expected and result["report"]["total"] == 0
    assert result["next"] == "complete" and len(driver.calls) == 12
    assert not list(tmp_path.rglob("*.proposal"))


@pytest.mark.parametrize("fault", ["wrong_edge", "wrong_kind", "multiple"])
def test_wrong_finding_cannot_open_reference_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    grant, driver, result = _trial(tmp_path, monkeypatch, fault)
    assert result["next"] == "stopped" and result["reason"] == "verification_findings"
    session = Campaign(tmp_path, grant, driver.site, driver)
    try:
        plan = driver.calls[0]["plan"]
        with pytest.raises(Refused, match="reference_not_available"):
            session.submit_reference_redraw(_op(), session.token, plan, sha(plan))
        assert len(driver.calls) == 7
    finally:
        session.close()


@pytest.mark.parametrize("file", ["0001.receipt", "0005.intent", "0007.receipt", "readback-2.json"])
def test_changed_evidence_blocks_before_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, file: str
) -> None:
    grant, driver, _ = _trial(tmp_path, monkeypatch)
    session = Campaign(tmp_path, grant, driver.site, driver)
    try:
        plan = driver.calls[0]["plan"]
        evidence = session.folder / file
        data = json.loads(evidence.read_bytes())
        data["foreign"] = True
        evidence.write_text(json.dumps(data), encoding="ascii")
        with pytest.raises(Refused):
            session.submit_reference_redraw(_op(), session.token, plan, sha(plan))
        assert not (session.folder / "0008.intent").exists() and len(driver.calls) == 7
    finally:
        session.close()


def test_new_failure_after_reference_is_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grant, driver, _ = _trial(tmp_path, monkeypatch, "third")
    session = Campaign(tmp_path, grant, driver.site, driver)
    try:
        plan = driver.calls[0]["plan"]
        session.submit_reference_redraw(_op(), session.token, plan, sha(plan))
    finally:
        session.close()
    result = _drive(tmp_path, grant, driver, "verify")
    assert result["next"] == "stopped" and result["reason"] == "verification_findings"
    assert len(driver.calls) == 9
