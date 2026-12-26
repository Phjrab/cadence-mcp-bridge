"""Fictional return contacts, qualified windows and child error associations."""

import json
from copy import deepcopy

import pytest
from test_personal_geometry import _guest
from test_personal_routing import synthetic_site

from cadence_mcp_bridge import (
    layout_assura_reports,
    personal_oa,
    personal_planes,
    personal_reports,
    personal_routing,
)
from cadence_mcp_bridge.personal_bindings import bindings
from cadence_mcp_bridge.personal_registration import Data, Refused


def _site(orient: str = "R0") -> Data:
    s = synthetic_site(4)
    s["geometry"]["rules"]["bulk_areas"] = {"DemoBody": 160}
    for dev in s["schematic"]["devices"].values():
        if dev["kind"] == "nmos":
            dev["orient"] = orient
            dev["bulk"] = dict(layer="DemoBody", box=[-7, 9, -1, 19], window=[-10, -3, 0, 22])
    s["rule_bindings"] = [dict(name="TOY.BODY", kind="area", layer="DemoBody")]
    s["reports"] = dict(
        cell="Example",
        schematic_library="ExampleSrc",
        layout_prefix="Trial",
        dbu_per_um=100,
        drc_rows=1,
        rule_layers=[dict(row=1, rule_id="TOY.BODY", layer="DemoBody")],
        source_sha256="d" * 64,
        pack_sha256="e" * 64,
        cdf_fields=[dict(name="contact", kind="string")],
    )
    return s


def _txt(box: list[int]) -> str:
    return " ".join(f"{n / 100:.2f}" for n in box)


@pytest.mark.parametrize("orient", ["R0", "MY"])
def test_locked_body_on_identical_masters(orient: str) -> None:
    s = _site(orient)
    original = deepcopy(s)
    z = personal_routing.plan(s)
    bodies = personal_routing.bulk_contacts(s)
    assert len(bodies) == 2
    create, reopen, rows = personal_oa.render(s, z, 1)
    assert create.count(b'list("DemoBody" "drawing")') == 2
    assert b"dbCreateRect" not in reopen
    assert personal_oa.observe(s, _guest(rows)) == personal_planes.inventory(z)
    assert s == original and personal_planes.audit(s, z) == []
    assert bindings(s) == {("TOY.BODY", "DemoBody"): "area"}
    for body in bodies:
        a, b, c, d = body["box"]
        assert (c - a) * (d - b) >= 160
        assert all(
            body["box"][i] <= body["original"][i] < body["original"][i + 2] <= body["box"][i + 2]
            for i in (0, 1)
        )
        assert a >= z["devices"][body["instance"]][0] - 10
    damaged = [r for r in rows if not r.startswith("LY06_RECT|bulk1|")]
    with pytest.raises(Refused):
        personal_oa.observe(s, _guest(damaged))
    body = bodies[1]
    block = (
        ["", "", 'Cell Name : LowDevice layout Fictional contact="separate" contact="separate"']
        + [""] * 6
        + ["1 X " + _txt([-7, 9, -1, 19])]
    )
    cfg = personal_reports._Site.model_validate_json(json.dumps(s["reports"]))
    obs = [r.split("|") for r in rows]
    world: tuple[int, int, int, int] = tuple(body["original"])
    instance = personal_reports._terminal(cfg, obs, block, "DemoBody", world, bodies)
    assert instance == "Switch2"
    report = {"markers": [dict(layer="DemoBody", box=list(world), instance=instance)]}
    personal_planes.related(report, z, s)
    assert report["markers"][0]["object_ids"] == ["Switch2.B"]
    duplicate = next(r for r in obs if r[:2] == ["LY06_INSTANCE", instance])
    with pytest.raises(ValueError):
        personal_reports._terminal(cfg, [*obs, duplicate], block, "DemoBody", world, bodies)
    for change in ("cdf", "world", "local", "missing", "wrong_body"):
        altered = deepcopy(block)
        measured = deepcopy(obs)
        if change == "cdf":
            altered[2] = altered[2].replace("separate", "other")
        if change == "local":
            altered[-1] = "1 X -0.07 0.09 -0.01 0.18"
        if change == "missing":
            measured = [r for r in measured if r[:3] != ["LY06_TERM", instance, "B"]]
        if change == "wrong_body":
            next(r for r in measured if r[:3] == ["LY06_TERM", instance, "B"])[3] = "-900"
        with pytest.raises(ValueError):
            personal_reports._terminal(
                cfg,
                measured,
                altered,
                "DemoBody",
                (world[0] + 1, *world[1:]) if change == "world" else world,
                bodies,
            )


@pytest.mark.parametrize(
    "change",
    ["missing", "metal", "unrelated", "crowded", "outside", "too_small", "overlap", "on_gate"],
)
def test_bulk_is_fail_closed(change: str) -> None:
    s = _site()
    area = s["geometry"]["rules"]["bulk_areas"]
    body = s["schematic"]["devices"]["Switch0"]["bulk"]
    if change == "missing":
        area.clear()
    if change == "metal":
        body["layer"] = "Metal1"
    if change == "unrelated":
        body["box"] = [-9, 0, -7, 1]
    if change == "crowded":
        body["window"] = [-7, 9, -1, 19]
    if change == "outside":
        body["window"][0] = -11
    if change == "too_small":
        area["DemoBody"] = 999
    if change == "overlap":
        body["window"][2] = 6
    if change == "on_gate":
        body["window"][2] = 18
    with pytest.raises(Refused):
        personal_routing.plan(s)


def test_fitting_contact_is_not_duplicated() -> None:
    s = _site()
    s["geometry"]["rules"]["bulk_areas"]["DemoBody"] = 60
    z = personal_routing.plan(s)
    create, _, rows = personal_oa.render(s, z, 1)
    assert b"DemoBody" not in create
    assert personal_oa.observe(s, _guest(rows)) == personal_planes.inventory(z)
    s["rule_bindings"][0]["kind"] = "width"
    with pytest.raises(Refused):
        bindings(s)


def test_repeated_child_rule_is_bound_per_instance(monkeypatch: pytest.MonkeyPatch) -> None:
    s = _site()
    cfg = personal_reports._Site.model_validate_json(json.dumps(s["reports"]))
    z = personal_routing.plan(s)
    _, _, rows = personal_oa.render(s, z, 1)
    contacts = personal_routing.bulk_contacts(s)
    msg = "TOY.BODY: example"
    monkeypatch.setattr(
        layout_assura_reports, "_count_rows", lambda *args, **kw: [(cfg.rule_layers[0], msg)] * 2
    )
    errors = []
    for b in contacts:
        errors.extend(
            [
                "Rule No. 1 : " + msg,
                "Real Error Count : 1; Flat Error Count : 1",
                'Cell Name : LowDevice layout Fictional contact="separate" contact="separate"',
                "Cell Errors Real Errors Cell Placements Environments",
                "1 1 1 1",
                "[redacted]",
                "1 1 " + _txt(b["original"]),
                "Shape Environments Status & Error Marker",
                "1 X1 Y1 X2 Y2",
                "1 X -0.07 0.09 -0.01 0.19",
            ]
        )

    def get(blocks: list[str]) -> list[Data]:
        return personal_reports._markers(
            cfg,
            "Trial01",
            [r.split("|") for r in rows],
            [],
            blocks,
            multilayer=True,
            contacts=contacts,
        )

    got = get(errors)
    assert [m["object_ids"] for m in got] == [["Switch0.B"], ["Switch2.B"]]
    for broken in (errors[:10] * 2, errors[:-1], errors[:10]):
        with pytest.raises(ValueError):
            get(broken)
