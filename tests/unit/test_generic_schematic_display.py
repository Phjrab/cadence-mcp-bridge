"""Native sheet payload, electrical annotation integrity and viewport regressions."""

import json
from pathlib import Path

import pytest

from cadence_mcp_bridge.generic_schematic_display import (
    declared_symbol_frame,
    native_annotation_regions,
    native_geometry,
    prepare_sheet,
)
from cadence_mcp_bridge.generic_schematic_master import ExternalMaster
from cadence_mcp_bridge.generic_schematic_native import compile_native_cells
from cadence_mcp_bridge.operator_locations import DesignLocation
from cadence_mcp_bridge.research_circuit import Circuit
from cadence_mcp_bridge.schematic_readability import render_routes
from cadence_mcp_bridge.schematic_readability_checks import check_drawing

EXAMPLES = Path(__file__).parents[2] / "docs/examples/generic-schematic"


def cells(case: str) -> list[Circuit]:
    data = json.loads((EXAMPLES / (case + ".json")).read_bytes())["definition"]["circuits"]
    return [Circuit.model_validate_json(json.dumps(cell)) for cell in data]


@pytest.mark.parametrize(
    "case", ["common-source", "common-source-r2", "current-mirror", "track-hold", "track-hold-r2"]
)
def test_dut_bench_geometry_uses_actual_contacts_and_preserves_links(case: str) -> None:
    dut, bench = cells(case)
    child_frame = declared_symbol_frame(dut)
    for cell in (dut, bench):
        sheet = prepare_sheet(cell)
        payload = native_geometry(sheet)
        assert sheet.cell == cell
        assert (payload["symbol_box"] is None) == (cell.symbol is None)
        contacts = payload["contacts"]
        assert isinstance(contacts, dict)
        assert contacts.keys() == {i.name for i in cell.instances}
        for inst in cell.instances:
            assert {name: net for name, net, _point in contacts[inst.name]} == inst.connections
        assert set(sheet.views) == {"overview", *(a.name for a in sheet.drawing.details)}
        assert cell.readability is not None
        checks = render_routes(cell)[1]
        assert any("rdWorldContact" in c for c in checks)
        assert any("rdCheckGeometry" in c for c in checks)
        if cell is bench:
            assert child_frame in cell.readability.symbols
        assert sheet.drawing.semantic_sha256


def test_exact_si_note_checked_against_electrical_value() -> None:
    dut, _ = cells("common-source")
    sheet = prepare_sheet(dut)
    values = [a for a in sheet.drawing.annotations if a.role == "value"]
    assert {a.name: a.text for a in values} == {"CLOAD": "C=100 fF", "RLOAD": "R=10 kohm"}
    original = next(a for a in values if a.name == "CLOAD")
    bad_note = original.model_copy(update={"text": "C=101 fF"})
    tampered = sheet.drawing.model_copy(
        update={
            "annotations": tuple(
                bad_note if a == original else a for a in sheet.drawing.annotations
            )
        }
    )
    assert dut.readability
    with pytest.raises(ValueError, match="electrical declaration"):
        check_drawing(dut, dut.readability, tampered)
    check = render_routes(dut)[1]
    assert any('rdCheckNote(cv "value" "C=100 fF"' in row for row in check)


def test_native_canvas_pixel_projection_excludes_editor_chrome_and_offscreen_notes() -> None:
    cell = cells("common-source")[0]
    sh = prepare_sheet(cell)
    canvas = (192, 110, 950, 850)
    result = native_annotation_regions(sh, sh.views["overview"], canvas)
    assert set(result) == {(a.role, a.name) for a in sh.drawing.annotations}
    assert all(192 <= x < u <= 950 and 110 <= y < v <= 850 for x, y, u, v in result.values())
    assert not native_annotation_regions(sh, (100, 100, 110, 110), canvas)
    with pytest.raises(ValueError, match="viewport"):
        native_annotation_regions(sh, (0, 0, float("nan"), 1), canvas)


def test_external_symbol_checked_in_both_phases_before_target_open() -> None:
    dut, bench = cells("common-source-r2")
    frame = declared_symbol_frame(dut)
    master = ExternalMaster(
        cell=dut.name,
        source_content_sha256="1" * 64,
        frame=frame,
        directions={p.name: p.direction for p in dut.ports},
    )
    op = "00000000-0000-4000-8000-000000000012"
    for stage, method in (("save", "pbSave"), ("reopen", "pbRead")):
        program, marker = compile_native_cells(
            (bench,),
            stage,
            op,
            location=DesignLocation("/vm/work", "LIB"),
            external_masters=(master,),
        )
        body = program.decode("ascii").split("procedure(gsMain()", 1)[1]
        assert body.index('gsExternal("' + dut.name + '"') < body.index(
            method + '("' + bench.name + '"'
        )
        assert marker.endswith(op)
        assert "rdCheckText" in program.decode()
    with pytest.raises(ValueError, match="external child"):
        compile_native_cells((bench,), "save", op, location=DesignLocation("/vm/work", "LIB"))
    with pytest.raises(ValueError, match="external child"):
        compile_native_cells(
            (dut, bench),
            "save",
            op,
            location=DesignLocation("/vm/work", "LIB"),
            external_masters=(master,),
        )
    wrong = master.model_copy(
        update={"frame": frame.model_copy(update={"evidence_sha256": "2" * 64})}
    )
    with pytest.raises(ValueError, match="frame differ"):
        compile_native_cells(
            (bench,),
            "save",
            op,
            location=DesignLocation("/vm/work", "LIB"),
            external_masters=(wrong,),
        )


def test_compact_amplifier_keeps_verified_polarity_and_native_symbol_shapes() -> None:
    from cadence_mcp_bridge.generic_schematic_glyph import differential_segments

    # Synthetic source-referenced common-source stage. Its output increases
    # with source voltage and decreases with gate voltage at fixed supply.
    from cadence_mcp_bridge.research_circuit import DifferentialGlyph, Port, SymbolPin

    dut, bench = cells("common-source-r3")
    assert dut.symbol and dut.readability and bench.readability
    coordinates = {p.port: p.origin for p in dut.symbol.pins}
    left = coordinates["gate"]
    sense = left.model_copy(update={"y": "0.5"})
    symbol = dut.symbol.model_copy(
        update={
            "pins": (*dut.symbol.pins, SymbolPin(port="sense", origin=sense)),
            "differential": DifferentialGlyph(
                positive="sense",
                negative="gate",
                output="drain",
                supply="vdd",
                ground="vss",
                polarity_evidence_sha256="a" * 64,
            ),
        }
    )
    mos, *passives = dut.instances
    links = tuple(
        link.model_copy(update={"net": "sense"}) if link.terminal == "S" else link
        for link in mos.links
    )
    amplifier = dut.model_copy(
        update={
            "symbol": symbol,
            "nets": (*dut.nets, "sense"),
            "instances": (mos.model_copy(update={"links": links}), *passives),
            "ports": (*dut.ports, Port(name="sense", net="sense", direction="input", origin=sense)),
            "readability": dut.readability.model_copy(
                update={
                    "port_sides": {**dut.readability.port_sides, "sense": "left"},
                }
            ),
        }
    )
    assert amplifier.symbol and amplifier.symbol.differential
    glyph = amplifier.symbol.differential
    frame = declared_symbol_frame(amplifier)
    child, *sources = bench.instances
    extra = child.links[0].model_copy(update={"terminal": "sense", "net": "gnd!"})
    parent = bench.model_copy(
        update={
            "instances": (child.model_copy(update={"links": (*child.links, extra)}), *sources),
            "readability": bench.readability.model_copy(
                update={
                    "symbols": tuple(
                        frame if f.master == frame.master else f for f in bench.readability.symbols
                    ),
                }
            ),
        }
    )
    assert len(differential_segments(symbol)) == 8
    for stage in ("save", "reopen"):
        source, _ = compile_native_cells(
            (amplifier, parent),
            stage,
            "00000000-0000-4000-8000-000000000035",
            location=DesignLocation("/vm/work", "LIB"),
        )
        assert b"gsGlyphCheck(cv glyph)" in source and b"length(matches)==1" in source
    bad = amplifier.symbol.model_copy(
        update={"differential": glyph.model_copy(update={"positive": glyph.negative})}
    )
    with pytest.raises(ValueError, match="distinct"):
        differential_segments(bad)


def test_named_overview_labels_reserve_selected_geometry_and_preserve_topology() -> None:
    from cadence_mcp_bridge.schematic_readability import OverviewLabels, Readability

    parent, _ = cells("common-source-r3")
    profile = parent.readability
    assert profile is not None
    baseline = prepare_sheet(parent)
    assert "overview_labels" not in profile.model_dump()
    labels = OverviewLabels(
        height=8, instances=("MAMP", "CLOAD"), groups=("Load",), ports=("gate", "drain")
    )
    selected = profile.model_copy(update={"overview_labels": labels})
    enhanced = prepare_sheet(parent, selected)
    assert enhanced.drawing.semantic_sha256 == baseline.drawing.semantic_sha256
    assert {(a.role, a.name) for a in enhanced.drawing.annotations if a.height == 8} == {
        ("instance", "MAMP"),
        ("instance", "CLOAD"),
        ("group", "Load"),
        ("port", "gate"),
        ("port", "drain"),
    }
    note = next(a for a in enhanced.drawing.annotations if a.name == "CLOAD" and a.role == "value")
    assert note.height == profile.style.text_height
    invalid = selected.model_dump(mode="json")
    invalid["overview_labels"]["instances"] = ["absent"]
    with pytest.raises(ValueError, match="distinct existing"):
        Readability.model_validate_json(json.dumps(invalid))


def test_instance_detail_includes_named_mos_and_declaration_value_lane() -> None:
    from cadence_mcp_bridge.generic_schematic_display import instance_detail

    dut, _ = cells("common-source-r3")
    sheet = prepare_sheet(dut)
    bbox = instance_detail(sheet, "MAMP", (721, 677))
    assert (bbox[2] - bbox[0]) / (bbox[3] - bbox[1]) == pytest.approx(721 / 677)
    regions = native_annotation_regions(sheet, bbox, (0, 0, 721, 677))
    for role in ("instance", "dimensions"):
        x, y, u, v = regions[role, "MAMP"]
        assert 0 <= x < u <= 721 and 0 <= y < v <= 677
    with pytest.raises(ValueError, match="unknown detail"):
        instance_detail(sheet, "unregistered", (721, 677))
