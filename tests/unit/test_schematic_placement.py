"""Fresh placement on public synthetic inputs only."""

import hashlib
import json
from xml.etree import ElementTree as ET

import pytest
from test_generic_schematic_display import cells
from test_generic_schematic_evidence import CS, MODEL, case, compare
from test_schematic_readability import fixture

from cadence_mcp_bridge.generic_schematic_display import native_geometry, prepare_sheet
from cadence_mcp_bridge.generic_schematic_evidence import verify_generic_netlist
from cadence_mcp_bridge.schematic_defaults import plan_new_sheets
from cadence_mcp_bridge.schematic_placement import Congestion, Packing, width
from cadence_mcp_bridge.schematic_readability import (
    ReadableStyle,
    StageSlot,
    plan_readable,
    prepare_readable_circuit,
    render_routes,
)
from cadence_mcp_bridge.schematic_readability_checks import check_drawing
from cadence_mcp_bridge.schematic_readability_preview import placement_previews
from cadence_mcp_bridge.variable_contracts import canonical_digest


@pytest.mark.parametrize(
    "example",
    [
        "common-source",
        "common-source-r2",
        "common-source-r3",
        "current-mirror",
        "repeated-bridge",
        "track-hold",
        "track-hold-r2",
    ],
)
def test_adaptive_placement_keeps_public_electrical_graph(example):
    for cell in cells(example):
        before = cell.model_dump_json()
        old = cell.readability
        previous = plan_readable(cell, old)
        profile = old.model_copy(update={"schema_version": 4})
        sheet = prepare_sheet(cell, profile)
        current = sheet.drawing
        assert previous.semantic_sha256 == current.semantic_sha256
        assert current.overview.pixels_per_tick >= previous.overview.pixels_per_tick
        assert current.column_spacing
        assert all(g.ratio <= 2 and g.reason is None for g in current.column_spacing)
        assert all(g.extra_ticks == 0 for g in current.column_spacing if not g.tracks)
        assert cell.model_dump_json() == before
        assert prepare_sheet(cell).cell == cell
        check_drawing(sheet.cell, profile, current)
        for n in current.annotations:
            assert n.bounds[2] - n.bounds[0] == width(profile, n.text or n.name, n.height)
        assert any("rdCheckGeometry" in line for line in render_routes(sheet.cell)[1])


def test_prior_display_coordinates_and_native_program_stay_pinned():
    cell = cells("common-source-r3")[0]
    old = cell.readability
    # Captured from the pre-placement build at 9e2e308.
    assert (
        canonical_digest(cell) == "218b9e7683a8a46436ac171780597d2506b6487e70206ac24a84b95975052daf"
    )
    assert (
        canonical_digest(plan_readable(cell, old))
        == "33358ff8607202f7a817ad991377891453807ae5edbcc721e2ef562374d0ce22"
    )
    assert (
        hashlib.sha256(json.dumps(render_routes(cell)).encode()).hexdigest()
        == "3d4441d2395535b30e1b5fb1fb759c798538445da8d9eb9d7daaeeb0bb501a04"
    )


def test_real_notes_and_measured_advance_do_not_claim_a_fixed_mos_lane():
    cell = cells("common-source")[0]
    p = cell.readability.model_copy(update={"schema_version": 4, "text_widths": {"3:MAMP": 13}})
    sheet = prepare_sheet(cell, p)
    notes = sheet.drawing.annotations
    name = next(n for n in notes if n.role == "instance" and n.name == "MAMP")
    dim = next(n for n in notes if n.role == "dimensions")
    assert name.bounds[2] - name.bounds[0] == 13
    assert dim.text.startswith("W/L ") and dim.bounds[2] - dim.bounds[0] < 24
    assert any(
        kind == "mosSize" and value == dim.text
        for kind, value, *_ in native_geometry(sheet)["notes"]
    )
    create, check = render_routes(sheet.cell)
    assert any(f'rdNote(cv "mosSize" "{dim.text}"' in x for x in create)
    assert any(f'rdCheckNote(cv "mosSize" "{dim.text}"' in x for x in check)
    assert width(p, "III", 3) < width(p, "WWW", 3)
    x, y = sheet.drawing.origins["MAMP"]
    assert name.bounds[3] < y - 6 or name.bounds[1] > y + 5
    tampered = dim.model_copy(update={"text": "wrong"})
    with pytest.raises(ValueError, match="electrical declaration"):
        check_drawing(
            sheet.cell,
            p,
            sheet.drawing.model_copy(
                update={"annotations": tuple(tampered if n is dim else n for n in notes)}
            ),
        )


def test_same_synthetic_spectre_input_still_matches():
    example = case()
    original = example.definition
    fresh = []
    for c in original.circuits:
        fresh.append(
            prepare_readable_circuit(c, c.readability.model_copy(update={"schema_version": 4}))
        )
    definition = original.model_copy(update={"circuits": tuple(fresh)})
    result = verify_generic_netlist(
        definition,
        example.ground_net,
        CS,
        analysis_kind="dc",
        expected_include=MODEL,
        expected_section="NN",
    )
    assert result.semantic_sha256 == compare(CS).semantic_sha256
    assert plan_new_sheets(original, ()) == original


def test_empty_gap_uses_minimum_and_active_tracks_are_counted():
    source = case("current-mirror").definition
    catalog = {
        f.master: f
        for c in source.circuits
        for f in (*c.readability.symbols, c.readability.port_symbol)
        if f
    }
    raw = source.model_copy(
        update={
            "circuits": tuple(c.model_copy(update={"readability": None}) for c in source.circuits)
        }
    )
    fresh = plan_new_sheets(raw, tuple(catalog.values()))
    body, bench = fresh.circuits
    assert body.readability.schema_version == 4
    gaps = plan_readable(bench, bench.readability).column_spacing
    assert any(g.tracks > 0 for g in gaps)
    empty = [g for g in gaps if not g.tracks]
    assert empty and all(g.extra_ticks == 0 for g in empty)
    p = body.readability
    drawing = plan_readable(body, p)
    assert drawing.column_spacing[0].pitch_ticks == drawing.column_spacing[1].pitch_ticks
    # Require a clearance greater than the 20-tick body even on the short bulk side.
    wide = p.model_copy(update={"style": p.style.model_copy(update={"clearance": 21})})
    missed = plan_readable(body, wide)
    assert all(g.ratio > 2 and "clearance" in g.reason for g in missed.column_spacing)


def test_single_cut_growth_preserves_unaffected_neighbors_and_mirror_pairs():
    state = Packing(cuts={(0, 1): 9, (0, 2): 68, (1, 1): -50})
    assert state.relax(Congestion("test channel", (8, 0)))
    assert state.extra == {(0, 1): 1}
    state.partner = {(0, 1): (0, 2), (0, 2): (0, 1)}
    state.extra.clear()
    assert state.relax(Congestion("test channel", (8, 0)))
    assert state.extra == {(0, 1): 1, (0, 2): 1}


def test_dense_auto_stage_has_whole_and_larger_block_images():
    c, p = fixture()
    instances = tuple(
        i.model_copy(update={"name": i.name + str(j)}) for j in range(5) for i in c.instances
    )
    profile = p.model_copy(
        update={
            "schema_version": 4,
            "style": ReadableStyle(viewport_px=(300, 240), clearance=2),
            "slots": tuple(
                StageSlot(instance=i.name, group="Stage", column=k // 2, row=k % 2)
                for k, i in enumerate(instances)
            ),
            "label_nets": (),
        }
    )
    cell = prepare_readable_circuit(c.model_copy(update={"instances": instances}), profile)
    report = placement_previews((cell,))[cell.name]
    assert not report.screen_fit and len(report.blocks) > 1
    assert set(report.svg) == {"overview", *(v.name for v in report.blocks)}
    assert all(view.pixels_per_tick > report.overview.pixels_per_tick for view in report.blocks)
    for raw in report.svg.values():
        assert ET.fromstring(raw).attrib["width"] == "300"
