"""Fictional LVS reductions, contradictory evidence and blind two-plane proposals."""

from __future__ import annotations

from copy import deepcopy

import pytest
from test_personal_multilayer import toy

from cadence_mcp_bridge import layout_assura_reports as ar
from cadence_mcp_bridge import personal_mismatch as mm
from cadence_mcp_bridge import personal_multilayer as ml
from cadence_mcp_bridge import personal_planes as planes
from cadence_mcp_bridge import personal_routing as routing
from cadence_mcp_bridge.personal_registration import Data, Refused
from cadence_mcp_bridge.personal_solver import accept, lvs_findings

SOURCE = "Example schematic Logic"
TARGET = "Example layout Variant"
HEADER = f"*** {SOURCE} <vs> {TARGET}"
COLUMNS = "Cell/Device schematic layout schematic layout"
GROUP = "Toy:SerMos2#3"
BANNER = "====[Example]"
SUMMARY = [BANNER, "==== Summary of Errors ====", "Schematic Layout Error Type", "--- --- ---"]
OUTPUT = [
    "aveng terminated normally",
    "Total errors: 0 0",
    "avnx terminated normally",
    f"Top cell {SOURCE} vs {TARGET}",
    "Compare errors, please see pair.csm and pair.cls files.",
    "Assura LVS terminated normally",
    "Assura terminated normally",
]
CSM = [
    "Schematic | Layout | Status",
    "------",
    f"{SOURCE} | {TARGET} | errors *",
    "Mismatch between Schematic and Layout",
    "1 cell with errors",
]


def statistics(*, matched: bool = False) -> list[str]:
    if matched:
        original = ["(Toy) MOS 2 2 0 0", f"({GROUP}) MosBlk - - 1 1"]
        reduced = ["(Toy) MOS 0 0 0 0", f"({GROUP}) MosBlk 1 1 0 0"]
        totals = "Total 1 1 0 0"
    else:
        original = ["(Toy) MOS 2 2 0 2*", f"({GROUP}, -) MosBlk - - 1 -*"]
        reduced = ["(Toy) MOS 0 2* 0 2*", f"({GROUP}, -) MosBlk 1 -* 1 -*"]
        totals = "Total 1 2 1 2"
    return [
        HEADER,
        "Reduce Statistics",
        "=== Original Reduced",
        COLUMNS,
        *original,
        "Match Statistics",
        "=== Total Unmatched",
        COLUMNS,
        *reduced,
        "--- --- --- ---",
        totals,
        "Match Statistics for Nets 6 6 0 0",
    ]


def detail() -> list[str]:
    rows = statistics() + [BANNER, "==== Bad Initial Net Bindings (nets don't match) ===="]
    for i, port in enumerate(("Left", "Right"), 1):
        rows.extend(
            [
                f"= = (badbind {i})",
                f"Schematic Net: {port}",
                f"S *1 of {GROUP} {{IN1 IN2}}",
                f"Layout Net: {port}",
                "L *1 of Toy G",
            ]
        )
    rows.extend(
        [
            BANNER,
            "==== Problem Schematic Nets (no exact match in layout) ====",
            "S",
            "S ?Left ?Right",
            "S (total 2) with:",
            f"S 1 of {GROUP} {{IN1 IN2}}",
            BANNER,
            "==== Problem Layout Nets (no exact match in schematic) ====",
            "L",
            "L ?Left",
            "L 1 of Toy G",
            "L",
            "L ?Right",
            "L 1 of Toy G",
            BANNER,
            "==== Unmatched Schematic Instances ====",
            "= = (schinst 1)",
            f"Schematic Instance: Combined {GROUP}",
            "S Pin Net",
            "S --- ---",
            "S IN1 Left",
            "S IN2 Right",
            "S OUT Sense",
            "S OUT2 Return",
            "S TERM4 Return",
            BANNER,
            "==== Unmatched Layout Instances ====",
        ]
    )
    for i, port in enumerate(("Left", "Right"), 1):
        rows.extend(
            [
                f"= = (layinst {i})",
                f"Layout Instance: Reduced{i} Toy",
                "L Pin Net",
                "L --- ---",
                f"L G {port}",
                "L D Sense",
                "L S Return",
                "L B Return",
            ]
        )
    return rows + SUMMARY + ["2 2 Bad Initial Net Bindings", "1 2 Unmatched Instances"]


def test_compare_never_converts_reduced_errors_to_match() -> None:
    assert ar._comparison_status(SOURCE, TARGET, OUTPUT, CSM, detail()) == "errors"
    with pytest.raises(ValueError):
        ar._compare(SOURCE, TARGET, OUTPUT, CSM, detail())
    result = mm.parse(detail(), SOURCE, TARGET)
    assert [r["layout"] for r in result["net_mismatches"]] == ["Left", "Right"]
    assert [r["side"] for r in result["unmatched_instances"]] == ["S", "L", "L"]
    assert result["unmatched_instances"][0]["pins"]["IN1"] == "Left"
    for report in [
        CSM[:-1],
        CSM[:-1] + ["2 cells with errors"],
        [r.replace("errors *", "matched") for r in CSM],
    ]:
        with pytest.raises(ValueError):
            ar._comparison_status(SOURCE, TARGET, OUTPUT, report, detail())


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Total 1 2 1 2", "Total 1 3 1 2"),
        ("1 2 Unmatched Instances", "1 1 Unmatched Instances"),
        ("2 2 Bad Initial Net Bindings", "2 3 Bad Initial Net Bindings"),
        ("S (total 2) with:", "S (total 1) with:"),
        ("L ?Right", "L ?Left"),
        ("L ?Left", "L ?Here"),
        ("= = (layinst 2)", "= = (layinst 1)"),
        ("S IN1 Left", "S IN2 Left"),
        ("L 1 of Toy G", "L 2 of Toy G"),
        ("Schematic Net: Left", "Schematic Net: Unknown"),
        ("Layout Instance: Reduced2 Toy", "Layout Instance: Reduced1 Toy"),
        ("Layout Instance: Reduced2 Toy", "Layout Instance: Reduced2 NewModel"),
        ("L G Left", "L G " + "Z" * 100),
        ("L G Left", "L G Return!"),
        ("====[Example]", "====[Other]"),
        ("S OUT Sense", "S OUT3 Sense"),
    ],
)
def test_bad_details(old: str, new: str) -> None:
    rows = detail()
    rows[rows.index(old)] = new
    with pytest.raises(ValueError):
        mm.parse(rows, SOURCE, TARGET)


def test_truncation_and_missing_records() -> None:
    rows = detail()
    for i in range(len(rows)):
        with pytest.raises(ValueError):
            mm.parse(rows[:i] + rows[i + 1 :], SOURCE, TARGET)
    with pytest.raises(ValueError):
        mm.parse(rows + ["unknown"], SOURCE, TARGET)


def test_reduced_pin_requires_matching_device_tables() -> None:
    rows = (
        statistics(matched=True)
        + [BANNER, "=== Unbound Pin ===", "S Left"]
        + SUMMARY
        + ["1 - Unbound Pin"]
    )
    assert mm.grouped_pin(rows, SOURCE, TARGET) == ("S", "Left")
    with pytest.raises(ValueError):
        mm.grouped_pin(statistics() + rows[len(statistics()) :], SOURCE, TARGET)


def test_net_and_device_regression() -> None:
    clean = dict(complete=True, total=0, verdict="CLEAN", markers=[])
    matched = dict(complete=True, total=0, verdict="MATCH", unbound_pins=[])
    before: Data = matched | dict(total=5, verdict="MISMATCH") | mm.parse(detail(), SOURCE, TARGET)
    assert lvs_findings(before).total() == 5
    assert accept(clean, clean, ["short"], [], old_lvs=before, new_lvs=matched)
    assert not accept(clean, clean, [], [], old_lvs=before, new_lvs=before)
    after = deepcopy(before)
    after["total"] -= 1
    after["unmatched_instances"].pop()
    assert accept(clean, clean, [], [], old_lvs=before, new_lvs=after)
    after["unmatched_instances"][0]["pins"]["IN1"] = "Other"
    assert not accept(clean, clean, [], [], old_lvs=before, new_lvs=after)


def test_repair_requires_both_sides_and_anchored_conductors() -> None:
    _, s = toy()
    current = planes.single_control(s, routing.plan(s), "33", "short_bridge")
    (issue,) = planes.state(s, current).issues
    net = issue.net.split("+")[0]
    fields = mm.parse([line.replace("Left", net) for line in detail()], SOURCE, TARGET)
    fields["net_mismatches"] = fields["net_mismatches"][:1]
    request: Data = dict(
        layout=planes.inventory(current),
        schematic=planes.schematic(s),
        rules=planes.rules(s),
        result=dict(drc=[], lvs=dict(unbound_pins=[], **fields)),
    )
    for k in ("unmatched_instances", "net_mismatches"):
        bad = deepcopy(request)
        bad["result"]["lvs"][k] = []
        with pytest.raises(ValueError):
            ml.calculate(bad)
    bad = deepcopy(request)
    bad["result"]["lvs"]["net_mismatches"][0]["layout"] = "Unknown"
    with pytest.raises(ValueError):
        ml.calculate(bad)
    planes.apply(s, current, ml.calculate(request))
    assert planes.audit(s, current) == []


def test_short_edge_control_leaves_one_positive_grid() -> None:
    _, s = toy()
    baseline = routing.plan(s)
    broken = planes.single_control(s, baseline, "a4", "metal_gap")
    step = planes.rules(s)["grid"]
    (issue,) = planes.state(s, broken).issues
    assert issue.kind == "spacing"
    tip = broken["wires"][-1]["box"][3]
    assert (
        min(
            w["box"][1] - tip
            for w in baseline["wires"]
            if w["layer"] == "Metal2" and w["box"][1] > tip
        )
        == step
    )
    s["geometry"]["rules"]["Metal2"]["gap"] = step
    with pytest.raises(Refused, match="no_control_gap"):
        planes.single_control(s, baseline, "a4", "metal_gap")


MERGED_CSM = CSM[:2] + [f"{SOURCE} | {TARGET} | errors, *", "| | fatal pin errs *"] + CSM[3:]
REDUCTION = [
    "** Parallel MOS combined:",
    "1st device: L = 3 W = 7 m = 2",
    "2nd device: L = 3 W = 6 m = 1",
    "Resulting: L = 3 W = 20 m = 1",
]
MERGED_OUTPUT = OUTPUT[:4] + REDUCTION + OUTPUT[4:]
PORTS = {"North", "South", "Left", "Right", "Sense", "Return"}


def merged_rows() -> list[str]:
    rows = detail()
    rows[rows.index("Match Statistics for Nets 6 6 0 0")] = "Match Statistics for Nets 7 6 2 1"
    i = rows.index("==== Problem Schematic Nets (no exact match in layout) ====") - 1
    rows[i:i] = [
        BANNER,
        "==== Unmatched Pins ====",
        "S ?North",
        "S ?South",
        BANNER,
        "==== Unbound Pin ====",
        "S North",
        "S South",
        BANNER,
        "==== Unmatched Internal Nets ====",
        "L ?Joined",
    ]
    j = rows.index("==== Problem Layout Nets (no exact match in schematic) ====") - 1
    rows[j:j] = ["S", "S ?North ?South", "S (total 2) with:", f"S 1 of {GROUP} {{OUT OUT2}}"]
    j = rows.index("==== Unmatched Schematic Instances ====") - 1
    rows[j:j] = ["L", "L ?Joined", "L 2 of Toy D"]
    rows = [
        r.replace("S OUT Sense", "S OUT ?North")
        .replace("S OUT2 Return", "S OUT2 ?South")
        .replace("L D Sense", "L D ?Joined")
        for r in rows
    ]
    rows[-2:] = [
        "2 - Unmatched Pins",
        rows[-2],
        "- 1 Unmatched Internal Nets",
        rows[-1],
        "2 - Unbound Pin",
        "*** 2 out of 10 pins were unmatched. ***",
        "*** further matching above this cell is disabled. ***",
    ]
    return rows


def test_two_line_pin_failure_stays_a_failure() -> None:
    rows = merged_rows()
    assert ar._comparison_status(SOURCE, TARGET, MERGED_OUTPUT, MERGED_CSM, rows) == "fatal_pins"
    with pytest.raises(ValueError):
        ar._compare(SOURCE, TARGET, MERGED_OUTPUT, MERGED_CSM, rows)
    for summary in (CSM, MERGED_CSM[:3] + MERGED_CSM[4:], MERGED_CSM + ["ignored"]):
        with pytest.raises(ValueError):
            ar._comparison_status(SOURCE, TARGET, MERGED_OUTPUT, summary, rows)
    for altered in (
        REDUCTION[:-1],
        REDUCTION + ["aborted"],
        ["unknown"],
        [s.replace("20 m", "19 m") for s in REDUCTION],
        [s.replace("2nd device: L = 3", "2nd device: L = 4") for s in REDUCTION],
    ):
        with pytest.raises(ValueError):
            ar._comparison_status(
                SOURCE, TARGET, OUTPUT[:4] + altered + OUTPUT[4:], MERGED_CSM, rows
            )


def test_unmatched_nets_and_pin_rollup_are_consistent() -> None:
    rows = merged_rows()
    result = mm.parse(rows, SOURCE, TARGET, ports=PORTS)
    assert result["unmatched_pins"] == [dict(side="S", pin=k) for k in ("North", "South")]
    assert result["unmatched_nets"] == [dict(side="L", net="Joined")]
    for i in range(len(rows)):
        with pytest.raises(ValueError):
            mm.parse(rows[:i] + rows[i + 1 :], SOURCE, TARGET, ports=PORTS)
    for old, new in (
        ("S ?North", "S ?West"),
        ("S South", "S North"),
        ("L ?Joined", "L ?North"),
        ("S OUT ?North", "S OUT North"),
        ("L D ?Joined", "L D ?Elsewhere"),
        ("2 - Unbound Pin", "1 - Unbound Pin"),
        ("2 - Unmatched Pins", "2 1 Unmatched Pins"),
        ("*** 2 out of 10 pins were unmatched. ***", "*** 2 out of 8 pins were unmatched. ***"),
    ):
        swapped = rows[:]
        swapped[swapped.index(old)] = new
        with pytest.raises(ValueError):
            mm.parse(swapped, SOURCE, TARGET, ports=PORTS)
    for ports in (None, PORTS - {"North"}, PORTS | {"Joined"}):
        with pytest.raises(ValueError):
            mm.parse(rows, SOURCE, TARGET, ports=ports)


def test_unbound_port_pair_requires_measured_merge() -> None:
    _, site = toy()
    current = planes.single_control(site, routing.plan(site), "33", "short_bridge")
    (issue,) = planes.state(site, current).issues
    names = issue.net.split("+")
    assert set(names) <= site["schematic"]["ports"].keys()
    common = next(iter(sorted(set(site["schematic"]["ports"]) - set(names))))
    pins = [dict(side="S", pin=n) for n in names]
    evidence: Data = dict(
        unbound_pins=pins,
        unmatched_pins=deepcopy(pins),
        unmatched_nets=[dict(side="L", net="Joined")],
        net_mismatches=[dict(schematic=common, layout=common)],
        unmatched_instances=[
            dict(
                side="S",
                instance="M",
                device="Toy",
                pins=dict(D=names[0], G=names[1], S=common, B=common),
            ),
            dict(
                side="L",
                instance="X",
                device="Toy",
                pins=dict(D="Joined", G="Joined", S=common, B=common),
            ),
        ],
    )
    q: Data = dict(
        layout=planes.inventory(current),
        schematic=planes.schematic(site),
        rules=planes.rules(site),
        result=dict(drc=[], lvs=evidence),
    )
    for item, key in (("unmatched_nets", "net"), ("unmatched_pins", "pin")):
        altered = deepcopy(q)
        altered["result"]["lvs"][item][0][key] = common
        with pytest.raises(ValueError):
            ml.calculate(altered)
    before = dict(complete=True, total=8, verdict="MISMATCH", **evidence)
    assert lvs_findings(before).total() == 8
    checked = dict(complete=True, total=0, verdict="CLEAN", markers=[])
    assert accept(
        checked,
        checked,
        ["short"],
        [],
        old_lvs=before,
        new_lvs=dict(complete=True, total=0, verdict="MATCH", unbound_pins=[]),
    )
    planes.apply(site, current, ml.calculate(q))
    assert not planes.audit(site, current)


@pytest.mark.parametrize("bad", ["L 2 of Other D", "L 3 of Toy D", "L 1 of Toy {D D}"])
def test_only_accounted_connections_in_problem_groups(bad: str) -> None:
    rows = merged_rows()
    rows[rows.index("L 2 of Toy D")] = bad
    with pytest.raises(ValueError):
        mm.parse(rows, SOURCE, TARGET, ports=PORTS)
