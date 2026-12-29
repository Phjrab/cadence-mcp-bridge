"""Synthetic operator inventories and independently reconstructed comparison records."""

from copy import deepcopy

import pytest
from test_layout_assura_reports import _CSM, _MATCH, _TRANSCRIPT
from test_personal_draw_hierarchical_lvs import (
    _BOTH,
    _FIRST,
    _SECOND,
    _case,
    _children,
    _comparison,
    _log,
    _matched,
    _reject,
    _summary,
)
from test_personal_draw_parallel import _reviewed
from test_personal_parallel_area import _AREA
from test_personal_parallel_match import _BLOCK

from cadence_mcp_bridge.personal_registration import Data, sha


def _pin(raw: bytes) -> str:
    return sha([" ".join(line.split()) for line in raw.decode().splitlines() if line.strip()])


def _review(site: Data, top: bytes, **groups: bytes) -> Data:
    bindings = site["drawing_bindings"]
    children = []
    for variant, rows in groups.items():
        binding = bindings["variants"][variant]
        children.append(
            dict(
                variant=variant,
                layout_sha256=binding["layout_sha256"],
                lvs_sha256=binding["lvs"]["report_sha256"],
                rows_sha256=_pin(rows),
            )
        )
    bindings["lvs_sections"] = dict(
        source_sha256=bindings["source_sha256"],
        series=None,
        top_sha256=_pin(top),
        children=children,
    )
    return site


def _mixed(child: bytes = _AREA * 4, parent: bytes = _AREA * 2) -> bytes:
    return (
        _log((_FIRST,)).replace(b"Top cell ", child + b"Top cell ").replace(_MATCH, parent + _MATCH)
    )


def test_registered_bank_and_local_area_groups_use_original_digest() -> None:
    site = _review(_reviewed(), _AREA * 2, Child=_AREA * 4)
    summary = _summary((_FIRST,))
    log = _mixed()
    a = _matched(_case(log, summary, site=deepcopy(site)))
    b = _matched(_case(log.replace(b"1st device:", b"1st   device:"), summary, site=deepcopy(site)))
    assert a != b
    for bad in (
        _mixed(_AREA * 3, _AREA * 3),
        _mixed(b"", _AREA * 6),
        _mixed(_AREA * 2),
        _mixed(_AREA * 4, b""),
        log.replace(b"DemoCap", b"Other"),
        log.replace(b"1.250", b"1.500").replace(b"2.750", b"2.500"),
    ):
        _reject(_case(bad, summary, site=deepcopy(site)))
    _reject(_case(log, summary, site=_reviewed()))


def test_bank_capacity_cannot_be_reused_by_parent_even_with_fresh_row_pins() -> None:
    site = _review(_reviewed(), _AREA * 3, Child=_AREA)
    _reject(_case(_mixed(_AREA, _AREA * 3), _summary((_FIRST,)), site=site))
    # A wholly flattened bank contributes its previously established budget once.
    flat = _review(_reviewed(), _AREA * 6)
    _matched(_case(_TRANSCRIPT.replace(_MATCH, _AREA * 6 + _MATCH), _CSM, site=flat))


def test_interleaved_child_mos_and_parent_area_have_separate_owners() -> None:
    site, source = _reviewed(), _children()
    sibling = source["drawing"]["instances"]["C"]
    for pin in sibling["access"]:
        pin["net"] = "NA"
    site["drawing"]["instances"]["C"] = sibling
    for section in ("drawing_oa", "drawing_bindings"):
        site[section]["variants"]["Sibling"] = source[section]["variants"]["Sibling"]
    site["drawing_oa"]["libraries"][_SECOND[1]] = "/toy/" + _SECOND[1]
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])
    _review(site, _AREA * 2, Sibling=_BLOCK)
    log = _log((_SECOND,)).replace(b"Top cell ", _BLOCK + b"Top cell ")
    log = log.replace(_MATCH, _AREA * 2 + _MATCH)
    _matched(_case(log, _summary((_SECOND,)), site=deepcopy(site)))
    moved = _log((_SECOND,)).replace(_MATCH, _BLOCK + _AREA * 2 + _MATCH)
    _reject(_case(moved, _summary((_SECOND,)), site=site))


@pytest.mark.parametrize(
    ("child", "top"),
    [
        (_AREA * 5, b""),
        (_AREA * 4, _AREA * 3),
        (_BLOCK * 5, _BLOCK * 4),
        (_BLOCK.replace(b"1e-2", b"2e-2"), b""),
        (_AREA.replace(b"m = 1", b"m = 2"), b""),
        (_BLOCK + b"extra\n", b""),
        (_BLOCK + b"** Error: missing\n", b""),
        (_BLOCK[:-8], b""),
        (b"", _AREA.replace(b"DemoCap", b"Unknown")),
        (_AREA.replace(b"1st", b"2nd"), b""),
    ],
)
def test_even_new_pins_cannot_override_arithmetic_inventory_or_limits(
    child: bytes, top: bytes
) -> None:
    site = _review(_reviewed(), top, Child=child)
    _reject(_case(_mixed(child, top), _summary((_FIRST,)), site=site))


def _children_log() -> bytes:
    return (
        _log()
        .replace(_comparison(_FIRST), _comparison(_FIRST) + _BLOCK)
        .replace(_MATCH, _BLOCK * 2 + _MATCH)
    )


def test_interleaved_mos_requires_exact_order_and_all_three_witnesses() -> None:
    log = _children_log()
    site = _review(_children(), _BLOCK * 2, Child=_BLOCK, Sibling=b"")
    _matched(_case(log, _summary(), site=deepcopy(site)))
    for bad in (
        log.replace(_BLOCK, b"", 1),
        log.replace(_comparison(_FIRST), b""),
        log.replace(_comparison(_SECOND), _comparison(_SECOND) * 2),
        log.replace(_comparison(_FIRST) + _BLOCK, _comparison(_FIRST)).replace(
            _comparison(_SECOND), _comparison(_SECOND) + _BLOCK
        ),
        log.replace(_MATCH, b"** Error: incomplete\n" + _MATCH),
        log.replace(b"Total errors: 0 0", b"Total errors: 0 1"),
        b"** Series resistors combined:\n" + log,
        log.replace(_MATCH, _MATCH + b"** parallel MOS combined:\n"),
    ):
        _reject(_case(bad, _summary(), site=deepcopy(site)))
    _reject(_case(log, _summary(_BOTH[::-1]), site=deepcopy(site)))
    _reject(_case(log, _summary(), _MATCH * 2, site=deepcopy(site)))
    _reject(_case(log, _summary(), site=deepcopy(site)), drawing=False)
    _reject(_case(_TRANSCRIPT, _CSM, site=deepcopy(site)))
    _reject(_case(log, _summary(), site=_children()))


@pytest.mark.parametrize(
    "field", ["layout_sha256", "lvs_sha256", "rows_sha256", "extra", "variant"]
)
def test_untrusted_section_cannot_replace_qualified_child(field: str) -> None:
    site = _review(_children(), _BLOCK * 2, Child=_BLOCK, Sibling=b"")
    site["drawing_bindings"]["lvs_sections"]["children"][0][field] = sha("other")
    _reject(_case(_children_log(), _summary(), site=site))


def _nested() -> Data:
    child = _review(_children(None), b"", Child=_BLOCK)
    binding = child["drawing_bindings"]
    oa = child["drawing_oa"]
    source = "DemoDiagram"
    oa["libraries"][source] = "/toy/" + source
    del oa["libraries"][binding["source_library"]]
    binding.update(cell=_SECOND[0], source_library=source, source_path=oa["libraries"][source])
    child["cell"] = _SECOND[0]
    child["reports"].update(
        cell=child["cell"],
        schematic_library=source,
        source_sha256=binding["source_sha256"],
        pack_sha256=binding["pack_sha256"],
    )
    child["targets"] = [dict(library=_SECOND[1], path="/toy/" + _SECOND[1])]
    site = _review(_children(), _BLOCK * 2, Sibling=b"")
    branch = site["drawing_bindings"]["lvs_sections"]["children"][0]
    branch.update(site=child, site_sha256=sha(child), revision=1)
    return site


def test_nested_registered_child_and_phase_order() -> None:
    log = _children_log()
    _matched(_case(log, _summary(), site=_nested()))
    site = _nested()
    branch = site["drawing_bindings"]["lvs_sections"]["children"][0]
    branch["site_sha256"] = sha("not the reviewed child")
    _reject(_case(log, _summary(), site=site))
    for bad in ("layout", "pack", "target", "revision", "source", "top", "total"):
        site = _nested()
        branch = site["drawing_bindings"]["lvs_sections"]["children"][0]
        child = branch["site"]
        binding = child["drawing_bindings"]
        if bad == "layout":
            child["drawing_oa"]["variants"]["Child"]["layout_sha256"] = sha("wrong")
        elif bad == "pack":
            child["geometry"]["rule_pack"] = sha("unreviewed")
        elif bad == "target":
            child["targets"][0]["path"] += "Changed"
        elif bad == "source":
            binding["lvs_sections"]["source_sha256"] = sha("wrong")
        elif bad == "top":
            binding["lvs_sections"]["top_sha256"] = _pin(_BLOCK)
        elif bad == "total":
            binding["variants"]["Child"]["drc"]["total"] = True
        else:
            branch["revision"] = True
        branch["site_sha256"] = sha(child)
        _reject(_case(log, _summary(), site=site))


def _chain(step: int) -> bytes:
    return (
        "** Series resistors combined:\n"
        f"1st device: W = 7 L = {step * 3} M = 1\n"
        "2nd device: W = 7 L = 3 M = 1\n"
        f"Resulting: W = 7 L = {(step + 1) * 3} m = 1\n"
    ).encode()


def _series_site(groups: bytes) -> Data:
    site = _review(_children(), groups)
    binding = site["drawing_bindings"]
    master = site["drawing_oa"]["variants"]["Tile"]
    master["parameters"] = [
        dict(name="Connect", kind="string", value="Series"),
        dict(name="Count", kind="int", value=3),
        dict(name="Length", kind="float", value="3.0"),
        dict(name="Width", kind="float", value="7.0"),
    ]
    device = site["drawing"]["instances"]["A"]
    device["access"].append(dict(terminal="Out", net="Other", layer="Low", box=[8, 0, 12, 4]))
    bound = binding["variants"]["Tile"]
    bound["parameters_sha256"] = sha(master["parameters"])
    bound["geometry_sha256"] = sha(
        dict(
            library="Catalog",
            cell="Tile",
            kind="primitive",
            scale=10,
            box=device["box"],
            terminals=[["Out", "Ink", "pin", 8, 0, 12, 4], ["Tap", "Ink", "pin", 0, 0, 4, 4]],
        )
    )
    binding["spec_sha256"] = sha(site["drawing"])
    binding["lvs_sections"]["series"] = dict(
        instance="A",
        model="Tile",
        parameters_sha256=bound["parameters_sha256"],
        connection="Connect",
        segments="Count",
        width="Width",
        length="Length",
    )
    return site


def test_series_needs_registered_geometry_segment_order_and_distinct_electrodes() -> None:
    chain = _chain(1) + _chain(2)
    good = _TRANSCRIPT.replace(_MATCH, chain + _MATCH)
    _matched(_case(good, _CSM, site=_series_site(chain)))
    _reject(_case(good, _CSM, site=_review(_children(), chain)))
    _reject(_case(good, _CSM, site=_children()))
    for bad in (
        b"",
        _chain(1),
        chain * 2,
        _chain(2) + _chain(1),
        chain.replace(b"7", b"8"),
        chain.replace(b"M = 1", b"m = 1"),
        chain.replace(b"L = 9", b"L = 8"),
    ):
        _reject(_case(_TRANSCRIPT.replace(_MATCH, bad + _MATCH), _CSM, site=_series_site(bad)))
    site = _series_site(chain)
    site["drawing"]["instances"]["A"]["access"][1]["net"] = "N"
    site["drawing_bindings"]["spec_sha256"] = sha(site["drawing"])
    _reject(_case(good, _CSM, site=site))


def test_series_uses_the_checked_round_trip_value_without_a_tolerance() -> None:
    chain = (_chain(1) + _chain(2)).replace(b"W = 7", b"W = 0.7")
    site = _series_site(chain)
    master = site["drawing_oa"]["variants"]["Tile"]
    master["instance_properties"] = []
    master["parameters"][-1]["value"] = format(0.7, ".17g")
    digest = sha(dict(parameters=master["parameters"], instance_properties=[]))
    binding = site["drawing_bindings"]
    binding["variants"]["Tile"]["parameters_sha256"] = digest
    binding["lvs_sections"]["series"]["parameters_sha256"] = digest
    log = _TRANSCRIPT.replace(_MATCH, chain + _MATCH)
    _matched(_case(log, _CSM, site=deepcopy(site)))
    other = chain.replace(b"0.7", b"0.700000000001")
    binding["lvs_sections"]["top_sha256"] = _pin(other)
    _reject(_case(_TRANSCRIPT.replace(_MATCH, other + _MATCH), _CSM, site=site))


def test_pure_area_bank_cannot_explain_a_mos_reduction_even_with_new_pins() -> None:
    site = _review(_reviewed(), _AREA * 2, Child=_BLOCK)
    _reject(_case(_mixed(_BLOCK, _AREA * 2), _summary((_FIRST,)), site=site))
