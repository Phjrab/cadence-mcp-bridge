from collections import defaultdict
from pathlib import Path

from cadence_mcp_bridge.generic_schematic_display import prepare_sheet
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase
from cadence_mcp_bridge.schematic_readability import _electrical


def load(stem):
    path = Path(__file__).resolve().parents[2] / "docs/examples/generic-schematic" / f"{stem}.json"
    return GenericSchematicCase.model_validate_json(path.read_bytes()).definition.circuits[0]


def graph(drawing, net):
    edges = defaultdict(set)
    for s in drawing.segments:
        if s.net == net:
            edges[s.start].add(s.stop)
            edges[s.stop].add(s.start)
    return edges


def corners(drawing, net):
    return sum(
        len(n) == 2 and len({v[0] for v in n}) == len({v[1] for v in n}) == 2
        for n in graph(drawing, net).values()
    )


def test_pin_aligned_common_source_native_drain_and_local_body_tie():
    old = load("common-source-r2")
    current = load("common-source-r3")
    assert _electrical(old) == _electrical(current.model_copy(update={"name": old.name}))
    before, after = prepare_sheet(old).drawing, prepare_sheet(current).drawing
    assert [corners(before, n) for n in ("drain", "vss", "gate", "vdd")] == [6, 7, 2, 4]
    assert [corners(after, n) for n in ("drain", "vss", "gate", "vdd")] == [0, 4, 0, 0]
    assert not after.crossings
    # MOS drain directly beneath the resistor; the output branch launches at their shared tap.
    assert after.origins["MAMP"][0] + 4 == after.origins["RLOAD"][0]
    assert (0, after.ports["drain"][1]) in after.junctions
    # The bulk escapes the glyph and meets the source lead at a local T, above the rail.
    vss = graph(after, "vss")
    local = [(0, -23), (10, -23), (10, -31), (0, -31), (0, -26)]
    assert all(b in vss[a] for a, b in zip(local, local[1:], strict=False))
    assert local[-2] in after.junctions and local[-2][1] > after.ports["vss"][1]


def test_separate_body_keeps_its_own_net():
    cell = load("common-source-r3")
    device, *remaining = cell.instances
    ties = tuple(
        link.model_copy(update={"net": "vdd"}) if link.terminal == "B" else link
        for link in device.links
    )
    distinct = cell.model_copy(
        update={"instances": (device.model_copy(update={"links": ties}), *remaining)}
    )
    drawing = prepare_sheet(distinct).drawing
    x, y = drawing.origins[device.name]
    body = (x + 4, y)
    assert body in graph(drawing, "vdd") and body not in graph(drawing, "vss")
