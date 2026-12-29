"""Synthetic wells, measured body windows and grouped child reports."""

import json
from copy import deepcopy

import pytest
from test_layout_assura_reports import _VIOLATION
from test_personal_bulk import _site, _txt
from test_personal_geometry import _guest

from cadence_mcp_bridge import (
    layout_assura_reports,
    personal_oa,
    personal_planes,
    personal_reports,
    personal_routing,
)
from cadence_mcp_bridge.personal_bindings import bindings
from cadence_mcp_bridge.personal_registration import Data, Refused


def _wells() -> Data:
    s = _site()
    s["geometry"]["rules"]["bulk_areas"]["DemoBody"] = 72
    s["geometry"]["rules"]["well_widths"] = {"ToyTub": 25}
    for k in ("Switch0", "Switch2"):
        s["schematic"]["devices"][k]["well"] = dict(
            layer="ToyTub", box=[-10, 0, 30, 21], window=[-10, -4, 32, 22]
        )
    s["schematic"]["devices"]["Switch2"]["orient"] = "MY"
    s["rule_bindings"].append(dict(name="TOY.CAP", kind="width", layer="ToyTub"))
    s["reports"].update(
        drc_rows=2,
        rule_layers=[
            dict(row=1, rule_id="TOY.EDGE", layer="DemoBody"),
            dict(row=2, rule_id="TOY.CAP", layer="ToyTub"),
        ],
    )
    s["rule_bindings"][0]["name"] = "TOY.EDGE"
    return s


def test_well_reopen_and_device_invariance() -> None:
    site = _wells()
    before = deepcopy(site)
    layout = personal_routing.plan(site)
    create, reopen, rows = personal_oa.render(site, layout, 1)
    assert site == before
    assert bindings(site)[("TOY.CAP", "ToyTub")] == "width"
    assert create.count(b'list("ToyTub" "drawing")') == 2
    assert b"dbCreateRect" not in reopen
    assert personal_oa.observe(site, _guest(rows)) == personal_planes.inventory(layout)
    for item in personal_routing.bulk_contacts(site)[2:]:
        a, b, c, d = item["box"]
        left, bottom, right, top = item["original"]
        assert a == left and c == right and b < bottom < top <= d and d - b == 25
    with pytest.raises(Refused):
        personal_oa.observe(site, _guest([r for r in rows if not r.startswith("LY06_RECT|bulk4|")]))
    site["geometry"]["rules"]["well_widths"]["ToyTub"] = 19
    assert b"ToyTub" not in personal_oa.render(site, layout, 1)[0]


@pytest.mark.parametrize(
    "fault",
    ["metal", "overlap", "missing", "body", "misaligned", "small", "bounds", "width", "binding"],
)
def test_well_fails_closed(fault: str) -> None:
    s = _wells()
    rules = s["geometry"]["rules"]
    device = s["schematic"]["devices"]["Switch0"]
    well = device["well"]
    if fault in ("metal", "overlap"):
        name = "Metal2" if fault == "metal" else "DemoBody"
        rules["well_widths"] = {name: 25}
        for dev in s["schematic"]["devices"].values():
            if "well" in dev:
                dev["well"]["layer"] = name
    elif fault == "missing":
        del rules["well_widths"]
    elif fault == "body":
        del device["bulk"]
    elif fault == "misaligned":
        well["box"][1] = 3.5
    elif fault == "small":
        well["window"][1] = -1
    elif fault == "bounds":
        well["window"][2] = 33
    elif fault == "width":
        rules["well_widths"]["ToyTub"] = False
    else:
        s["rule_bindings"][1]["kind"] = "area"
    with pytest.raises(Refused):
        personal_routing.validate_site(s)
        bindings(s)


def test_grouped_report_requires_all_transforms_and_counts() -> None:
    site = _wells()
    cfg = personal_reports._Site.model_validate_json(json.dumps(site["reports"]))
    plan = personal_routing.plan(site)
    _, _, lines = personal_oa.render(site, plan, 1)
    bodies = personal_routing.bulk_contacts(site)
    output = (
        _VIOLATION.decode()
        .replace("DemoCanvas", "Trial01")
        .replace("PlaceholderTop", "Example")
        .replace("clearance 1 1", "clearance 0 0")
        .replace("check 0 0", "check 2 1")
        .replace("errors: 1 1", "errors: 2 1")
    ).splitlines()
    errors = [
        "Rule No. 2 : TOY.CAP: fictional check",
        "Real Error Count : 1; Flat Error Count : 2",
        'Cell Name : LowDevice layout Fictional contact="separate" contact="separate"',
        "Cell Errors Real Errors Cell Placements Environments",
        "1 1 2 1",
        "[redacted]",
        "1 2 " + _txt(bodies[3]["original"]),
        "Shape Environments Status & Error Marker",
        "1 X1 Y1 X2 Y2",
        "1 X -0.10 0 0.30 0.21",
    ]

    def read(text: list[str], details: list[str], rows: list[str]) -> list[Data]:
        return personal_reports._markers(
            cfg,
            "Trial01",
            [r.split("|") for r in rows],
            text,
            details,
            multilayer=True,
            contacts=bodies,
        )

    markers = read(output, errors, lines)
    assert len(markers) == 2
    assert {m["instance"] for m in markers} == {"Switch0", "Switch2"}
    assert sorted(m["box"] for m in markers) == sorted(b["original"] for b in bodies[2:])
    personal_planes.related(dict(markers=markers), plan, site)
    with pytest.raises(ValueError):
        layout_assura_reports._count_rows(
            "Trial01", "Example", 2, cfg.rule_layers, output, repeated=True
        )
    for index, value in [
        (1, "Real Error Count : 1; Flat Error Count : 1"),
        (2, "Cell Name : Example layout Trial01"),
        (4, "1 1 2 2"),
        (6, "1 2 0 0 1 1"),
        (9, "1 X -0.09 0 0.30 0.21"),
    ]:
        changed = errors.copy()
        changed[index] = value
        with pytest.raises(ValueError):
            read(output, changed, lines)
    for old, new in [
        ("errors: 2 1", "errors: 2 2"),
        ("check 2 1", "check 3 1"),
        ("2 1", "9 1"),
        ("2 1", "2 0"),
    ]:
        with pytest.raises(ValueError):
            read([s.replace(old, new) for s in output], errors, lines)
    for key in ("LY06_CDF|Switch0", "LY06_INSTANCE|Switch2", "LY06_TERM|Switch2|B"):
        with pytest.raises(ValueError):
            read(output, errors, [row for row in lines if not row.startswith(key)])
