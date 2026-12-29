"""Host-only campaign integration. The fixture captures bytes and never executes them.

Only the site and report parser are synthetic. The native observations below
are hand-enumerated separately from both the renderer and campaign planner.
"""

from pathlib import Path

import pytest
from mcp import Client
from test_personal_draw_campaign import (
    _PREFIX,
    _call,
    _Driver,
    _fixture,
    _observed,
    _open,
    _parse,
    _plan,
    _request,
    _run,
)
from test_personal_draw_oa import _frame, _site

from cadence_mcp_bridge import personal_reports
from cadence_mcp_bridge.personal_draw import compile_plan
from cadence_mcp_bridge.personal_draw_oa import render
from cadence_mcp_bridge.personal_registration import Data, Grant, encode, sha


def _native() -> tuple[Grant, Data]:
    grant, site = _fixture()
    sample, _ = _site()
    oa = sample["drawing_oa"]
    variants = sample["drawing_bindings"]["variants"]
    site["geometry"]["scale"] = sample["geometry"]["scale"]
    source = site["reports"]["schematic_library"]
    site["drawing_oa"] = dict(
        technology=oa["technology"],
        libraries={"Catalog": oa["libraries"]["Catalog"], source: "/toy/" + source},
        layers={"Metal1": "Ink", "Metal2": "Chalk", "Opening": "Dot"},
        variants={"TileA": oa["variants"]["Tile"], "TileB": oa["variants"]["Child"]},
    )
    bound = site["drawing_bindings"]
    bound.update(
        source_path="/toy/" + source,
        variants={"TileA": variants["Tile"], "TileB": variants["Child"]},
    )
    for kind in ("drc", "lvs"):
        variants["Child"][kind].update(
            pack_sha256=bound["pack_sha256"],
            deck_sha256=site["deck_sha256"][kind],
            runset_sha256=site["runset_sha256"][kind],
        )
    return grant.model_copy(update={"site_sha256": sha(site)}), site


def _lines(rev: int) -> list[str]:
    first = "5|5|21|7" if rev == 1 else "4|4|22|8"
    second = "19|5|35|7" if rev < 3 else "18|4|36|8"
    return [
        f"DOA_V|Trial{rev:02d}|Example|10",
        "DOA_I|A|Catalog|Tile|R0|4|4|4|4|20|12",
        "DOA_T|A|Tap|Ink|pin|4|4|8|8",
        "DOA_P|A|Mode|string|Blue",
        "DOA_P|A|Count|int|7",
        "DOA_P|A|Width|float|125000000000",
        "DOA_I|B|Catalog|Child|MY|36|4|20|4|36|12",
        "DOA_T|B|Tap|Chalk|pin|32|4|36|8",
        "DOA_C|B|Tap|N",
        "DOA_N|N",
        "DOA_R|r_W0_0|Ink|drawing|N|" + first,
        "DOA_R|r_W1_0|Chalk|drawing|N|" + second,
        "DOA_R|r_V0_bottom|Ink|drawing|N|18|4|22|8",
        "DOA_R|r_V0_top|Chalk|drawing|N|18|4|22|8",
        "DOA_R|r_V0_cut|Dot|drawing|N|19|5|21|7",
        "DOA_R|p_Start|Ink|pin|N|4|4|8|8",
        "DOA_PIN|p_Start|Start|N|input",
        "DOA_L|l_Start|Ink|label|N|6|6|2",
        "DOA_R|p_Stop|Chalk|pin|N|32|4|36|8",
        "DOA_PIN|p_Stop|Stop|N|output",
        "DOA_L|l_Stop|Chalk|label|N|34|6|2",
    ]


class _Capture(_Driver):
    def __init__(self, site: Data) -> None:
        super().__init__(site)
        self.programs: list[tuple[bytes, bytes]] = []

    def __call__(self, q: Data) -> Data:
        if "drawing_oa" not in self.site or q["kind"] != "oa":
            # No bytes anywhere in a data-only request. The parent driver also
            # rejects the internal program keys even when set to null or text.
            assert b"DOA_BEGIN" not in encode(q)
            return super().__call__(q)
        create, reopen = q["create"], q["reopen"]
        assert type(create) is bytes and type(reopen) is bytes
        self.programs.append((create, reopen))
        response = super().__call__({k: v for k, v in q.items() if k not in ("create", "reopen")})
        guest = response["guest"]
        saved, reopened = guest["saved"], guest["reopened"]
        rows = _lines(q["revision"])
        saved.update(_frame(rows))
        reopened.update(_frame(rows[::-1], "reopen"))
        for stage in (saved, reopened):
            stage["masters"] = {}
            for key in ("A", "B"):
                registered = self.site["drawing_bindings"]["variants"]["Tile" + key]
                stage["masters"][key] = {
                    field: registered[field]
                    for field in ("geometry_sha256", "parameters_sha256", "layout_sha256")
                    if field in registered
                }
            stage["masters"]["B"]["connections"] = {"Tap": "N"}
        if self.fault == "no_lines":
            del saved["lines"]
        elif self.fault == "missing_row":
            reopened["lines"].pop(1)
        elif self.fault == "extra_row":
            saved["lines"].insert(1, rows[-1])
        elif self.fault == "changed_row":
            reopened["lines"][1] = "DOA_L|l_Stop|Chalk|label|N|35|6|2"
        elif self.fault == "phase":
            reopened["lines"] = saved["lines"][:]
        elif self.fault == "child":
            reopened["masters"]["B"]["layout_sha256"] = sha("other")
        elif self.fault == "unwired":
            saved["lines"].remove("DOA_C|B|Tap|N")
        elif self.fault == "net_swap":
            i = reopened["lines"].index("DOA_C|B|Tap|N")
            reopened["lines"][i] = "DOA_C|B|Tap|Elsewhere"
        elif self.fault == "lost_map":
            del saved["masters"]["B"]["connections"]
        elif self.fault == "changed_map":
            reopened["masters"]["B"]["connections"]["Tap"] = "Elsewhere"
        return response


async def _visible(client: Client, name: str, args: Data, *, reject: bool = False) -> None:
    result = await client.call_tool(_PREFIX + name, args)
    assert result.is_error is reject
    text = str(result.content) + str(result.structured_content)
    for marker in (
        "DOA_",
        "doaRead(",
        "dbCreate",
        "dbSave(",
        "/toy/",
        "drawing_oa",
        "Catalog",
        "ForbiddenInput",
    ):
        assert marker not in text


@pytest.mark.parametrize("native", [False, True])
async def test_only_a_registered_drawing_write_receives_programs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, native: bool
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _parse)
    grant, site = _native() if native else _fixture()
    driver = _Capture(site)
    async with _open(tmp_path, grant, site, driver) as client:
        before = await _call(client, "inspect")
        target = before["target"]
        args = _request(target, _plan())
        for field in ("create", "reopen", "expected", "drawing_oa", "lines"):
            await _visible(client, "draw", args | {field: "ForbiddenInput()"}, reject=True)
        override = _plan()
        override["devices"][0]["master"] = "ForbiddenInput()"
        await _visible(client, "preview", dict(target=target, plan=override), reject=True)
        await _visible(client, "draw", dict(args, plan=override), reject=True)
        await _visible(client, "drawing_inputs", {})
        await _visible(client, "preview", dict(target=target, plan=_plan()))
        assert await _call(client, "inspect") == before and not driver.calls
        answer = await _run(client, "draw", args)
        assert answer["observed"] == _observed(1) and answer["next"] == "drc"
        await _visible(client, "draw", args)
        for name in ("status", "result"):
            await _visible(client, name, dict(operation=args["operation"]))
        assert len(driver.calls) == 1
        report = await _run(client, "verify")
        assert report["next"] == "repair"
        await _visible(client, "inspect", {})
        repair = await _call(client, "inspect")
        await _visible(client, "result", dict(operation=repair["operations"][-1]))
        assert len(driver.programs) == int(native)

        # Reordering, reversing and splitting wire segments changes the payload
        # but leaves the physical arrangement unchanged.
        repeated = _plan()
        repeated["devices"].reverse()
        repeated["routes"][0]["points"] = [[20, 6], [14, 6], [6, 6]]
        repeated["routes"].reverse()
        assert (
            compile_plan(site, repeated)["inventory_sha256"]
            != compile_plan(site, _plan())["inventory_sha256"]
        )
        retry = _request(repair["target"], repeated)
        await _visible(client, "preview", dict(target=repair["target"], plan=repeated), reject=True)
        await _visible(client, "draw", retry, reject=True)
        assert await _call(client, "inspect") == repair and len(driver.calls) == 2

        corrected = _request(repair["target"], _plan(2))
        assert (await _run(client, "draw", corrected))["observed"] == _observed(2)
        assert (await _run(client, "verify"))["next"] == "lvs"
        assert (await _run(client, "verify"))["next"] == "repair"
        assert [call["kind"] for call in driver.calls] == ["oa", "drc", "oa", "drc", "lvs"]
        if native:
            assert driver.programs == [render(site, _plan(rev), rev)[:2] for rev in (1, 2)]
        else:
            assert not driver.programs


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("no_lines", "draw_oa_observation"),
        ("missing_row", "draw_oa_observation"),
        ("extra_row", "draw_oa_observation"),
        ("changed_row", "draw_oa_observation"),
        ("phase", "draw_oa_observation"),
        ("session", "draw_session_reused"),
        ("child", "draw_observation"),
        ("unwired", "draw_oa_observation"),
        ("net_swap", "draw_oa_observation"),
        ("lost_map", "draw_observation"),
        ("changed_map", "draw_observation"),
        ("changed", "draw_reopen_mismatch"),
    ],
)
async def test_native_and_logical_observations_are_both_mandatory(
    tmp_path: Path, fault: str, reason: str
) -> None:
    grant, site = _native()
    driver = _Capture(site)
    driver.fault = fault
    async with _open(tmp_path, grant, site, driver) as client:
        target = (await _call(client, "inspect"))["target"]
        args = _request(target, _plan())
        assert await _run(client, "draw", args, failed=True) == {"error": reason}
        await _visible(client, "result", dict(operation=args["operation"]))
        state = await _call(client, "inspect")
        assert state["phase"] == "stopped" and state["checks"] == 0
        await _visible(client, "verify", _request(state["target"]), reject=True)
        assert len(driver.calls) == len(driver.programs) == 1


async def test_native_session_cannot_be_reused_after_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(personal_reports, "parse", _parse)
    grant, site = _native()
    driver = _Capture(site)
    async with _open(tmp_path, grant, site, driver) as client:
        first = _request((await _call(client, "inspect"))["target"], _plan())
        original = await _run(client, "draw", first)
        assert (await _run(client, "verify"))["next"] == "repair"
    driver.fault = "reuse"
    async with _open(tmp_path, grant, site, driver) as client:
        retry = _request((await _call(client, "inspect"))["target"], _plan(2))
        assert await _run(client, "draw", retry, failed=True) == {"error": "draw_session_reused"}
        old = await _call(client, "result", dict(operation=first["operation"]))
        assert old["result"] == original and len(driver.programs) == 2
