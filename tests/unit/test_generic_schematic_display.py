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
        program, marker = compile_native_cells((bench,), stage, op, external_masters=(master,))
        body = program.decode("ascii").split("procedure(gsMain()", 1)[1]
        assert body.index('gsExternal("' + dut.name + '"') < body.index(
            method + '("' + bench.name + '"'
        )
        assert marker.endswith(op)
        assert "rdCheckText" in program.decode()
    with pytest.raises(ValueError, match="external child"):
        compile_native_cells((bench,), "save", op)
    with pytest.raises(ValueError, match="external child"):
        compile_native_cells((dut, bench), "save", op, external_masters=(master,))
    wrong = master.model_copy(
        update={"frame": frame.model_copy(update={"evidence_sha256": "2" * 64})}
    )
    with pytest.raises(ValueError, match="frame differ"):
        compile_native_cells((bench,), "save", op, external_masters=(wrong,))
