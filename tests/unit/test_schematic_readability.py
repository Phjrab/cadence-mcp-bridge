"""Drawing and native-program regressions for the R0 schematic writer."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from test_m2_inverter import fixture as inverter_fixture
from test_research_bench import _definition, _plans
from test_research_circuit import payload

from cadence_mcp_bridge.research_bench import render_research_bench
from cadence_mcp_bridge.research_circuit import Circuit, ResearchCircuit
from cadence_mcp_bridge.schematic_readability import (
    Readability,
    ReadableStyle,
    Segment,
    StageSlot,
    SymbolFrame,
    plan_readable,
    prepare_readable_circuit,
    render_routes,
    wire_spans,
)
from cadence_mcp_bridge.schematic_readability_checks import check_drawing
from cadence_mcp_bridge.variable_contracts import canonical_digest


def fixture() -> tuple[Circuit, Readability]:
    cell = ResearchCircuit.model_validate_json(json.dumps(payload(inverter_fixture()[0]))).circuits[
        0
    ]
    path = Path(__file__).parents[2] / "docs/examples/research/inverter-readability.synthetic.json"
    profile = Readability.model_validate_json(path.read_bytes())
    return cell, profile


def test_inverter_connectivity_after_display_change_and_readonly_checker() -> None:
    cell, profile = fixture()
    first = plan_readable(cell, profile)
    styled = prepare_readable_circuit(cell, profile)
    check_drawing(styled, profile, first)
    assert first == plan_readable(styled, profile)
    assert first.screen_fit and not first.details
    assert first.origins["MP"][1] > first.origins["MN"][1]
    assert first.ports["vin"][0] < first.ports["vout"][0]
    assert len(first.segments) > len(cell.ports)
    with pytest.raises(ValueError, match="geometry digest"):
        render_routes(styled)
    # Synthetic evidence tests native program generation only, never a live receipt.
    obs = tuple(
        f.model_copy(update={"evidence_sha256": canonical_digest(f)}) for f in profile.symbols
    )
    styled = prepare_readable_circuit(cell, profile.model_copy(update={"symbols": obs}))
    draw, check = render_routes(styled)
    assert sum(s.startswith("rdWire(") for s in draw) == len(first.segments)
    assert sum(s.startswith("rdCheckGeometry(") for s in check) == 1
    assert sum(s.startswith("rdContact(") for s in check) == 8
    assert all("rdWire(" not in c and "dbSave" not in c for c in check)
    # The cached geometry cannot be poisoned via mutable result dictionaries.
    first.origins["MP"] = (100, 100)
    assert plan_readable(cell, profile).origins["MP"] != (100, 100)


def test_foreign_crossings_shorts_and_stale_plans_rejected() -> None:
    cell, profile = fixture()
    drawing = plan_readable(cell, profile)
    first = drawing.segments[0]
    corrupt = drawing.model_copy(
        update={"segments": (*drawing.segments, first.model_copy(update={"net": "vin"}))}
    )
    with pytest.raises(ValueError):
        check_drawing(cell, profile, corrupt)
    with pytest.raises(ValueError):
        check_drawing(cell, profile, drawing.model_copy(update={"segments": drawing.segments[:-1]}))
    corrupt = drawing.model_copy(
        update={"segments": (*drawing.segments, Segment(net="vout", start=(0, 0), stop=(5, 3)))}
    )
    with pytest.raises(ValueError, match="diagonal"):
        check_drawing(cell, profile, corrupt)
    with pytest.raises(ValueError, match="slots"):
        plan_readable(cell, profile.model_copy(update={"slots": profile.slots[:1]}))
    bad_profile = profile.model_copy(update={"style": ReadableStyle(clearance=2, grid="0.0625")})
    assert plan_readable(cell, bad_profile).semantic_sha256 == drawing.semantic_sha256
    assert canonical_digest(plan_readable(cell, bad_profile)) != canonical_digest(drawing)


def test_large_stacked_schematic_has_legible_group_tiles() -> None:
    cell, profile = fixture()
    p, n = cell.instances[1], cell.instances[0]
    instances = tuple(
        i.model_copy(update={"name": f"{i.name}{k}"}) for k in range(16) for i in (p, n)
    )
    cell = cell.model_copy(update={"instances": instances})
    slots = tuple(
        StageSlot(instance=i.name, group=f"stage{k // 2}", column=k // 2, row=k % 2)
        for k, i in enumerate(instances)
    )
    profile = profile.model_copy(
        update={"slots": slots, "style": ReadableStyle(viewport_px=(640, 480))}
    )
    drawing = plan_readable(cell, profile)
    assert len(drawing.origins) == 32
    assert not drawing.screen_fit and drawing.details
    assert all(
        v.pixels_per_tick * profile.style.text_height >= profile.style.min_text_px
        for v in drawing.details
    )
    assert drawing.overview.pixels_per_tick * profile.style.text_height <= profile.style.max_text_px


def test_bench_normal_generation_and_reopen_use_real_wire_functions() -> None:
    definition = _definition()
    bench = next(c for c in definition.circuits if c.name == definition.bench)

    def frame(name: str, pins: list[tuple[str, int, int, str]]) -> SymbolFrame:
        return SymbolFrame.model_validate_json(
            json.dumps(
                {
                    "master": name,
                    "bbox": [-8, -8, 8, 8],
                    "evidence_sha256": sha256(name.encode()).hexdigest(),
                    "pins": [
                        {"terminal": term, "at": [x, y], "side": side} for term, x, y, side in pins
                    ],
                }
            )
        )

    pins = [("PLUS", 0, 8, "top"), ("MINUS", 0, -8, "bottom")]
    profile = Readability(
        symbols=(
            frame(
                "@owned/Dut/symbol",
                [
                    ("vin", -8, 0, "left"),
                    ("vout", 8, 0, "right"),
                    ("vdd", 0, 8, "top"),
                    ("vss", 0, -8, "bottom"),
                ],
            ),
            *(frame(f"analogLib/{name}/symbol", pins) for name in ("vdc", "vpulse", "cap")),
        ),
        slots=tuple(
            StageSlot(instance=name, group="bench", column=c, row=r)
            for name, c, r in (("DUT", 1, 1), ("VDD", 0, 0), ("VIN", 0, 1), ("CL", 2, 1))
        ),
        label_nets=("gnd!",),
    )
    styled = prepare_readable_circuit(bench, profile)
    definition = definition.model_copy(
        update={"circuits": tuple(styled if c == bench else c for c in definition.circuits)}
    )
    plan, dut = _plans(definition)
    source, cdf = inverter_fixture()
    rendered = render_research_bench(
        plan,
        dut,
        {source.cdf_frame_sha256: cdf},
        expected_plan_sha256=canonical_digest(plan),
        owned_library_path="/owned/test",
    )
    assert "rdWire(cv list(" in rendered.generate
    assert rendered.reopen.count("rdCheckGeometry(cv list(") == 1
    assert "rdWire(cv list(" not in rendered.reopen and "dbSave(" not in rendered.reopen


def test_native_line_splits_preserve_only_exact_same_net_and_track() -> None:
    edge = Segment(net="vout", start=(2, 0), stop=(2, 12))
    a = edge.model_copy(update={"start": (2, 7)})
    b = edge.model_copy(update={"start": (2, 7), "stop": (2, 0)})
    assert wire_spans([a, b]) == wire_spans([edge])
    for changed in (b.model_copy(update={"net": "vin"}), b.model_copy(update={"stop": (2, 1)})):
        assert wire_spans([a, changed]) != wire_spans([edge])
    with pytest.raises(ValueError, match="overlap"):
        wire_spans([a, b.model_copy(update={"start": (2, 8)})])


def test_detached_shape_projection_rejects_false_junction_and_stale_label() -> None:
    from cadence_mcp_bridge.schematic_readability_checks import verify_native_shape_rows

    cell, profile = fixture()
    profile = profile.model_copy(update={"style": ReadableStyle(grid="1")})
    drawing = plan_readable(cell, profile)
    rows = []

    def point(xy: tuple[int, int]) -> str:
        return f"({xy[0]} {xy[1]})"

    for s in drawing.segments:
        pts = f"({point(s.start)} {point(s.stop)})"
        rows.append(f'READABLE_SHAPE|FIGURE|"{s.net}"|"line"|"wire"|"drawing"|{pts}|{pts}')
    for x, y in drawing.junctions:
        rows.append(
            'READABLE_SHAPE|FIGURE|nil|"ellipse"|"wire"|"drawing"|'
            f'(({x - 0.5} {y - 0.5}) ({x + 0.5} {y + 0.5}))|nil'
        )
    for label in drawing.labels:
        net = label.segment.net
        rows.append(
            f'READABLE_SHAPE|LABEL|"{net}"|"wire"|"label"|"{net}"|{point(label.at)}|'
            f'"{label.justify}"|2|("line" "{net}")'
        )
    assert verify_native_shape_rows(rows, profile, drawing)["labels"] == len(drawing.labels)
    with pytest.raises(ValueError, match="junction"):
        verify_native_shape_rows(
            [*rows, 'READABLE_SHAPE|FIGURE|nil|"ellipse"|"wire"|"drawing"|((99 99) (101 101))|nil'],
            profile,
            drawing,
        )
    with pytest.raises(ValueError, match="labels"):
        verify_native_shape_rows(rows[:-1], profile, drawing)
