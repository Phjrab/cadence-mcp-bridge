"""Fictional two-plane observations and measured recheck boundaries."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from test_personal_campaign import Site, registration
from test_personal_routing import _assert_connected, synthetic_site

from cadence_mcp_bridge import personal_multilayer as ml
from cadence_mcp_bridge import personal_planes as planes
from cadence_mcp_bridge import personal_repair, personal_reports, personal_routing
from cadence_mcp_bridge.personal_campaign import Campaign
from cadence_mcp_bridge.personal_registration import Data, Grant, Refused, sha
from cadence_mcp_bridge.personal_solver import accept


def toy(mode: str = "none", count: int = 2) -> tuple[Grant, Data]:
    grant, old = registration()
    s = synthetic_site(count)
    choices = [
        ("width", "Metal2"),
        ("spacing", "Metal2"),
        ("short", "Metal2"),
        ("enclosure", "Via"),
        ("via_spacing", "Via"),
        ("area", "Metal2"),
    ]
    s["rule_bindings"] = [dict(name="Toy_" + k, kind=k, layer=layer) for k, layer in choices]
    s["runset_sha256"] = old["runset_sha256"]
    s["deck_sha256"] = old["deck_sha256"]
    s["reports"] = old["reports"] | dict(
        source_sha256=s["source_sha256"],
        cell=s["cell"],
        pack_sha256=s["geometry"]["rule_pack"],
        rule_layers=[
            dict(row=i, layer=r["layer"], rule_id=r["name"])
            for i, r in enumerate(s["rule_bindings"], 1)
        ],
    )
    return Grant.model_validate(grant.model_dump() | dict(controls=mode, site_sha256=sha(s))), s


def stub(site: Data, g: Data, raw: Data, kind: str, rev: int) -> Data:
    """Synthetic report transport. No proposal or expected correction enters this oracle."""
    assert raw["readback_layout_sha256"] == sha(rev)
    z = g["test_plan"]
    rows = planes.state(site, z)
    markers = []
    unbound = []
    for problem in rows.issues:
        if problem.kind == "open":
            if kind == "lvs":
                unbound.append({"side": "S", "pin": problem.net})
            continue
        assert kind == "drc"
        layer = "Via" if problem.kind == "enclosure" else "Metal2"
        target = rows.metal[problem.indices[0]]
        if problem.kind in ("short", "spacing"):
            target = next(
                w
                for w in rows.metal
                if w.layer == "Metal2" and w.box[2] - w.box[0] <= 6 and w.box[0] > 0
            )
        marker = dict(rule="Toy_" + problem.kind, layer=layer, box=list(target.box))
        if marker not in markers:
            markers.append(marker)
    verdict = (
        ("VIOLATIONS" if markers else "CLEAN")
        if kind == "drc"
        else ("MISMATCH" if unbound else "MATCH")
    )
    return dict(
        complete=True,
        verdict=verdict,
        total=len(markers) + len(unbound),
        markers=markers,
        unbound_pins=unbound,
        report_sha256=sha([markers, unbound]),
    )


def run(
    folder: Path, mode: str, monkeypatch: pytest.MonkeyPatch
) -> tuple[Data, list[Data], Data, Data]:
    grant, s = toy(mode)
    monkeypatch.setattr(personal_reports, "parse", stub)
    site = Site(s)
    history = []
    for _ in range(9):
        session = Campaign(folder, grant, s, site)
        info = session.inspect()
        if info["phase"] == "stopped":
            session.close()
            break
        assert info["phase"] in {"place", "blind", "drc", "lvs", "repeat-drc", "repeat-lvs"}
        key = str(uuid4())
        action = "apply" if info["phase"] in ("place", "blind") else "verify"
        session.submit(key, info["target"], action)
        session.close()
        answer = session.lookup(key, True)
        assert answer["status"] == "complete", answer
        history.append(answer["result"])
    assert len(site.calls) == len(history)
    for req in site.calls:
        if req["kind"] == "repeat-lvs":
            _assert_connected(s, req["plan"])
    return info, history, s, session.state["items"][-1]


@pytest.mark.parametrize(
    "mode", ["via_open", "metal_open", "short_bridge", "via_shift", "metal_gap", "blind_and_limit"]
)
def test_full_rechecks(tmp_path: Path, mode: str, monkeypatch: pytest.MonkeyPatch) -> None:
    info, log, site, control = run(tmp_path, mode, monkeypatch)
    assert (info["phase"], info["reason"], info["edits"]) == ("stopped", "verification_findings", 0)
    assert info["revisions"] == 2 and info["accepted_revision"] == 2
    assert [x["kind"] for x in log[:5]] == ["oa", "drc", "lvs", "repeat-drc", "repeat-lvs"]
    assert not log[4]["mandatory_failures"]
    assert [x["report"]["verdict"] for x in log[1:5]] == ["CLEAN", "MATCH", "CLEAN", "MATCH"]
    assert all(x["layout_sha256"] == log[0]["layout_sha256"] for x in log[:5])
    assert log[5]["kind"] == "oa" and log[5]["layout_sha256"] != log[0]["layout_sha256"]
    assert all(x["layout_sha256"] == log[5]["layout_sha256"] for x in log[5:])
    assert all("proposal" not in x for x in log)
    if mode in {"via_open", "metal_open"}:
        assert info["checks"] == 6 and len(log) == 8
        assert [x["report"]["verdict"] for x in log[6:]] == ["CLEAN", "MISMATCH"]
        assert log[-1]["report"]["unbound_pins"]
    else:
        assert info["checks"] == 5 and len(log) == 7
        assert log[-1]["kind"] == "drc" and log[-1]["report"]["verdict"] == "VIOLATIONS"
        markers = log[-1]["report"]["markers"]
        assert markers and all(m["object_ids"] for m in markers)
        if mode == "blind_and_limit":
            assert log[-1]["report"]["total"] == 2

    # Exercise the isolated calculation separately. Its result never enters the campaign.
    original = deepcopy(control)
    candidate, p = personal_repair.proposal(site, control, info["solver_sha256"])
    assert control == original
    assert p["solver_sha256"] == info["solver_sha256"] and p["input_sha256"] == sha(p["input"])
    assert set(p["input"]) == {"schematic", "layout", "rules", "result"}
    assert set(p["input"]["schematic"]) == {"terminals", "ports"}
    assert all(set(w) == {"layer", "box"} for w in p["input"]["layout"]["wires"])
    assert all(
        set(m) == {"rule", "layer", "box"} and not m["rule"].startswith("Toy")
        for m in p["input"]["result"]["drc"]
    )
    if mode == "blind_and_limit":
        assert len(planes.audit(site, candidate)) == 1
    else:
        _assert_connected(site, candidate)
        assert not planes.audit(site, candidate)


def test_recheck_rejects_new_finding_instead_of_accepting_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    info, log, site, control = run(tmp_path, "via_open", monkeypatch)
    assert info["accepted_revision"] == 2 and log[-1]["kind"] == "lvs"
    candidate, _ = personal_repair.proposal(site, control, info["solver_sha256"])
    worse = dict(
        complete=True,
        verdict="VIOLATIONS",
        total=1,
        markers=[dict(rule="Toy_spacing", layer="Metal2", box=candidate["wires"][-1]["box"])],
    )
    assert not accept(control["drc"], worse, control["flags"], planes.audit(site, candidate))


@pytest.mark.parametrize("count", range(1, 9))
def test_route_components_and_area(count: int) -> None:
    _, s = toy(count=count)
    z = personal_routing.plan(s)
    assert not planes.audit(s, z) and len(z["vias"]) == 4 * count
    assert ml.area([(0, 0, 8, 8), (2, 0, 10, 8)]) == 80


def test_distinct_topology_and_contacts_are_data() -> None:
    _, s = toy(count=4)
    devices = s["schematic"]["devices"]
    devices["Switch0"]["terminals"]["S"] = "Link"
    devices["Switch2"]["terminals"]["D"] = "Link"
    s["schematic"]["ports"]["Second"] = "input"
    for key in ("Switch2", "Switch3"):
        devices[key]["terminals"]["G"] = "Second"
    z = personal_routing.plan(s)
    assert not planes.audit(s, z)
    assert {w["net"] for w in z["wires"] if w["layer"] == "Metal2"} == set(
        s["schematic"]["ports"]
    ) | {"Link"}


def request(s: Data, z: Data, rule: str, box: list[int], layer: str = "Metal2") -> Data:
    return dict(
        layout=planes.inventory(z),
        schematic=planes.schematic(s),
        rules=planes.rules(s),
        result=dict(drc=[dict(rule=rule, layer=layer, box=box)], lvs=None),
    )


def test_duplicate_cut_and_inconsistent_marker() -> None:
    _, s = toy()
    z = personal_routing.plan(s)
    x, y = z["vias"][0]["at"]
    z["vias"].append(dict(id="extra", net=z["vias"][0]["net"], at=[x + 2, y]))
    q = request(s, z, "via_spacing", [x - 4, y - 4, x + 6, y + 4], "Via")
    edit = ml.calculate(q)
    assert edit["target"] == "via" and edit["new"] is None
    planes.apply(s, z, edit)
    assert not planes.audit(s, z)
    q["result"]["drc"][0]["box"] = [-800, -800, -780, -780]
    with pytest.raises(ValueError):
        ml.calculate(q)


def test_disallow_invented_fault_and_worsening() -> None:
    _, s = toy()
    z = personal_routing.plan(s)
    q = request(s, z, "width", z["wires"][-1]["box"])
    with pytest.raises(ValueError):
        ml.calculate(q)
    q["result"] = {"drc": [], "lvs": {"unbound_pins": [dict(side="S", pin="Select")]}}
    with pytest.raises(ValueError):
        ml.calculate(q)
    broken = deepcopy(z)
    with pytest.raises(Refused, match="regression"):
        planes.apply(s, broken, dict(target="via", old=z["vias"][0]["at"], new=None))
    assert broken == z and not planes.audit(s, z)


def test_unroutable_input_never_reaches_site(tmp_path: Path) -> None:
    grant, s = toy()
    s["schematic"]["devices"]["Switch0"]["kind"] = "capacitor"
    grant = grant.model_copy(update={"site_sha256": sha(s)})
    ex = Site(s)
    session = Campaign(tmp_path, grant, s, ex)
    session.submit(str(uuid4()), session.inspect()["target"], "apply")
    session.close()
    assert not ex.calls and session.inspect()["reason"] == "routing_non_mos"


@pytest.mark.parametrize("layer", ["Metal2", "Via"])
def test_real_reader_binds_flat_marker_to_registered_plane(layer: str) -> None:
    from test_layout_assura_reports import _SUM, _VIOLATION
    from test_personal_reports import _EDGE, _records

    from cadence_mcp_bridge.layout_engine import LayoutRejected

    site, g, oa = _records(_VIOLATION, _SUM, _EDGE)
    site.update(schematic={}, geometry=dict(scale=10, rule_pack="2" * 64))
    for row in site["reports"]["rule_layers"]:
        row["layer"] = layer
    with pytest.raises(LayoutRejected):
        personal_reports.parse(site, g, oa, "drc", 1)
    observed = (
        "LY06_VIA|id|Link|R0|0|6|-1|5|1|7"
        if layer == "Via"
        else "LY06_RECT|w|Metal2|drawing|-10|4|10|7"
    )
    for key in ("create-clean", "reopen-clean"):
        oa[key]["lines"].insert(-1, observed)
    report = personal_reports.parse(site, g, oa, "drc", 1)
    assert report["total"] == 1 and report["markers"][0]["layer"] == layer


def test_named_lvs_pin_only_routes_gap_without_fault_metadata() -> None:
    from test_layout_assura_reports import _PIN_CLS, _PIN_CSM, _PIN_OUTPUT
    from test_personal_reports import _records

    _, s = toy()
    z = personal_routing.plan(s)
    # Externally observed wire fragments on a port track. Both pass geometry checks.
    w = next(w for w in z["wires"] if w["layer"] == "Metal2" and w["net"] == "Select")
    short = deepcopy(w)
    short["box"][2] = 16
    short["id"] = "left"
    w["box"][0] = 28
    z["wires"].append(short)
    assert planes.audit(s, z) == ["open:Via:Select:0"]
    lvs = personal_reports.parse(
        *_records(_PIN_OUTPUT, _PIN_CSM, _PIN_CLS.replace(b"S DemoSense", b"S Select"), lvs=True),
        "lvs",
        1,
    )
    data = dict(
        layout=planes.inventory(z),
        schematic=planes.schematic(s),
        rules=planes.rules(s),
        result=dict(drc=[], lvs={"unbound_pins": lvs["unbound_pins"]}),
    )
    edit = ml.calculate(data)
    assert edit["target"] == "wire" and edit["new"]["layer"] == "Metal2"
    planes.apply(s, z, edit)
    assert not planes.audit(s, z)
    assert any(
        v["net"] == "Select" and v["box"][2] >= 28 and v["box"][0] <= 16
        for v in z["wires"]
        if v["layer"] == "Metal2"
    )


@pytest.mark.parametrize("inputs", [1, 2, 3, 4])
def test_parallel_pullups_series_pulldowns(inputs: int) -> None:
    _, site = toy(count=inputs * 2)
    src = site["schematic"]
    for idx in range(inputs):
        net = f"Gate{idx}" if idx else "Select"
        src["ports"][net] = "input"
        lower = src["devices"][f"Switch{2 * idx}"]["terminals"]
        upper = src["devices"][f"Switch{2 * idx + 1}"]["terminals"]
        lower["G"] = upper["G"] = net
        lower["D"] = "Result" if not idx else f"Joint{idx}"
        lower["S"] = "Return" if idx == inputs - 1 else f"Joint{idx + 1}"
    plan = personal_routing.plan(site)
    _assert_connected(site, plan)
    assert not planes.audit(site, plan)
    assert sum(w["layer"] == "Metal2" for w in plan["wires"]) == inputs * 2 + 2
    # Track assignment follows registered supply roles, not spelling.
    tracks = sorted((w["box"][1], w["net"]) for w in plan["wires"] if w["layer"] == "Metal2")
    assert tracks[0][1] == src["ground"] and tracks[-1][1] == src["power"]


def test_small_isolated_port_recovers_by_area_marker() -> None:
    _, s = toy()
    z = personal_routing.plan(s)
    track = next(w for w in z["wires"] if w["layer"] == "Metal2" and w["net"] == "Select")
    port = next(p for p in z["ports"] if p["name"] == "Select")
    track["box"][0] = 18
    assert any(f.startswith("area:") for f in planes.audit(s, z))
    edit = ml.calculate(request(s, z, "area", port["box"]))
    planes.apply(s, z, edit)
    assert not planes.audit(s, z)


def test_lvs_short_requires_matching_anchored_net() -> None:
    _, s = toy()
    z = personal_routing.plan(s)
    w = planes.single_control(s, z, "bb", "short_bridge")
    state = planes.state(s, w)
    (short,) = state.issues
    first = short.net.split("+")[0]
    q = dict(
        layout=planes.inventory(w),
        schematic=planes.schematic(s),
        rules=planes.rules(s),
        result=dict(drc=[], lvs=dict(unbound_pins=[dict(side="S", pin=first)])),
    )
    edit = ml.calculate(q)
    planes.apply(s, w, edit)
    _assert_connected(s, w)
    assert not planes.audit(s, w)


def test_factored_two_plane_controls_fixed_seed() -> None:
    _, s = toy(count=4)
    baseline = personal_routing.plan(s)
    for name in sorted(planes.SINGLE_CONTROLS):
        sample = planes.single_control(s, baseline, "1111", name)
        assert sample == planes.single_control(s, baseline, "1111", name)
        assert sample["devices"] == baseline["devices"]
        assert sample["ports"] == baseline["ports"]
    assert not planes.audit(s, baseline)
