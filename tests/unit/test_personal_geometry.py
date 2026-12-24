"""Synthetic asymmetric switch, without any installed libraries or design files."""

from copy import deepcopy
from typing import Any

import pytest

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_geometry import audit, observe, plan, render

type Data = dict[str, Any]


def synthetic_site() -> Data:
    roles = {
        "lower": "Low",
        "upper": "High",
        "signals": ["West", "East"],
        "controls": ["LowCtl", "HighCtl"],
        "ground": "Return",
        "power": "Supply",
        "first": "F",
        "second": "R",
        "gate": "Ctl",
        "body": "Tap",
    }
    devices = {}
    for name in ("Low", "High"):
        well = name + "Basin"
        devices[name] = {
            "master": name + "Switch",
            "well": well,
            "bounds": [-27, -15, 15, 25],
            "pins": {
                well: [-26, -13, 14, 24],
                "F": [8, 0, 12, 8],
                "R": [-12, 0, -8, 8],
                "Ctl": [-2, -12, 2, -8] if name == "Low" else [-2, 16, 2, 20],
                "Tap": [-24, 0, -20, 8],
            },
            "parameters": [
                {"name": "side", "kind": "string", "value": "split"},
                {"name": "pitch", "kind": "float", "value": "0.25"},
                {"name": "segments", "kind": "int", "value": 2},
            ],
        }
    geometry = {
        "devices": devices,
        "layer": "ToyWire",
        "roles": roles,
        "technology": "Fictional",
        "technology_path": "/fixtures/tech/Fictional",
        "scale": 100,
        "grid": 1,
        "detached_parameter": "side",
        "detached_value": "split",
        "ids": {
            "wires": [f"shape_{i}" for i in range(8)],
            "ports": [f"port_{i}" for i in range(6)],
        },
        "terminals": {
            "Low": {"F": "West", "R": "East", "Ctl": "LowCtl", "Tap": "Return"},
            "High": {"F": "East", "R": "West", "Ctl": "HighCtl", "Tap": "Supply"},
        },
        "ports": {
            "LowCtl": "input",
            "HighCtl": "input",
            "West": "inputOutput",
            "East": "inputOutput",
            "Return": "inputOutput",
            "Supply": "inputOutput",
        },
        "rules": {
            "width": 4,
            "gap": 3,
            "grid": 1,
            "area": 48,
            "well_width": 8,
            "conditional_width": 8,
            "conditional_length": 9,
            "conditional_space": 6,
        },
        "preview_sha256": "d" * 64,
        "rule_pack": "e" * 64,
    }
    return {
        "cell": "Example",
        "geometry": geometry,
        "targets": [
            {"library": "TrialOne", "path": "/fixtures/new/TrialOne"},
            {"library": "TrialTwo", "path": "/fixtures/new/TrialTwo"},
            *[{"library": f"Trial{i}", "path": f"/fixtures/new/Trial{i}"} for i in range(3, 9)],
        ],
    }


@pytest.fixture
def site() -> Data:
    return synthetic_site()


def _guest(rows: list[str]) -> Data:
    def stage(values: list[str]) -> Data:
        return {"complete": True, "errors": [], "lines": ["LY06_BEGIN|1", *values, "LY06_END|1"]}

    return {
        "state": "complete",
        "stable": True,
        "previous_preserved": True,
        "separate_reopen": True,
        "create-clean": stage(rows),
        "reopen-clean": stage(rows[::-1]),
    }


def _wire(z: Data, name: str) -> list[int]:
    return list(next(item["box"] for item in z["wires"] if item["net"] == name))


def test_measured_terminals_drive_mirrored_shortest_plan(site: Data) -> None:
    before = deepcopy(site)
    z = plan(site)
    assert z["orient"] == {"Low": "R0", "High": "MY"}
    assert z["devices"] == {"Low": [39, 49], "High": [39, 67]}
    assert z["absolute_pins"]["High"]["R"] == [47, 67, 51, 75]
    assert _wire(z, "West") == [47, 56, 51, 68]
    assert _wire(z, "East") == [27, 56, 31, 68]
    assert z["current_capacity"] == "UNVERIFIED" and z["vias"] == []
    assert z["ports"][2] == {
        "id": "port_2",
        "wire": "shape_4",
        "at": [49, 62],
        "name": "West",
        "direction": "inputOutput",
    }
    assert audit(site, z) == []
    assert plan(site) == z and site == before
    site["geometry"]["rules"]["area"] = 56
    updated = _wire(plan(site), "West")
    assert updated[3] - updated[1] == 14


def test_fixed_creation_and_independent_readback(site: Data) -> None:
    z = plan(site)
    create, reopen, rows = render(site, z, 2)
    assert create.count(b"dbSave(") == create.count(b"techBindTechFile(") == 1
    assert create.count(b"dbCreateParamInst(") == 2
    assert create.count(b"dbCreatePin(") == create.count(b"dbCreateLabel(") == 6
    assert create.index(b"when(ddGetObj(") < create.index(b"techBindTechFile(")
    assert b'"High" list(0.39 0.67) "MY"' in create
    assert b'list("pitch" "float" 0.25)' in create
    assert b'list("segments" "int" 2)' in create
    assert b'"maskLayout" "r"' in reopen and b'cv~>mode=="r"' in reopen
    for token in (b"dbSave(", b"dbCreate", b"dbReplace", b"techBind", b'"a"'):
        assert token not in reopen
    for body in (create, reopen):
        assert body.isascii() and b'"/fixtures/new/TrialTwo"' in body and b"TrialOne" not in body
        assert body.count(b"LY06_BEGIN|1") == body.count(b"LY06_END|1") == 1
        assert b"dbTransformBBox(" in body and b"dbFindProp(" in body
    assert rows == sorted(set(rows))
    assert "LY06_TERM|High|R|47|67|51|75" in rows
    assert "LY06_CDF|High|pitch|250000000000" in rows
    assert "LY06_PIN|port_2|West|West|inputOutput" in rows
    assert "LY06_LABEL|label_port_2|ToyWire|label|West|49|62" in rows
    assert "LY06_RECT|port_2|ToyWire|pin|47|60|51|64" in rows
    assert render(site, z, 1)[2] == rows
    actual = observe(site, _guest(rows))
    assert actual == {
        "layer": "ToyWire",
        "conductors": sorted(w["box"] for w in z["wires"]),
        "device_contacts": {
            k: {t: v for t, v in p.items() if t in z["terminals"][k]}
            for k, p in z["absolute_pins"].items()
        },
        "ports": {
            p["name"]: [p["at"][0] - 2, p["at"][1] - 2, p["at"][0] + 2, p["at"][1] + 2]
            for p in z["ports"]
        },
    }


@pytest.mark.parametrize("revision", [0, 9, -1, True, 1.0, "1"])
def test_revision_requires_one_registered_integer(site: Data, revision: Any) -> None:
    with pytest.raises(LayoutRejected):
        render(site, plan(site), revision)


@pytest.mark.parametrize(
    "bad_path",
    [
        "../TrialOne",
        "/fixtures/../TrialOne",
        "/other",
        '/test") error("bad/TrialOne',
        "/fixtures//TrialOne",
    ],
)
def test_registered_target_never_accepts_script_or_relative_path(site: Data, bad_path: str) -> None:
    site["targets"][0]["path"] = bad_path
    with pytest.raises(LayoutRejected):
        render(site, plan(site), 1)


@pytest.mark.parametrize(
    "change",
    [
        "device",
        "orientation",
        "layer",
        "grid",
        "source",
        "well",
        "pin",
        "tag",
        "via",
        "terminal",
        "capacity",
        "parameter",
    ],
)
def test_render_protects_measured_geometry_and_roles(site: Data, change: str) -> None:
    z = plan(site)
    match change:
        case "device":
            z["devices"]["Low"][1] += 1
        case "orientation":
            z["orient"]["High"] = "R0"
        case "layer":
            z["wires"][1]["layer"] = "Other"
        case "grid":
            z["grid"] = True
        case "source":
            z["preview_sha256"] = "c" * 64
        case "well":
            z["absolute_pins"]["Low"]["LowBasin"][1] -= 1
        case "pin":
            z["ports"][0]["at"][0] = 0
        case "tag":
            z["wires"][4]["id"] = 'untrusted")'
        case "via":
            z["vias"].append({})
        case "terminal":
            z["terminals"]["Low"]["Tap"] = "West"
        case "capacity":
            z["current_capacity"] = "VERIFIED"
        case "parameter":
            z["expected_parameters"]["Low"]["segments"] = 3
    assert audit(site, z) == ["invalid_geometry_or_registration"]
    with pytest.raises(LayoutRejected):
        render(site, z, 1)


@pytest.mark.parametrize(
    "change", ["duplicate", "body", "param", "term", "program", "path", "role", "box"]
)
def test_registration_is_data_only_and_typed(site: Data, change: str) -> None:
    g = site["geometry"]
    device = g["devices"]["Low"]
    match change:
        case "duplicate":
            g["ids"]["wires"][4] = "shape_5"
        case "body":
            device["parameters"][0]["value"] = "unverified"
        case "param":
            device["parameters"][1]["value"] = "0.1) exit(1)"
        case "term":
            g["terminals"]["High"]["F"] = "West"
        case "program":
            g["template"] = "arbitrary text"
        case "path":
            g["technology_path"] = "/other/wrong"
        case "role":
            g["roles"]["first"] = g["roles"]["second"]
        case "box":
            device["pins"]["Tap"][0] = True
    with pytest.raises(LayoutRejected):
        plan(site)


def test_observation_retains_a_deliberately_open_signal(site: Data) -> None:
    z = plan(site)
    z["wires"][4]["box"][3] -= 2
    failures = audit(site, z)
    assert {
        "connected:West",
        "min_area:shape_4",
        "terminal_overlap:West",
        "straight_min_length:West",
    } <= set(failures)
    obs = observe(site, _guest(render(site, z, 1)[2]))
    assert z["wires"][4]["box"] in obs["conductors"]
    assert _wire(plan(site), "West") not in obs["conductors"]


def test_physical_spacing_and_outward_controls(site: Data) -> None:
    z = plan(site)
    z["wires"][6]["box"][2:] = [50, 60]
    findings = audit(site, z)
    assert "outside_signal_channel:LowCtl" in findings
    assert any(f.startswith("control_signal_intersection:") for f in findings)
    assert any(f.startswith("min_spacing:") for f in findings)
    g = site["geometry"]
    g["rules"].update(conditional_width=3, conditional_length=1, conditional_space=10)
    assert any(f.startswith("conditional_spacing:") for f in audit(site, plan(site)))
    g["devices"]["Low"]["pins"]["LowBasin"][0] = -22
    assert "body_in_well:Low" in audit(site, plan(site))


@pytest.mark.parametrize("key", ["state", "stable", "previous_preserved", "separate_reopen"])
def test_refuse_unfinished_or_shared_readback(site: Data, key: str) -> None:
    guest = _guest(render(site, plan(site), 1)[2])
    guest[key] = False
    with pytest.raises(LayoutRejected):
        observe(site, guest)


@pytest.mark.parametrize("change", ["begin", "end", "duplicate", "only_one", "partial", "errors"])
def test_reject_corrupt_frames(site: Data, change: str) -> None:
    guest = _guest(render(site, plan(site), 1)[2])
    stage = guest["reopen-clean"]
    rows = stage["lines"]
    match change:
        case "begin":
            rows[0] = "LY06_BEGIN|0"
        case "end":
            rows.pop()
        case "duplicate":
            rows.insert(1, rows[1])
        case "only_one":
            rows.pop(1)
        case "partial":
            stage["complete"] = False
        case "errors":
            stage["errors"] = ["reopen"]
    with pytest.raises(LayoutRejected):
        observe(site, guest)


@pytest.mark.parametrize(
    "part,replacement",
    [
        ("|HighSwitch|MY|", "|HighSwitch|R0|"),
        ("|pitch|250000000000", "|pitch|260000000000"),
        ("TERM|High|R|47|", "TERM|High|R|46|"),
        ("PIN|port_2|West|West", "PIN|port_2|West|East"),
        ("label|West|49|62", "label|West|48|62"),
        ("pin|47|60|51|64", "pin|47|60|51|63"),
        ("|ToyWire|drawing", "|Unknown|drawing"),
        ("LY06_RECT", "LY06_UNKNOWN"),
    ],
)
def test_equal_but_untrusted_observations_are_rejected(
    site: Data, part: str, replacement: str
) -> None:
    rows = render(site, plan(site), 1)[2]
    changed = [s.replace(part, replacement) for s in rows]
    assert changed != rows
    with pytest.raises(LayoutRejected):
        observe(site, _guest(changed))
