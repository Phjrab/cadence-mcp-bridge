"""Exercise the installed profile's public request surface on fictional data only."""

from __future__ import annotations

import asyncio
import secrets
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from mcp import Client
from test_personal_geometry import _guest, synthetic_site

from cadence_mcp_bridge import _personal_guard as guard
from cadence_mcp_bridge import personal_campaign as module
from cadence_mcp_bridge import personal_repair, personal_reports
from cadence_mcp_bridge.personal_registration import Data, Grant, Refused, enable, reserve, sha
from cadence_mcp_bridge.personal_server import create_server


def registration(**kwargs: Any) -> tuple[Grant, Data]:
    s = synthetic_site()
    s["geometry"]["layer"] = "Metal1"
    for i, entry in enumerate(s["targets"], 1):
        entry["library"] = f"Trial{i:02d}"
        entry["path"] = f"/fixtures/new/Trial{i:02d}"
    s.update(
        source_sha256="a" * 64,
        deck_sha256={"drc": "b" * 64, "lvs": "c" * 64},
        runset_sha256={"drc": "e" * 64, "lvs": "f" * 64},
        reports=dict(
            cell=s["cell"],
            layout_prefix="Trial",
            schematic_library="Source",
            source_sha256="a" * 64,
            pack_sha256=s["geometry"]["rule_pack"],
        ),
    )
    s["rule_bindings"] = [
        dict(name="Fictional.Clear", kind="spacing", layer="Metal1"),
        dict(name="Fictional.Surface", kind="area", layer="Metal1"),
        dict(name="Fictional.Breadth", kind="width", layer="Metal1"),
    ]
    s["reports"]["rule_layers"] = [
        dict(rule_id=r["name"], layer=r["layer"], row=i)
        for i, r in enumerate(s["rule_bindings"], 1)
    ]
    options = dict(
        campaign="Audit",
        adapter_sha256="e" * 64,
        site_sha256=sha(s),
        max_revisions=8,
        seconds=3600,
        check_seconds=120,
        max_checks=20,
        max_bytes=9000000,
        current_capacity="UNVERIFIED",
        max_edits=6,
        controls="blind_and_limit",
    )
    return Grant.model_validate(options | kwargs), s


class Site:
    def __init__(self, site: Data) -> None:
        self.site = site
        self.calls: list[Data] = []
        self.n = 0
        self.c = 0

    def __call__(self, q: Data) -> Data:
        self.calls.append(q)
        rev = q["revision"]
        tag = self.site["targets"][rev - 1]["library"]
        kind = q["kind"].removeprefix("repeat-")
        oa = kind == "oa"
        self.n += int(oa)
        self.c += int(not oa)
        assert rev == self.n
        if kind == "lvs":
            assert q["drc"]["verdict"] == "CLEAN"
        pins = dict(
            technology_tree_sha256="3" * 64,
            ordinary_sha256="4" * 64,
            include_sha256="5" * 64,
            fixed_kit_sha256="6" * 64,
        )
        source = {"source_sha256": self.site["source_sha256"]}
        g = _guest(q["expected"])
        g.update(
            source_preserved=True,
            backup_verified=True,
            existing_inputs_preserved=True,
            job_pages_preserved=True,
            older_campaigns_unchanged=True,
            backup_sha256="9" * 64,
            pins_before=pins,
            pins_after=pins,
            target_before=source,
            target_after=source,
            coordination={"own_descriptor_released": True},
            total_dedicated_charge=500,
            total_volume_decrease=700,
            actual_remaining=q["max_bytes"] - 700,
            assura_runs=int(not oa),
            layout_writes=int(oa),
            test_plan=q["plan"],
        )
        if oa:
            g.update(readback_layout_sha256=sha(rev), saved_layout_sha256=sha(rev))
        else:
            g.update(
                registered_input=dict(
                    layout_sha256=sha(rev),
                    target=tag,
                    source_sha256=self.site["source_sha256"],
                    pack_sha256=q["plan"]["rule_pack"],
                    closure_sha256=self.site["deck_sha256"][kind],
                    runset_sha256=self.site["runset_sha256"][kind],
                ),
                monitor=dict(
                    seconds_limit=q["check_seconds"],
                    reaped=True,
                    time_stop=False,
                    disk_stop=False,
                    samples=[[1]],
                    elapsed_sec=1,
                ),
            )
        return dict(
            operation=q["operation"],
            host_stable=True,
            registered_bindings_preserved=True,
            local_gate={"released": True},
            global_check_count=self.c,
            global_revision_count=self.n,
            target=tag,
            rc=0,
            guest=g,
        )


def synthetic_check(site: Data, g: Data, raw: Data, kind: str, rev: int) -> Data:
    assert raw["readback_layout_sha256"] == sha(rev)
    plan = g["test_plan"]
    wires = [w["box"] for w in plan["wires"]]
    markers = []

    def add(rule: str, b: list[int]) -> None:
        markers.append({"rule": rule, "layer": "Metal1", "box": b})

    left, bottom, right, top = wires[-2]
    if bottom - wires[0][3] < 3:
        add("Fictional.Clear", [left, wires[0][3], right, bottom])
    if top < plan["absolute_pins"]["Low"]["Ctl"][1]:
        add("Fictional.Surface", plan["absolute_pins"]["Low"]["Ctl"])
    left, bottom, right, top = wires[-1]
    if wires[1][1] - top < 3:
        add("Fictional.Clear", [left, top, right, wires[1][1]])
    if bottom > plan["absolute_pins"]["High"]["Ctl"][3]:
        add("Fictional.Surface", plan["absolute_pins"]["High"]["Ctl"])
    verdict = "VIOLATIONS" if markers else ("CLEAN" if kind == "drc" else "MATCH")
    return dict(
        complete=True,
        verdict=verdict,
        markers=markers,
        total=len(markers),
        unbound_pins=[],
        report_sha256=sha(markers),
    )


async def test_sdk_reports_control_findings_and_preserves_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(personal_reports, "parse", synthetic_check)
    seeds = iter(["0" * 32, "1" * 32])
    monkeypatch.setattr(secrets, "token_hex", lambda n: next(seeds))
    grant, s = registration()
    site = Site(s)
    session = module.Campaign(tmp_path, grant, s, site)
    try:
        async with Client(create_server(session)) as client:

            async def call(tool: str, **args: Any) -> Data:
                result = await client.call_tool("cadence_personal_" + tool, args)
                assert not result.is_error, result.content
                assert isinstance(result.structured_content, dict)
                return result.structured_content

            for bad in ("path", "command", "profile", "options", "deck", "report", "seed"):
                assert (await client.call_tool("cadence_personal_inspect", {bad: "x"})).is_error
            for expected in ("place", "drc", "lvs", "repeat-drc", "repeat-lvs", "blind", "drc"):
                current = await call("inspect")
                phase = current["phase"]
                assert phase == expected
                op = str(uuid4())
                args = dict(operation=op, target=current["target"])
                assert (await client.call_tool("cadence_personal_apply", args)).is_error
                assert await call("inspect") == current
                if phase in ("place", "blind"):
                    # Internal fixed fixtures seed observations for the read/verify tools.
                    session.submit(op, current["target"], "apply")
                else:
                    await call("verify", **args)
                for _ in range(500):
                    if (await call("status", operation=op))["status"] != "pending":
                        break
                    await asyncio.sleep(0.01)
                answer = await call("result", operation=op)
                assert answer["status"] == "complete", answer
                assert "proposal" not in answer["result"]
                if phase in ("place", "blind"):
                    assert session.submit(op, current["target"], "apply")["status"] == "complete"
                else:
                    assert (await call("verify", **args))["status"] == "complete"
                if phase == "drc" and answer["result"]["report"]["markers"]:
                    assert all(m["object_ids"] for m in answer["result"]["report"]["markers"])
            current = await call("inspect")
            assert current["phase"] == "stopped" and current["reason"] == "verification_findings"
            assert current["checks"] == 5 and current["revisions"] == 2 and current["edits"] == 0
            assert len(site.calls) == 7
    finally:
        session.close()
    restart = module.Campaign(tmp_path, grant, s, site)
    try:
        assert restart.inspect() == current
        baseline, control = restart.state["items"]
        assert baseline["qualified"] and control["drc"]["total"] == 2
        with pytest.raises(Refused):
            restart.submit(str(uuid4()), current["target"], "apply")
        # Keep the anonymous solver input contract covered independently of MCP.
        _, proposal = personal_repair.proposal(s, control, current["solver_sha256"])
        request = proposal["input"]
        assert set(request) == {"layout", "schematic", "rules", "result"}
        assert {d["rule"] for d in request["result"]["drc"]} == {"spacing", "area"}
        assert all("object_ids" not in d for d in request["result"]["drc"])
        assert restart.inspect() == current and len(site.calls) == 7
    finally:
        restart.close()


@pytest.mark.parametrize(
    "broken",
    [
        "backup_verified",
        "pins_after",
        "actual_remaining",
        "previous_preserved",
        "source_preserved",
        "layout_writes",
    ],
)
def test_halt_on_missing_protection(tmp_path: Path, broken: str) -> None:
    grant, s = registration()
    site = Site(s)

    def execute(q: Data) -> Data:
        obs = site(q)
        obs["guest"][broken] = 0
        return obs

    session = module.Campaign(tmp_path, grant, s, execute)
    op = str(uuid4())
    session.submit(op, session.inspect()["target"], "apply")
    session.close()
    assert session.lookup(op, False)["status"] == "failed" and len(site.calls) == 1
    assert session.inspect()["phase"] == "stopped"


def test_off_by_default_and_capacity(tmp_path: Path) -> None:
    config = tmp_path / "personal.toml"
    for value in ("false", "0", '"true"', "true\ncommand='never'"):
        config.write_text("experimental_personal_vm = " + value, encoding="ascii")
        with pytest.raises(Refused):
            enable(config)
    config.write_text("experimental_personal_vm = true", encoding="ascii")
    enable(config)
    assert guard.personal_space(1, -1, 20, 10)
    assert not guard.personal_space(1, 10, 20, 10)
    assert not guard.personal_space(10, 0, 20, 10)


def test_backup_must_be_new_and_checked(tmp_path: Path) -> None:
    calls = []

    class Copies:
        def copy_owned(self, *args: Any) -> bool:
            calls.append(args)
            return True

    def invoke() -> None:
        guard.personal_backup(
            Copies(),
            "source",
            "e" * 64,
            str(tmp_path / "new"),
            "example",
            [("defs", b"x", "d" * 64)],
            lambda p: Path(p).mkdir(),
            lambda *args: None,
            lambda: "",
        )

    with pytest.raises(ValueError, match="backup_unconfirmed"):
        invoke()
    with pytest.raises(ValueError, match="backup_destination"):
        invoke()
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("limits", "expected"),
    [({"max_checks": 1}, "check_limit"), ({"max_revisions": 1}, "revision_limit")],
)
def test_bounded_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limits: Data, expected: str
) -> None:
    monkeypatch.setattr(personal_reports, "parse", synthetic_check)
    grant, s = registration(**limits)
    site = Site(s)
    for action in ["apply", "verify", "verify", "verify", "verify"]:
        session = module.Campaign(tmp_path, grant, s, site)
        op = str(uuid4())
        session.submit(op, session.inspect()["target"], action)
        session.close()
        assert session.lookup(op, False)["status"] == "complete"
        if session.inspect()["phase"] == "stopped":
            break
    snapshot = session.inspect()
    assert snapshot["reason"] == expected
    assert snapshot["revisions"] == 1 and snapshot["checks"] <= grant.max_checks
    assert snapshot["dedicated_bytes"] == 500 and snapshot["volume_decrease_bytes"] == 700
    assert len(site.calls) == 1 + snapshot["checks"]


def test_lost_receipt_does_not_reissue_or_advance(tmp_path: Path) -> None:
    grant, s = registration()
    site = Site(s)
    session = module.Campaign(tmp_path, grant, s, site)
    token = session.inspect()["target"]
    op = str(uuid4())
    session.close()
    reserve(session.folder / "0001.intent", dict(operation=op, target=token, action="apply"))
    restart = module.Campaign(tmp_path, grant, s, site)
    try:
        assert restart.submit(op, token, "apply")["status"] == "unresolved"
        with pytest.raises(Refused):
            restart.submit(str(uuid4()), token, "apply")
        assert not site.calls
    finally:
        restart.close()


def test_rule_registration_is_exact_and_local() -> None:
    from cadence_mcp_bridge.personal_bindings import bindings, semantic_markers

    _, site = registration()
    assert set(bindings(site).values()) == {"spacing", "area", "width"}
    row = {"rule": "Fictional.Breadth", "layer": "Metal1", "box": [0, 0, 2, 2]}
    assert semantic_markers(site, {"markers": [row]})[0]["rule"] == "width"
    with pytest.raises(Refused, match="unregistered"):
        semantic_markers(site, {"markers": [row | {"layer": "Metal2"}]})
    site["rule_bindings"].append(site["rule_bindings"][0])
    with pytest.raises(Refused, match="duplicate"):
        bindings(site)
    site.pop("rule_bindings")
    with pytest.raises(Refused, match="required"):
        bindings(site)
