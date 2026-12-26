"""Offline checks of generated OA programs and synthetic paired layout inventories."""

from copy import deepcopy
from typing import Any

import pytest
from test_personal_geometry import _guest
from test_personal_routing import synthetic_site

from cadence_mcp_bridge import personal_planes
from cadence_mcp_bridge.personal_oa import observe, render
from cadence_mcp_bridge.personal_registration import Data, Refused
from cadence_mcp_bridge.personal_routing import plan


@pytest.fixture(scope="module")
def pair() -> tuple[Data, Data]:
    site = synthetic_site()
    return site, plan(site)


def _implicit_return() -> Data:
    site = synthetic_site()
    src = site["schematic"]
    del src["ports"]["Return"]
    src["ground"] = "Return!"
    src["devices"]["Switch0"]["terminals"].update(B="Return!", S="Return!")
    return site


def test_global_ground_is_a_measured_label_without_a_new_terminal() -> None:
    site = _implicit_return()
    original = deepcopy(site)
    z = plan(site)
    assert personal_planes.audit(site, z) == []
    create, reopen, rows = render(site, z, 1)
    assert original == site
    assert b'dbCreateNet(cv "Return!")' not in create
    assert b"dbCreateLabel(" not in reopen
    assert create.count(b'"Return!"') == 1
    assert not any(r.startswith("LY06_PIN|") and "Return!" in r for r in rows)
    (label,) = [r for r in rows if r.startswith("LY06_LABEL|global_return|")]
    assert "|Metal2|label|Return!|" in label
    assert observe(site, _guest(rows)) == personal_planes.inventory(z)
    for replacement in ([], [label.replace("Return!", "Other!")], [label + "0"]):
        with pytest.raises(Refused):
            observe(site, _guest(sorted([r for r in rows if r != label] + replacement)))
    (rail,) = [w for w in z["wires"] if w["net"] == "Return!" and w["layer"] == "Metal2"]
    rail["box"][0] = int(label.split("|")[-2])
    with pytest.raises(Refused):
        render(site, z, 1)


@pytest.mark.parametrize(
    "value", ["Return", "Other!", "Return!!", 'Net")', "!Return", "a" * 64 + "!"]
)
def test_implicit_ground_refuses_aliases_and_unregistered_suffixes(value: str) -> None:
    site = _implicit_return()
    site["schematic"]["devices"]["Switch0"]["terminals"]["S"] = value
    with pytest.raises(Refused):
        plan(site)


def test_missing_local_return_port_is_still_rejected() -> None:
    site = synthetic_site()
    del site["schematic"]["ports"]["Return"]
    with pytest.raises(Refused, match="routing_port_nets"):
        plan(site)


@pytest.mark.parametrize("count", [1, 2, 8])
def test_two_layer_programs_and_measured_inventory(count: int) -> None:
    site = synthetic_site(count)
    z = plan(site)
    before = deepcopy((site, z))
    create, reopen, rows = render(site, z, 2)
    assert rows == sorted(set(rows))
    assert render(site, z, 2) == (create, reopen, rows)
    assert (site, z) == before
    target = site["targets"][1]
    for program in (create, reopen):
        assert program.isascii() and program.count(b"(") == program.count(b")")
        assert target["path"].encode() in program
        assert site["targets"][0]["library"].encode() not in program
        assert b"dbTransformBBox(shape~>bBox obj~>transform)" in program
        assert b"!header~>overrideParams" in program
        assert b"pgBounds(via~>bBox units)" in program
        assert b"equal(value caddr(spec))" in program
    assert create.index(b'error("existing view")') < create.index(b"techBindTechFile(")
    assert create.count(b"dbSave(") == 1
    assert create.count(b"dbCreateParamInst(") == count
    assert create.count(b"dbCreateLabel(") == create.count(b"dbCreatePin(") == len(z["ports"])
    assert b'techFindViaDefByName(file "Link")' in create
    assert create.count(b"dbCreateVia(cv viaDef ") == len(z["vias"]) > 0
    assert create.count(b'"R0" nil)') == len(z["vias"])
    assert b'"maskLayout" "r"' in reopen
    for mutation in (b"dbCreate", b"dbSave", b"dbReplaceProp", b"techBind", b'"a"'):
        assert mutation not in reopen
    for name, at in z["devices"].items():
        dev = site["schematic"]["devices"][name]
        orient = dev["orient"]
        assert f'"{orient}" 1 list('.encode() in create
        x, y = at
        a, b, c, d = dev["pins"]["D"]
        if orient == "MY":
            a, c = -c, -a
        assert f"LY06_TERM|{name}|D|{x + a}|{y + b}|{x + c}|{y + d}" in rows
        assert f"LY06_CDF|{name}|contact|separate" in rows
        assert f"LY06_CDF|{name}|factor|2000000000000" in rows
        assert f"LY06_CDF|{name}|channel|125000000000" in rows
    via = site["geometry"]["rules"]["via"]
    radius = via["cut"] // 2 + via["enclosure"]
    for item in z["vias"]:
        x, y = item["at"]
        assert (
            f"LY06_VIA|{item['id']}|Link|R0|{x}|{y}|"
            f"{x - radius}|{y - radius}|{x + radius}|{y + radius}"
        ) in rows
    physical = observe(site, _guest(rows))
    assert physical == {
        "wires": sorted(
            [{"layer": w["layer"], "box": w["box"]} for w in z["wires"]],
            key=lambda w: (w["layer"], w["box"]),
        ),
        "vias": sorted(v["at"] for v in z["vias"]),
        "device_contacts": z["absolute_pins"],
        "ports": {p["name"]: {"layer": "Metal2", "box": p["box"]} for p in z["ports"]},
    }


def test_damaged_metal_stays_observable_without_plan_substitution(pair: tuple[Data, Data]) -> None:
    site, z = pair
    damaged = deepcopy(z)
    damaged["wires"] = [w for w in z["wires"] if w["layer"] == "Metal2"]
    _, _, rows = render(site, damaged, 1)
    measured = observe(site, _guest(rows))
    assert all(w["layer"] == "Metal2" for w in measured["wires"])
    assert len(measured["vias"]) == len(z["vias"])
    assert measured["device_contacts"] == z["absolute_pins"]


def test_no_via_control_does_not_invent_contacts(pair: tuple[Data, Data]) -> None:
    site, z = deepcopy(pair)
    z["vias"] = []
    create, _, rows = render(site, z, 1)
    assert b"techFindViaDefByName(" not in create and b"dbCreateVia(" not in create
    assert not any(row.startswith("LY06_VIA|") for row in rows)
    assert observe(site, _guest(rows))["vias"] == []


def test_reopen_checks_parameter_sets_by_instance(pair: tuple[Data, Data]) -> None:
    site, z = deepcopy(pair)
    site["schematic"]["devices"]["Switch1"]["parameters"].append(
        {"name": "localFlag", "kind": "string", "value": "enabled"}
    )
    create, reopen, rows = render(site, z, 1)
    literal = b'list("localFlag" "string" "enabled")'
    assert create.count(literal) == 2 and reopen.count(literal) == 1
    assert b"assoc(obj~>name devices)" in reopen
    assert "LY06_CDF|Switch1|localFlag|enabled" in rows
    assert observe(site, _guest(rows))["device_contacts"] == z["absolute_pins"]
    swapped = [r.replace("Switch1|localFlag", "Switch0|localFlag") for r in rows]
    with pytest.raises(Refused, match="^personal_oa_observation$"):
        observe(site, _guest(swapped))


@pytest.mark.parametrize("rev", [0, -1, 9, True, 1.0, "1"])
def test_refuse_unbound_revision(pair: tuple[Data, Data], rev: Any) -> None:
    with pytest.raises(Refused, match="^personal_oa_render$"):
        render(*pair, rev)


@pytest.mark.parametrize(
    "change",
    [
        "cell",
        "master",
        "via",
        "parameter",
        "duplicate",
        "source",
        "nested",
        "escape",
        "scale",
        "rule_pack",
        "orientation",
        "label",
        "wire",
        "pin",
        "via_tag",
    ],
)
def test_refuse_unsafe_program_inputs(pair: tuple[Data, Data], change: str) -> None:
    site, z = deepcopy(pair)
    first, second = site["targets"][:2]
    device = site["schematic"]["devices"]["Switch0"]
    token = 'x") exit(1) ("'
    match change:
        case "cell":
            site["cell"] = token
        case "master":
            device["master"] = token
        case "via":
            site["geometry"]["via_name"] = token
        case "parameter":
            device["parameters"][-1]["value"] = token
        case "duplicate":
            site["targets"][1] = first
        case "source":
            site["reports"] = {"schematic_library": first["library"]}
        case "nested":
            second["path"] = first["path"] + "/" + second["library"]
        case "escape":
            first["path"] = "/../" + first["library"]
        case "scale":
            site["geometry"]["scale"] = 3
        case "rule_pack":
            z["rule_pack"] = "a" * 64
        case "orientation":
            z["orient"]["Switch0"] = "MY"
        case "label":
            z["ports"][0]["name"] = token
        case "wire":
            z["wires"][0]["layer"] = token
        case "pin":
            z["absolute_pins"]["Switch0"]["G"][0] += 1
        case "via_tag":
            z["vias"][0]["id"] = "label_" + z["ports"][0]["id"]
    with pytest.raises(Refused, match="^personal_oa_render$"):
        render(site, z, 1)


@pytest.mark.parametrize(
    ("kind", "index", "replacement"),
    [
        ("INSTANCE", 2, "UnknownKit"),
        ("INSTANCE", 3, "WrongMaster"),
        ("INSTANCE", 4, "MX"),
        ("INSTANCE", 5, "+1"),
        ("INSTANCE", 9, "12345"),
        ("TERM", 2, "Gate"),
        ("TERM", 4, "-1"),
        ("CDF", 3, "changed"),
        ("VIA", 2, "Other"),
        ("VIA", 3, "MY"),
        ("VIA", 4, "1"),
        ("VIA", 8, "12345"),
        ("RECT", 2, "Metal3"),
        ("RECT", 3, "marker"),
        ("RECT", 4, "00"),
        ("RECT", 4, str(2**31)),
        ("PIN", 3, "Other"),
        ("PIN", 4, "none"),
        ("LABEL", 2, "Metal1"),
        ("LABEL", 4, "Unknown"),
        ("LABEL", 5, "-1"),
    ],
)
def test_both_frames_cannot_confirm_malformed_object(
    pair: tuple[Data, Data], kind: str, index: int, replacement: str
) -> None:
    site, z = pair
    rows = render(site, z, 1)[2]
    i = next(i for i, r in enumerate(rows) if r.startswith(f"LY06_{kind}|"))
    fields = rows[i].split("|")
    fields[index] = replacement
    rows[i] = "|".join(fields)
    with pytest.raises(Refused, match="^personal_oa_observation$"):
        observe(site, _guest(rows))


@pytest.mark.parametrize(
    "issue",
    [
        "previous_preserved",
        "separate_reopen",
        "stable",
        "state",
        "errors",
        "missing",
        "extra",
        "duplicate",
        "duplicated_via",
        "bad_frame",
        "changed_rect",
        "repeated_wire",
        "incomplete",
        "length",
    ],
)
def test_refuse_untrusted_or_partial_frames(pair: tuple[Data, Data], issue: str) -> None:
    site, z = pair
    rows = render(site, z, 1)[2]
    guest = _guest(rows)
    stage = guest["reopen-clean"]
    match issue:
        case "errors":
            stage["errors"] = ["unexpected"]
        case "missing":
            guest = _guest(rows[1:])
        case "extra":
            guest = _guest(rows + ["LY06_SHAPE|unknown"])
        case "duplicate":
            guest = _guest(rows + rows[:1])
        case "duplicated_via" | "repeated_wire":
            prefix = "LY06_VIA|" if issue == "duplicated_via" else "LY06_RECT|wire"
            obj = next(line for line in rows if line.startswith(prefix)).split("|")
            obj[1] = "other"
            guest = _guest(rows + ["|".join(obj)])
        case "bad_frame":
            stage["lines"].pop()
        case "changed_rect":
            stage["lines"] = [s.replace("|wire1|", "|other|") for s in stage["lines"]]
        case "incomplete":
            guest["create-clean"]["complete"] = 1
        case "length":
            guest = _guest(rows + ["X" * 513])
        case _:
            guest[issue] = False
    with pytest.raises(Refused, match="^personal_oa_observation$"):
        observe(site, guest)
