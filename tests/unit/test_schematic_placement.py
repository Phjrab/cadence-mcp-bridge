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
    Segment,
    StageSlot,
    plan_readable,
    prepare_readable_circuit,
    render_routes,
)
from cadence_mcp_bridge.schematic_readability_checks import check_drawing
from cadence_mcp_bridge.schematic_readability_preview import placement_previews
from cadence_mcp_bridge.schematic_routing import check_bulk, route_metrics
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
@pytest.mark.parametrize("version", [4, 5])
def test_adaptive_placement_keeps_public_electrical_graph(example, version):
    for cell in cells(example):
        before = cell.model_dump_json()
        old = cell.readability
        previous = plan_readable(cell, old)
        profile = old.model_copy(update={"schema_version": version})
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


@pytest.mark.parametrize("version", [4, 5, 6])
def test_same_synthetic_spectre_input_still_matches(version):
    example = case()
    original = example.definition
    fresh = []
    for c in original.circuits:
        fresh.append(
            prepare_readable_circuit(
                c, c.readability.model_copy(update={"schema_version": version})
            )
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
    assert body.readability.schema_version == 6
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


def test_v4_caption_positions_and_native_commands_stay_pinned():
    # The last build before grouping, e21a373, used independent notes.
    cell = cells("current-mirror")[0]
    sheet = prepare_sheet(cell, cell.readability.model_copy(update={"schema_version": 4}))
    assert canonical_digest(sheet.cell) == (
        "b5662bd7e48ea31ecfcf9d4c1d6abf8064cb65cf1d17fcfc1a5ce58d2ddd9921"
    )
    assert canonical_digest(sheet.drawing) == (
        "bfe6b614c26075e2fd537684599f7c6ebd584995697c6bcb2333b595d034f80d"
    )
    assert hashlib.sha256(json.dumps(render_routes(sheet.cell)).encode()).hexdigest() == (
        "37dc406faa38c15affebcb979b64b4285a8329d4ee06ec715114b90c518437fc"
    )


def test_grouped_values_share_size_and_remain_with_the_owner():
    cell = cells("common-source")[0]
    p = cell.readability.model_copy(update={"schema_version": 5})
    sheet = prepare_sheet(cell, p)
    drawing = sheet.drawing
    notes = {(n.name, n.role): n for n in drawing.annotations}
    pairs = (("MAMP", "dimensions"), ("RLOAD", "value"), ("CLOAD", "value"))
    native = native_geometry(sheet)["notes"]
    for key in pairs:
        value, name = notes[key], notes[key[0], "instance"]
        assert value.height == p.style.text_height == 2
        assert value.bounds[3] + 1 == name.bounds[1]
        assert max(value.bounds[0], name.bounds[0]) < min(value.bounds[2], name.bounds[2])
        assert any(
            role == value.native_role
            and literal == value.text
            and height == float(p.style.grid) * p.style.text_height
            for role, literal, _, height in native
        )
    value = notes[pairs[0]]
    changed = p.model_copy(update={"text_widths": {f"2:{value.text}": 23}})
    measured = plan_readable(cell, changed)
    literal = next(n for n in measured.annotations if n.role == "dimensions")
    assert literal.bounds[2] - literal.bounds[0] == 23
    assert all(g.ratio <= 2 for g in measured.column_spacing)


@pytest.mark.parametrize(
    "case_name, names",
    [
        ("current-mirror", ("MREF", "MLOW", "MHIGH")),
        ("repeated-bridge", ("RFEED", "RTAP")),
    ],
)
def test_same_kind_row_uses_one_name_baseline_and_anchor(case_name, names):
    cell = cells(case_name)[0]
    profile = cell.readability.model_copy(update={"schema_version": 5})
    d = plan_readable(cell, profile)
    peers = [n for n in d.annotations if n.role == "instance" and n.name in names]
    assert len(peers) == len(names)
    assert len({n.at[1] for n in peers}) == 1
    assert any(
        len({anchor(n.bounds) - d.origins[n.name][0] for n in peers}) == 1
        for anchor in (lambda b: b[0], lambda b: b[2], lambda b: (b[0] + b[2]) // 2)
    )
    assert max(g.ratio for g in d.column_spacing) <= 2
    if case_name == "current-mirror":
        assert d.origins["MREF"][0] + d.origins["MHIGH"][0] == 2 * d.origins["MLOW"][0]


def test_reject_a_wire_between_caption_and_body_and_misaligned_peers():
    cell = cells("current-mirror")[0]
    profile = cell.readability.model_copy(update={"schema_version": 5})
    d = plan_readable(cell, profile)
    n = next(n for n in d.annotations if n.name == "MLOW" and n.role == "instance")
    a, b, c, top = n.bounds
    assert top < d.origins["MLOW"][1]
    wire = Segment(net=cell.nets[0], start=(a, top + 1), stop=(c, top + 1))
    with pytest.raises(ValueError, match="obstruction in device caption"):
        check_drawing(cell, profile, d.model_copy(update={"segments": (*d.segments, wire)}))
    moved = n.model_copy(update={"at": (a - 1, b), "bounds": (a - 1, b, c - 1, top)})
    with pytest.raises(ValueError, match="inconsistent device name positions"):
        check_drawing(
            cell,
            profile,
            d.model_copy(
                update={"annotations": tuple(moved if x is n else x for x in d.annotations)}
            ),
        )


def test_unplaceable_row_reports_limit_without_shrinking_or_detaching():
    cell = cells("current-mirror")[0]
    text = next(
        n.text
        for n in plan_readable(
            cell, cell.readability.model_copy(update={"schema_version": 4})
        ).annotations
        if n.role == "dimensions"
    )
    profile = cell.readability.model_copy(
        update={"schema_version": 5, "text_widths": {f"2:{text}": 60}}
    )
    with pytest.raises(ValueError, match="within two symbol widths"):
        plan_readable(cell, profile)


def test_grouped_five_branch_bank_gets_full_size_block_captions():
    cell = cells("current-mirror")[0]
    instances = (
        *cell.instances,
        *(cell.instances[-1].model_copy(update={"name": f"MORE{k}"}) for k in range(2)),
    )
    profile = cell.readability.model_copy(
        update={
            "schema_version": 5,
            "slots": tuple(
                StageSlot(instance=i.name, group="Stage", column=k, row=0)
                for k, i in enumerate(instances)
            ),
            "style": ReadableStyle(viewport_px=(300, 240), clearance=2),
        }
    )
    fresh = prepare_readable_circuit(cell.model_copy(update={"instances": instances}), profile)
    report = placement_previews((fresh,))[cell.name]
    assert not report.screen_fit and len(report.blocks) > 1
    assert all(v.pixels_per_tick > report.overview.pixels_per_tick for v in report.blocks)
    assert max(g.ratio for g in report.column_spacing) <= 2
    for svg in report.svg.values():
        lines = [
            e
            for e in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")
            if (e.text or "").startswith("W/L ")
        ]
        assert lines and all(e.get("font-size") == str(profile.style.text_height) for e in lines)


def test_v5_pre_routing_mirror_stays_pinned():
    cell = cells("current-mirror")[0]
    sheet = prepare_sheet(cell, cell.readability.model_copy(update={"schema_version": 5}))
    assert canonical_digest(sheet.cell) == (
        "72e59a3a2968923fe4ef59d9533c3a962f266b9b68a5ae4e3b0b25f54cf21ddb"
    )
    assert canonical_digest(sheet.drawing) == (
        "4d8257665c70db33f2c387c460c907dd17305658715745e92dba708efd950498"
    )
    assert hashlib.sha256(json.dumps(render_routes(sheet.cell)).encode()).hexdigest() == (
        "a699521fd1d56469d622de6983af24398fe9d023592a7c1e103be7f255382518"
    )
    assert "routing" not in placement_previews((sheet.cell,))[cell.name].model_dump()


def test_bends_exclude_splits_and_three_way_junctions():
    c = cells("common-source")[0]
    d = plan_readable(c, c.readability)
    pairs = [
        ((0, 0), (1, 0)),
        ((1, 0), (3, 0)),
        ((3, 0), (4, 0)),
        ((3, 0), (3, 3)),
        ((4, 0), (4, 2)),
    ]
    wires = tuple(Segment(net="signal", start=a, stop=b) for a, b in pairs)
    metrics = route_metrics(d.model_copy(update={"segments": wires, "crossings": ((2, 0),)}))
    assert (metrics.crossings, metrics.bends, metrics.length_ticks) == (1, 1, 9)
    assert metrics.rank()[0] == 9 + 16 + 72


@pytest.mark.parametrize(
    "case_name",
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
def test_new_routes_keep_electrical_graph_and_reduce_cost(case_name):
    for cell in cells(case_name):
        source = cell.model_dump_json()
        old, new = (cell.readability.model_copy(update={"schema_version": v}) for v in (5, 6))
        before, after = plan_readable(cell, old), plan_readable(cell, new)
        check_drawing(cell, new, after)
        assert before.semantic_sha256 == after.semantic_sha256
        assert max(g.ratio for g in after.column_spacing) <= 2
        a, b = route_metrics(before), route_metrics(after)
        assert b.crossings <= a.crossings and b.bends <= a.bends
        assert b.rank() <= a.rank()
        assert cell.model_dump_json() == source
        if case_name == "current-mirror" and cell.ports:
            prior = plan_readable(cell, old.model_copy(update={"schema_version": 4}))
            assert b.crossings <= len(prior.crossings) == 1
            assert (a.crossings, a.bends) == (5, 29)
            assert b.bends <= 14 and b.length_ticks < a.length_ticks
            assert len({g.pitch_ticks for g in after.column_spacing}) == 1
            assert all(g.extra_ticks > 0 for g in after.column_spacing)
            assert len({n.at[1] for n in after.annotations if n.role == "instance"}) == 1
            for x, y in after.origins.values():
                # Horizontal bulk escape, straight down, then into the local source tap.
                assert any(
                    s.net == "vss" and {s.start, s.stop} == {(x + 14, y), (x + 14, y - 8)}
                    for s in after.segments
                )
                assert any(
                    s.net == "vss" and {s.start, s.stop} == {(x + 14, y - 8), (x + 4, y - 8)}
                    for s in after.segments
                )
        if case_name == "track-hold" and cell.ports:
            # A one-tick jog used to separate the NMOS body from the ground port.
            assert b.bends <= 7
            assert {n.name for n in after.annotations if n.role == "group"} == {"Hold"}


def test_reject_body_escape_away_from_supply_and_detached_heading():
    with pytest.raises(Congestion, match="direct supply"):
        check_bulk([Segment(net="vss", start=(2, 0), stop=(2, 3))], [((2, 0), (0, -3))], {}, [])
    with pytest.raises(Congestion, match="detours"):
        check_bulk(
            [
                Segment(net="vss", start=(2, 0), stop=(2, -3)),
                Segment(net="vss", start=(2, -3), stop=(5, -3)),
            ],
            [],
            {"vss": ("bottom", (0, -5))},
            [("vss", (2, 0))],
        )
    cell = cells("current-mirror")[0]
    p = cell.readability.model_copy(update={"schema_version": 6})
    d = plan_readable(cell, p)
    note = next(n for n in d.annotations if n.role == "group" and n.name == "Branches")
    x, y, u, v = note.bounds
    detached = note.model_copy(update={"at": (x + 100, y), "bounds": (x + 100, y, u + 100, v)})
    with pytest.raises(ValueError, match="group name must be adjacent"):
        check_drawing(
            cell,
            p,
            d.model_copy(
                update={"annotations": tuple(detached if n is note else n for n in d.annotations)}
            ),
        )
