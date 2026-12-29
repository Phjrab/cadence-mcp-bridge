"""Synthetic source, local loads and a retained leaf bank with distinct unit sizes."""

from copy import deepcopy

import pytest
from test_layout_assura_reports import _CSM, _MATCH
from test_personal_draw_arrays import example
from test_personal_draw_oa import _site
from test_personal_parallel_area import _AREA, _log
from test_personal_reports import _records

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.personal_draw import check_registration, inputs
from cadence_mcp_bridge.personal_draw_parallel import reduction_limit
from cadence_mcp_bridge.personal_registration import Data, Refused, sha
from cadence_mcp_bridge.personal_reports import parse


def _reviewed() -> Data:
    parent, _ = _site()
    child, _ = _site()
    child.update(cell="Child", targets=[dict(library="Catalog", path="/toy/Catalog")])
    for site in (parent, child):
        site["reports"].update(
            parallel_area_model="DemoCap",
            cell=site["cell"],
            source_sha256=site["source_sha256"],
            pack_sha256=site["geometry"]["rule_pack"],
        )
        site["drawing_oa"]["variants"]["Tile"]["cell"] = "DemoCap"
        spec = site["drawing"]
        spec["nets"] = {"NA": "signal", "NB": "signal", "G": "ground"}
        spec["pins"] = {
            net: dict(net=net, direction="inputOutput", layers=["Low"]) for net in spec["nets"]
        }
    units: Data = {}
    for site, names, owner in (
        (parent, ("D1", "D2"), None),
        (child, ("A1", "A2", "B1", "B2"), "Bank"),
    ):
        drawing = site["drawing"]
        seed = drawing["instances"]["A"]
        drawing["instances"] = {}
        master = site["drawing_oa"]["variants"]["Tile"]
        if owner is not None:
            master["parameters"] = [dict(name="Count", kind="int", value=3)]
        value = sha(sorted(master["parameters"], key=lambda r: r["name"]))
        site["drawing_bindings"]["variants"]["Tile"]["parameters_sha256"] = value
        for member in names:
            pair = ["NB" if member.startswith("B") else "NA", "G"]
            ports = [
                dict(net=net, terminal=term, layer="Low", box=[4 * i, 0, 4 * i + 4, 4])
                for i, (net, term) in enumerate(zip(pair, ["Hi", "Lo"], strict=True))
            ]
            drawing["instances"][member] = dict(deepcopy(seed), access=ports)
            site["drawing_bindings"]["variants"]["Tile"]["geometry_sha256"] = sha(
                dict(
                    library="Catalog",
                    cell="DemoCap",
                    kind="primitive",
                    scale=10,
                    box=seed["box"],
                    terminals=[[a["terminal"], "Ink", "pin", *a["box"]] for a in ports],
                )
            )
            units[member] = dict(owner=owner, member=member, nets=pair, parameters_sha256=value)
    bank, _ = example()
    bank["Bank"]["pitch"] = [20, 12]
    child["drawing"]["arrays"] = bank
    child["drawing_bindings"]["spec_sha256"] = sha(child["drawing"])
    child["drawing_bindings"]["variants"].pop("Child")
    child["drawing_oa"]["variants"].pop("Child")
    child["drawing_bindings"]["cell"] = child["cell"]
    spec = parent["drawing"]
    ref = parent["drawing_bindings"]["variants"]["Child"]
    raw, _ = _site()
    placement = raw["drawing"]["instances"]["B"]
    placement["access"] = [
        dict(net=k, terminal=k, layer="High", box=[4 * i, 0, 4 * i + 4, 4])
        for i, k in enumerate(("G", "NA", "NB"))
    ]
    spec["instances"]["Bank"] = placement
    ref["geometry_sha256"] = sha(
        dict(
            library="Catalog",
            cell="Child",
            kind="child",
            scale=10,
            box=placement["box"],
            terminals=[[a["terminal"], "Chalk", "pin", *a["box"]] for a in placement["access"]],
        )
    )
    proof = dict(
        site=child,
        site_sha256=sha(child),
        layout_sha256=ref["layout_sha256"],
        lvs_sha256=ref["lvs"]["report_sha256"],
    )
    parent["drawing_bindings"]["spec_sha256"] = sha(spec)
    parent["drawing_bindings"]["parallel_areas"] = dict(
        source_sha256=parent["source_sha256"],
        model="DemoCap",
        terminals=["Hi", "Lo"],
        units=units,
        children={"Bank": proof},
    )
    return parent


def test_source_electrodes_limit_local_and_child_merges_without_exposing_site() -> None:
    site = _reviewed()
    check_registration(site)
    assert reduction_limit(site) == 6
    assert inputs(site, sha(site))["spec"] == site["drawing"]
    assert "parallel_areas" not in inputs(site, sha(site))


@pytest.mark.parametrize(
    "fault",
    [
        "child_geometry",
        "child_missing",
        "child_pack",
        "child_reports",
        "child_source",
        "child_cell",
        "child_scale",
        "child_mapper",
        "source_cell",
        "local_geometry",
        "layout",
        "report",
        "child",
        "target",
        "source",
        "model",
        "parameters",
        "terminals",
        "missing",
        "repeated",
        "short",
        "reversed",
        "hidden",
        "nested",
        "false_group",
        "master",
        "limit",
        "owner",
    ],
)
def test_tampering_stops_before_write(fault: str) -> None:
    site = _reviewed()
    review = site["drawing_bindings"]["parallel_areas"]
    proof = review["children"]["Bank"]
    child = proof["site"]
    units = review["units"]
    if fault == "child_geometry":
        child["drawing_bindings"]["variants"]["Tile"]["geometry_sha256"] = "b" * 64
    elif fault == "child_missing":
        child["drawing_bindings"]["variants"]["Tile"]["geometry_sha256"] = "0" * 64
    elif fault == "child_pack":
        child["drawing_bindings"]["pack_sha256"] = "a" * 64
    elif fault == "child_reports":
        child["reports"]["pack_sha256"] = "a" * 64
    elif fault == "child_source":
        child["reports"]["source_sha256"] = "a" * 64
    elif fault == "child_cell":
        child["reports"]["cell"] = "Wrong"
    elif fault == "child_scale":
        child["geometry"]["scale"] *= 2
    elif fault == "child_mapper":
        child["drawing_oa"]["layers"]["Low"] = "Other"
    elif fault == "source_cell":
        site["reports"]["cell"] = "Other"
    elif fault == "local_geometry":
        site["drawing_bindings"]["variants"]["Tile"]["geometry_sha256"] = "c" * 64
    elif fault == "layout":
        proof["layout_sha256"] = "f" * 64
    elif fault == "report":
        proof["lvs_sha256"] = "f" * 64
    elif fault == "child":
        proof["site_sha256"] = "f" * 64
    elif fault == "target":
        child["targets"][0]["path"] += "/Other"
    elif fault == "source":
        review["source_sha256"] = "f" * 64
    elif fault == "model":
        review["model"] = "Other"
    elif fault == "parameters":
        units["D1"]["parameters_sha256"] = units["A1"]["parameters_sha256"]
    elif fault == "terminals":
        review["terminals"].reverse()
    elif fault == "missing":
        del units["A2"]
    elif fault == "repeated":
        units["A2"] = units["A1"]
    elif fault == "short":
        site["drawing"]["instances"]["Bank"]["access"][0]["net"] = "NB"
    elif fault == "reversed":
        units["A1"]["nets"].reverse()
    elif fault == "hidden":
        child["drawing"]["instances"]["Extra"] = deepcopy(child["drawing"]["instances"]["A2"])
    elif fault == "nested":
        child["drawing_bindings"]["parallel_areas"] = {}
    elif fault == "false_group":
        child["drawing"]["arrays"]["Bank"]["groups"]["B"]["members"][0] = "A1"
    elif fault == "master":
        child["drawing_oa"]["variants"]["Tile"]["cell"] = "Other"
    elif fault == "limit":
        review["maximum"] = 500
    else:
        units["D1"]["owner"] = "Bank"
    if fault != "child":
        child["drawing_bindings"]["spec_sha256"] = sha(child["drawing"])
        proof["site_sha256"] = sha(child)
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])
    with pytest.raises(Refused):
        check_registration(site)


@pytest.mark.parametrize("count", [6, 7])
def test_native_report_uses_bound_for_two_sides(count: int) -> None:
    records, guest, oa = _records(_log(_AREA * count), _CSM, _MATCH, lvs=True)
    site = _reviewed()
    site["reports"].update(records["reports"])
    site["cell"] = site["drawing_bindings"]["cell"] = site["reports"]["cell"]
    libraries = site["drawing_oa"]["libraries"]
    original = site["drawing_bindings"]["source_library"]
    library = site["drawing_bindings"]["source_library"] = site["reports"]["schematic_library"]
    libraries[library] = libraries.pop(original)
    check_registration(site)
    for layer in site["reports"]["rule_layers"]:
        layer["layer"] = "Low"
    if count == 6:
        assert parse(site, guest, oa, "lvs", 1, drawing=True)["verdict"] == "MATCH"
    else:
        with pytest.raises(LayoutRejected):
            parse(site, guest, oa, "lvs", 1, drawing=True)
