"""Independent child occurrences, multi-face pins and frame version checks."""

from copy import deepcopy

import pytest
from test_personal_draw_oa import _frame, _site

from cadence_mcp_bridge.personal_draw import check_registration, child_connections
from cadence_mcp_bridge.personal_draw_oa import check_frames, render
from cadence_mcp_bridge.personal_registration import Data, Refused, sha


def _siblings() -> tuple[Data, Data]:
    site, plan = _site()
    spec, bound = site["drawing"], site["drawing_bindings"]
    spec["nets"]["Other"] = "signal"
    child = spec["instances"]["B"]
    child["access"].extend(
        [
            dict(net="N", terminal="Tap", layer="High", box=[4, 0, 8, 4]),
            dict(net="N", terminal="Return", layer="High", box=[8, 0, 12, 4]),
        ]
    )
    second = deepcopy(child)
    for window in second["access"]:
        window["net"] = "Other"
    spec["instances"]["C"] = second
    spec["pins"]["Extra"] = dict(net="Other", layers=["High"], direction="input")
    plan["devices"].append(dict(id="C", at=[4, 16], orientation="R0"))
    plan["pins"].append(dict(id="Extra", net="Other", layer="High", box=[4, 16, 8, 20]))
    bound["spec_sha256"] = sha(spec)
    bound["variants"]["Child"]["geometry_sha256"] = sha(
        dict(
            library="Catalog",
            cell="Child",
            kind="child",
            scale=10,
            box=[0, 0, 16, 8],
            terminals=[
                ["Return", "Chalk", "pin", 8, 0, 12, 4],
                ["Tap", "Chalk", "pin", 0, 0, 4, 4],
                ["Tap", "Chalk", "pin", 4, 0, 8, 4],
            ],
        )
    )
    return site, plan


def test_two_occurrences_with_one_master_and_different_parent_nets() -> None:
    site, plan = _siblings()
    create, reopen, rows = render(site, plan, 1)
    assert [row for row in rows if row.startswith("DOA_C|")] == [
        "DOA_C|B|Return|N",
        "DOA_C|B|Tap|N",
        "DOA_C|C|Return|Other",
        "DOA_C|C|Tap|Other",
    ]
    assert len([row for row in rows if row.startswith(("DOA_T|B|", "DOA_T|C|"))]) == 6
    assert create.count(b"doaAttach(inst ") == 5  # definition and four calls
    assert b"doaAttach(" not in reopen
    assert b"dbCreateConn(" not in reopen
    for key, net in (("B", "N"), ("C", "Other")):
        occurrence = create.split(f'dbCreateInst(cv master "{key}"'.encode())[1]
        occurrence = occurrence.split(b"dbClose(master)")[0]
        for terminal in ("Tap", "Return"):
            assert occurrence.count(f'doaAttach(inst "{terminal}" nets["{net}"])'.encode()) == 1
    check_frames(rows, _frame(rows), _frame(rows[::-1], "reopen"))


@pytest.mark.parametrize("phase", [0, 1])
@pytest.mark.parametrize("fault", ["old", "swap", "extra", "unknown", "collapsed"])
def test_connections_must_match_in_both_sessions(phase: int, fault: str) -> None:
    site, plan = _siblings()
    _, _, rows = render(site, plan, 1)
    frames = [_frame(rows), _frame(rows, "reopen")]
    lines = frames[phase]["lines"]
    if fault == "old":
        lines[0] = lines[0].replace("|2|", "|1|")
        lines[-1] = "DOA_END|1"
    elif fault == "swap":
        lines[lines.index("DOA_C|B|Tap|N")] = "DOA_C|B|Tap|Other"
        lines[lines.index("DOA_C|C|Tap|Other")] = "DOA_C|C|Tap|N"
    elif fault == "extra":
        lines.insert(1, "DOA_C|A|Tap|N")
    elif fault == "unknown":
        lines[lines.index("DOA_C|C|Return|Other")] = "DOA_C|C|Spare|Other"
    else:
        lines.remove("DOA_C|B|Return|N")
    with pytest.raises(Refused, match="draw_oa_observation"):
        check_frames(rows, *frames)


def test_missing_or_inconsistent_master_terminals_stop_before_creation() -> None:
    site, _ = _siblings()
    child = site["drawing"]["instances"]["B"]
    child["access"][1]["net"] = "Other"
    with pytest.raises(Refused, match="draw_child_terminal"):
        child_connections(child)
    child["access"].clear()
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])
    with pytest.raises(Refused, match="draw_child_terminal"):
        check_registration(site)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("change", ["access", "blockage", "outline"])
def test_a_repeated_child_keeps_its_own_geometry(native: bool, change: str) -> None:
    site, _ = _siblings()
    if not native:
        del site["drawing_oa"]
    spec = site["drawing"]
    second = spec["instances"]["C"]
    second["access"].reverse()
    site["drawing_bindings"]["spec_sha256"] = sha(spec)
    check_registration(site)
    if change == "access":
        second["access"][1]["box"][3] += 1
    elif change == "blockage":
        second["blockages"].append(dict(layer="Low", box=[8, 4, 12, 8]))
    else:
        second["box"][2] += 1
    site["drawing_bindings"]["spec_sha256"] = sha(spec)
    with pytest.raises(Refused, match="draw_oa_master|draw_child_geometry"):
        check_registration(site)


def test_a_single_native_child_requires_its_measured_geometry_at_enrollment() -> None:
    site, _ = _site()
    site["drawing"]["instances"]["B"]["access"][0]["box"][3] += 1
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])
    with pytest.raises(Refused, match="draw_oa_master"):
        check_registration(site)


def test_an_alias_cannot_give_a_single_native_child_two_revisions() -> None:
    site, _ = _siblings()
    bound = site["drawing_bindings"]
    oa = site["drawing_oa"]
    oa["variants"]["More"] = deepcopy(oa["variants"]["Child"])
    bound["variants"]["More"] = deepcopy(bound["variants"]["Child"])
    site["drawing"]["instances"]["C"]["variant"] = "More"
    bound["spec_sha256"] = sha(site["drawing"])
    check_registration(site)
    for row in [oa["variants"]["More"], bound["variants"]["More"]]:
        row["layout_sha256"] = "9" * 64
    for check in ("drc", "lvs"):
        bound["variants"]["More"][check]["layout_sha256"] = "9" * 64
    with pytest.raises(Refused, match="draw_child_geometry"):
        check_registration(site)
