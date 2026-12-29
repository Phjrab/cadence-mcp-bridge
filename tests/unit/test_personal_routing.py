"""Synthetic measured contacts and reviewed rules for a fictional two-layer kit."""

from copy import deepcopy

import pytest

from cadence_mcp_bridge.personal_registration import Data, Refused
from cadence_mcp_bridge.personal_routing import plan, validate


def synthetic_site(count: int = 2) -> Data:
    """Return a fresh registration. No precomputed placement or routing is supplied."""
    devices: Data = {}
    for i in range(count):
        upper = bool(i % 2)
        rail = "Supply" if upper else "Return"
        devices[f"Switch{i}"] = {
            "kind": "pmos" if upper else "nmos",
            "master": "HighDevice" if upper else "LowDevice",
            "parameters": [
                {"name": "factor", "kind": "int", "value": 2},
                {"name": "channel", "kind": "float", "value": "0.125"},
                {"name": "contact", "kind": "string", "value": "separate"},
            ],
            "bounds": [-10, -4, 32, 22],
            "orient": "MY" if upper else "R0",
            "pins": {
                "D": [4, 10, 8, 18],
                "G": [14, 0, 18, 4],
                "S": [24, 10, 28, 18],
                "B": [-6, 10, -2, 18],
            },
            "terminals": {
                "D": "Result",
                "G": "Select",
                "S": "Supply" if count == 1 else rail,
                "B": rail,
            },
        }
    schematic = {
        "source_sha256": "d" * 64,
        "devices": devices,
        "power": "Supply",
        "ground": "Return",
        "ports": {
            "Select": "input",
            "Result": "output",
            "Supply": "inputOutput",
            "Return": "inputOutput",
        },
    }
    geometry = {
        "scale": 100,
        "technology": "Fictional",
        "technology_path": "/fixtures/kit/Fictional",
        "via_name": "Link",
        "rule_pack": "e" * 64,
        "rules": {
            "grid": 1,
            "device_gap": 10,
            "Metal1": {"width": 4, "gap": 4, "area": 48},
            "Metal2": {"width": 6, "gap": 4, "area": 72},
            "via": {"cut": 4, "gap": 6, "enclosure": 2},
        },
    }
    return {
        "cell": "Example",
        "targets": [
            {"library": f"Trial{i:02}", "path": f"/fixtures/new/Trial{i:02}"} for i in range(1, 9)
        ],
        "source_sha256": schematic["source_sha256"],
        "geometry": geometry,
        "schematic": schematic,
    }


def _contains(a: list[int], b: list[int]) -> bool:
    return all(a[i] <= b[i] < b[i + 2] <= a[i + 2] for i in range(2))


def _assert_connected(site: Data, z: Data) -> None:
    # Reconstruct components from metal overlap and actual via enclosures.
    # Net annotations never create a connection.
    sch = site["schematic"]
    rules = site["geometry"]["rules"]
    contacts = [
        ("Metal1", sch["devices"][name]["terminals"][key], box)
        for name, pins in z["absolute_pins"].items()
        for key, box in pins.items()
    ]
    ports = [(p["layer"], p["name"], p["box"]) for p in z["ports"]]
    metal = [(w["layer"], w["net"], w["box"]) for w in z["wires"]]
    shapes = metal + ports + contacts
    groups = list(range(len(shapes)))
    close_pairs = []

    def link(i: int, j: int) -> None:
        source, dest = groups[i], groups[j]
        assert shapes[i][1] == shapes[j][1]
        for k in range(len(groups)):
            if groups[k] == source:
                groups[k] = dest

    for i, (layer, _, a) in enumerate(shapes):
        if i < len(metal):
            assert min(a[2] - a[0], a[3] - a[1]) >= rules[layer]["width"]
        for j, (other, _, b) in enumerate(shapes[:i]):
            if other != layer:
                continue
            dx, dy = (max(a[k] - b[k + 2], b[k] - a[k + 2]) for k in (0, 1))
            if max(dx, dy) <= 0 and min(dx, dy) < 0:
                link(i, j)
            elif max(0, dx) ** 2 + max(0, dy) ** 2 < rules[layer]["gap"] ** 2:
                close_pairs.append((i, j))

    assert all(groups[i] == groups[j] for i, j in close_pairs)
    via = rules["via"]
    pad = via["cut"] // 2 + via["enclosure"]
    for idx, item in enumerate(z["vias"]):
        x, y = item["at"]
        box = [x - pad, y - pad, x + pad, y + pad]
        found = {layer: i for i, (layer, _, rect) in enumerate(metal) if _contains(rect, box)}
        assert set(found) == {"Metal1", "Metal2"}
        assert item["net"] == shapes[found["Metal1"]][1]
        link(found["Metal1"], found["Metal2"])
        for earlier in z["vias"][:idx]:
            assert abs(earlier["at"][0] - x) >= via["cut"] + via["gap"]
    assert len(set(groups)) == len({n for _, n, _ in contacts})
    assert len(ports) == len(sch["ports"])
    assert all(
        any(level == layer and n == net and _contains(b, box) for level, n, b in metal)
        for layer, net, box in ports
    )


@pytest.mark.parametrize("count", range(1, 9))
def test_each_registered_size_has_real_connected_geometry(count: int) -> None:
    site = synthetic_site(count)
    before = deepcopy(site)
    z = plan(site)
    assert site == before and z["current_capacity"] == "UNVERIFIED"
    assert len(z["vias"]) == 4 * count
    validate(site, z)
    _assert_connected(site, z)
    schematic = site["schematic"]
    schematic["devices"] = dict(reversed(schematic["devices"].items()))
    schematic["ports"] = dict(reversed(schematic["ports"].items()))
    assert plan(site) == z


def test_collinear_terminals_escape_on_distinct_columns() -> None:
    site = synthetic_site(1)
    dev = site["schematic"]["devices"]["Switch0"]
    dev["bounds"] = [-5, -5, 14, 50]
    dev["pins"] = {term: [0, i * 12, 4, i * 12 + 4] for i, term in enumerate("DGSB")}
    z = plan(site)
    assert len({v["at"][0] for v in z["vias"]}) == 4
    assert any(w["box"][2] - w["box"][0] > 4 for w in z["wires"] if w["layer"] == "Metal1")
    _assert_connected(site, z)


def test_mirror_and_internal_net_have_no_fabricated_ports() -> None:
    site = synthetic_site(4)
    sch = site["schematic"]
    sch["devices"]["Switch1"]["terminals"]["D"] = "Hidden"
    sch["devices"]["Switch3"]["terminals"]["G"] = "Hidden"
    z = plan(site)
    x, y = z["devices"]["Switch1"]
    assert z["absolute_pins"]["Switch1"]["D"] == [x - 8, y + 10, x - 4, y + 18]
    assert "Hidden" not in {p["name"] for p in z["ports"]}
    assert sum(w["layer"] == "Metal2" and w["net"] == "Hidden" for w in z["wires"]) == 1
    _assert_connected(site, z)


def test_even_grid_narrow_lower_metals_and_wide_via_gap() -> None:
    site = synthetic_site(3)
    rules = site["geometry"]["rules"]
    rules.update(grid=2, device_gap=271)
    rules["via"].update(cut=8, gap=22)
    rules["Metal2"].update(area=911, width=5)
    z = plan(site)
    _assert_connected(site, z)
    assert all(c % 2 == 0 for w in z["wires"] for c in w["box"])
    assert all(
        (w["box"][2] - w["box"][0]) * (w["box"][3] - w["box"][1]) >= 911
        for w in z["wires"]
        if w["layer"] == "Metal2"
    )


@pytest.mark.parametrize(
    "case",
    [
        "no_devices",
        "too_many",
        "missing_body",
        "unknown_term",
        "short",
        "outside",
        "orientation",
        "hash",
        "power",
        "unbound",
        "cut",
        "bound",
        "parameter",
        "grid",
        "payload",
        "mask",
        "overflow",
    ],
)
def test_refuse_unsupported_registration_and_impossible_geometry(case: str) -> None:
    site = synthetic_site()
    sch = site["schematic"]
    dev = sch["devices"]["Switch0"]
    rules = site["geometry"]["rules"]
    match case:
        case "no_devices":
            sch["devices"].clear()
        case "too_many":
            site = synthetic_site(9)
        case "missing_body":
            dev["pins"].pop("B")
        case "unknown_term":
            dev["terminals"]["T"] = dev["terminals"].pop("G")
        case "short":
            dev["pins"]["S"] = dev["pins"]["D"]
        case "outside":
            dev["pins"]["G"][0] = -30
        case "orientation":
            dev["orient"] = "R90"
        case "hash":
            site["source_sha256"] = "a" * 64
        case "power":
            sch["power"] = sch["ground"]
        case "unbound":
            sch["ports"]["Undriven"] = "input"
        case "cut":
            rules["via"]["cut"] = 3
        case "bound":
            dev["bounds"][0] = False
        case "parameter":
            dev["parameters"][0]["value"] = "1) exit(0)"
        case "grid":
            dev["pins"]["S"][0] += 1
            rules["grid"] = 2
        case "payload":
            dev["program"] = "untrusted"
        case "mask":
            site["geometry"]["via_name"] = '")'
        case "overflow":
            rules["device_gap"] = 2**31 - 1
    with pytest.raises(Refused):
        plan(site)


@pytest.mark.parametrize(
    "case",
    [
        "hash",
        "orient",
        "position",
        "contact",
        "port",
        "direction",
        "pin",
        "net",
        "layer",
        "id",
        "alias",
        "shape",
        "unreviewed",
        "capacity",
        "coords",
        "range",
    ],
)
def test_validation_freezes_source_and_rejects_malformed_edit(case: str) -> None:
    site = synthetic_site()
    z = plan(site)
    match case:
        case "hash":
            z["rule_pack"] = "a" * 64
        case "orient":
            z["orient"]["Switch0"] = "MY"
        case "position":
            z["devices"]["Switch0"][0] += 1
        case "contact":
            z["absolute_pins"]["Switch1"]["S"][0] += 1
        case "port":
            z["ports"][0]["box"][0] += 1
        case "direction":
            z["ports"][0]["direction"] = "input"
        case "pin":
            z["ports"].pop()
        case "net":
            z["vias"][0]["net"] = "Absent"
        case "layer":
            z["wires"][0]["layer"] = "Another"
        case "id":
            z["wires"][0]["id"] = z["vias"][0]["id"]
        case "alias":
            z["vias"][0]["id"] = "label_" + z["ports"][0]["id"]
        case "shape":
            z["wires"][0]["box"] = [2, 2, 2, 3]
        case "unreviewed":
            z["parameters"] = {}
        case "capacity":
            z["current_capacity"] = "VERIFIED"
        case "coords":
            z["vias"][0]["at"][1] = True
        case "range":
            z["vias"][0]["at"][0] = 2**31 - 1
    with pytest.raises(Refused):
        validate(site, z)


def test_structural_validation_allows_bounded_via_and_wire_edits() -> None:
    site = synthetic_site()
    z = plan(site)
    removed = z["vias"].pop()
    z["wires"].pop(1)
    validate(site, z)
    z["vias"].append(dict(removed, id="new_via"))
    z["wires"].append(dict(z["wires"][0], id="new_wire", box=[10, 10, 20, 20]))
    validate(site, z)


@pytest.mark.parametrize("key", ["wires", "vias"])
def test_distinct_tag_cannot_duplicate_a_physical_object(key: str) -> None:
    site = synthetic_site()
    z = plan(site)
    z[key].append(dict(z[key][0], id="again"))
    with pytest.raises(Refused, match="routing_duplicate_shape"):
        validate(site, z)


def test_equal_net_on_separate_first_metal_islands_still_obeys_gap() -> None:
    site = synthetic_site(1)
    schematic = site["schematic"]
    schematic["ports"].pop("Result")
    dev = schematic["devices"]["Switch0"]
    dev["terminals"].update(S="Return", D="Supply")
    dev["bounds"] = [0, 0, 65, 65]
    dev["pins"] = {
        "D": [44, 0, 50, 3],
        "G": [44, 55, 48, 62],
        "S": [55, 55, 59, 62],
        "B": [11, 55, 14, 61],
    }
    _assert_connected(site, plan(site))


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("empty", "routing_device_count"),
        ("oversize", "routing_device_count"),
        ("nonmos", "routing_non_mos"),
        ("pins", "routing_terminals"),
        ("terminals", "routing_terminals"),
        ("lowbody", "routing_body_rail"),
        ("highbody", "routing_body_rail"),
        ("dangling", "routing_dangling_net"),
    ],
)
def test_unsupported_schematic_reports_specific_fixed_reason(case: str, reason: str) -> None:
    site = synthetic_site(9 if case == "oversize" else 2)
    devices = site["schematic"]["devices"]
    first = devices["Switch0"]
    match case:
        case "empty":
            devices.clear()
        case "nonmos":
            first["kind"] = "resistor"
        case "pins" | "terminals":
            first[case].pop("B")
        case "lowbody":
            first["terminals"]["B"] = "Supply"
        case "highbody":
            devices["Switch1"]["terminals"]["B"] = "Return"
        case "dangling":
            first["terminals"]["D"] = "Floating"
    with pytest.raises(Refused) as exc:
        plan(site)
    assert str(exc.value) == reason
