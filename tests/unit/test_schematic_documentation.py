"""Synthetic host previews and reserved label bounds. No native session is required."""

import json
import sys
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree import ElementTree as ET

import pytest

from cadence_mcp_bridge._schematic_documentation import (
    CLEARANCE,
    GATE,
    PIN,
    DocumentationDrawing,
    plan_documentation,
    read_sheet,
)
from cadence_mcp_bridge.research_circuit import Circuit
from cadence_mcp_bridge.schematic_readability import (
    Drawing,
    Readability,
    StageSlot,
    main,
    plan_readable,
    wire_spans,
)
from cadence_mcp_bridge.schematic_readability_checks import check_preview_geometry
from cadence_mcp_bridge.schematic_readability_preview import (
    documentation_svg,
    preview_svg,
    render_check,
    write_documentation,
)

EXAMPLES = Path(__file__).parents[2] / "docs/examples"
INVERTER = EXAMPLES / "research/inverter.synthetic.json"
PROFILE = EXAMPLES / "research/inverter-readability.synthetic.json"
SVG = "{http://www.w3.org/2000/svg}"


def case(name: str) -> bytes:
    if name == "inverter":
        return INVERTER.read_bytes()
    return (EXAMPLES / f"generic-schematic/{name}.json").read_bytes()


def redraw(
    raw: bytes, reference: bytes | None = None, profile: Readability | None = None
) -> tuple[DocumentationDrawing, ET.Element]:
    sheet = read_sheet(raw, None)
    previous = read_sheet(reference, None) if reference else None
    plan = plan_documentation(
        sheet,
        profile or sheet.readability or Readability.model_validate_json(PROFILE.read_bytes()),
        previous,
    )
    return plan, ET.fromstring(documentation_svg(sheet, plan))


def device(root: ET.Element, name: str) -> ET.Element:
    group = root.find(f".//{SVG}g[@id='device-{name}']")
    assert group is not None
    return group


def test_geometry_preview_regression_and_opt_in_api() -> None:
    raw = json.loads(case("inverter"))["circuits"][0]
    cell = Circuit.model_validate_json(json.dumps(raw))
    profile = Readability.model_validate_json(PROFILE.read_bytes())
    native = plan_readable(cell, profile)
    before = preview_svg(cell, profile, native, native.overview)
    assert sha256(before.encode()).hexdigest() == (
        "85ebb9385e5b18e1fa03006ffe6bc3973e30aa08a8800b63eadcc6806c0d3e02"
    )
    doc = preview_svg(cell, profile, native, native.overview, style="documentation")
    assert "Documentation redraw from definition" in doc
    assert native == plan_readable(cell, profile)
    assert before == preview_svg(cell, profile, native, native.overview, style="geometry")
    assert any(s.net == "vdd" and s.start[1] < native.origins["MP"][1] for s in native.segments)


@pytest.mark.parametrize("name", ["inverter", "common-source", "current-mirror", "track-hold"])
def test_drawing_json_svg_and_rail_invariants(name: str, tmp_path: Path) -> None:
    raw = case(name)
    folder = tmp_path / "sheet"
    profile = Readability.model_validate_json(PROFILE.read_bytes()) if name == "inverter" else None
    result = write_documentation(folder, raw, profile=profile)
    assert not result["unverified"]
    plan = DocumentationDrawing.model_validate_json(
        (folder / "documentation.drawing.json").read_bytes()
    )
    check_preview_geometry(plan, CLEARANCE)
    root = ET.parse(folder / "000-overview.svg").getroot()
    assert root.get("font-family") == "system-ui, sans-serif"
    assert len(root.findall(f"{SVG}defs/{SVG}marker")) == 1
    assert all(
        e.tag.removeprefix(SVG)
        in {"svg", "title", "rect", "defs", "marker", "path", "line", "g", "circle", "text"}
        for e in root.iter()
    )
    assert all("style" not in e.attrib and "href" not in e.attrib for e in root.iter())
    colors = {c for e in root.iter() for attr in ("stroke", "fill") if (c := e.get(attr))}
    assert colors <= {"currentColor", "none", "white", "#008ba8"}
    header = root.findtext(SVG + "text")
    assert header and "Documentation redraw from definition" in header
    assert sha256(raw).hexdigest() == plan.definition_sha256 and plan.definition_sha256 in header
    assert not plan.changed and not plan.compensation
    degree = Counter((s.net, p) for s in plan.segments for p in (s.start, s.stop))
    assert {p for (_, p), count in degree.items() if count >= 3} == set(plan.junctions)
    assert not set(plan.crossings) & set(plan.junctions)
    assert {
        (int(dot.attrib["cx"]), -int(dot.attrib["cy"]))
        for dot in root.findall(f"{SVG}g/{SVG}circle")
    } == set(plan.junctions)
    lines = root.findall(f"{SVG}g/{SVG}g/{SVG}line")
    for s, line in zip(plan.segments, lines, strict=True):
        x, y = s.start
        u, v = s.stop
        assert (x == u) != (y == v)
        assert [int(line.attrib[k]) for k in ("x1", "y1", "x2", "y2")] == [x, -y, u, -v]
        assert (float(line.attrib["stroke-width"]) > 2.5) == (y == v == plan.rails.get(s.net))
    for net, y in plan.rails.items():
        assert all(y > p[1] if net == "vdd" else y < p[1] for p in plan.origins.values())
    with pytest.raises(FileExistsError):
        write_documentation(folder, raw, profile=profile)


def test_inverter_symbols_rounding_and_single_body_caption() -> None:
    plan, root = redraw(case("inverter"))
    assert plan.ports["vin"][0] < plan.origins["MN"][0] < plan.ports["vout"][0]
    assert plan.origins["MP"][0] == plan.origins["MN"][0]
    assert plan.origins["MP"][1] > plan.origins["MN"][1]
    for name, sign, rail in (("MN", -1, "vss"), ("MP", 1, "vdd")):
        x, y = plan.origins[name]
        assert any(s.net == rail and s.start == (x, y + sign * PIN) for s in plan.segments)
        group = device(root, name)
        arrow = group.find(SVG + "line")
        assert arrow is not None and arrow.get("marker-end") == "url(#arrow)"
        assert arrow.get("y1") == arrow.get("y2") == str(-24 * sign)
        assert (int(arrow.attrib["x2"]) - int(arrow.attrib["x1"])) * sign < 0
        assert (group.find(SVG + "circle") is not None) == (name == "MP")
        path = group.find(SVG + "path")
        assert path is not None and "M-24 -30 V30 M-34 -21 V21 M-72 0" in path.attrib["d"]
        assert (
            sum(s.start in [(x, y - PIN), (x, y + PIN), (x - GATE, y)] for s in plan.segments) == 3
        )
    text = " ".join(root.itertext())
    assert "W/L 0.12/0.10 µm" in text and "W/L 0.35/0.10 µm" in text
    assert text.count("Body ties") == 1 and "MN to vss" in text and "MP to vdd" in text
    assert not any(" A" in (n.text or "") for n in plan.annotations)


def test_mirror_one_horizontal_gate_wire_and_distant_tag() -> None:
    plan, root = redraw(case("current-mirror"))
    assert set(plan.rails) == {"vss"}
    assert len({y for _, y in plan.origins.values()}) == 1
    x, y = plan.origins["MREF"]
    u, _ = plan.origins["MLOW"]
    assert "scale(-1 1)" in device(root, "MREF").attrib["transform"]
    assert "scale" not in device(root, "MLOW").attrib["transform"]
    assert ("reference", 0, y, x + GATE, u - GATE) in wire_spans(plan.segments)
    assert len(plan.labels) == 1
    label = plan.labels[0]
    assert label.segment.net == "reference"
    assert label.segment.start == (plan.origins["MHIGH"][0] - GATE, y)
    assert label.at == label.segment.stop
    assert label.at[0] - label.bounds[2] >= 15


def test_passives_and_input_colors_only() -> None:
    plan, root = redraw(case("common-source"))
    assert plan.origins["RLOAD"][0] == plan.origins["MAMP"][0]
    assert plan.origins["CLOAD"][0] > plan.origins["MAMP"][0]
    assert "L-12" in ET.tostring(device(root, "RLOAD"), encoding="unicode")
    assert "M-18 -6 H18 M-18 6 H18" in ET.tostring(device(root, "CLOAD"), encoding="unicode")
    assert {"10 kΩ", "100 fF"} <= {e.text for e in root.iter(SVG + "text")}
    assert [e.text for e in root.iter() if e.get("fill") == "#008ba8"] == ["gate"]
    assert not any(e.get("stroke") == "#008ba8" for e in root.iter())
    track, _ = redraw(case("track-hold"))
    assert "vdd" not in track.rails and "PSW to vdd" in track.caption


def synthetic_ota() -> tuple[bytes, Readability]:
    """A made-up OTA using the synthetic inverter's MOS model and round dimensions."""
    templates = json.loads(case("inverter"))["circuits"][0]["instances"]
    instances: list[dict[str, Any]] = []
    slots = []
    for name, group, row, col, kind, drain, gate, source in (
        ("PA", "Mirror", 0, 0, "pmos", "sense", "sense", "vdd"),
        ("PB", "Mirror", 0, 1, "pmos", "out", "sense", "vdd"),
        ("NA", "Pair", 1, 0, "nmos", "sense", "in_a", "tail"),
        ("NB", "Pair", 1, 1, "nmos", "out", "in_b", "tail"),
        ("NT", "Tail", 2, 0, "nmos", "tail", "bias", "vss"),
    ):
        template = templates[0 if kind == "nmos" else 1]
        geometry = dict(
            template["geometry"],
            w={"value": "2", "unit": "um"},
            fw={"value": "2", "unit": "um"},
            length={"value": "1", "unit": "um"},
        )
        nets = {"D": drain, "G": gate, "S": source, "B": "vss" if kind == "nmos" else "vdd"}
        instances.append(
            dict(
                template,
                name=name,
                geometry=geometry,
                links=[{"terminal": pin, "net": net} for pin, net in nets.items()],
            )
        )
        slots.append(StageSlot(instance=name, group=group, row=row, column=col))
    instances[-1]["branch_current_a"] = "0.00001"
    for name, group, col in (("CC", "Compensation", 2), ("CF", "Feedback", 3)):
        instances.append(
            {
                "name": name,
                "kind": "capacitor",
                "capacitance_f": "1e-12",
                "links": [{"terminal": "PLUS", "net": "out"}, {"terminal": "MINUS", "net": "in_a"}],
            }
        )
        slots.append(StageSlot(instance=name, group=group, row=1, column=col))
    profile = Readability.model_validate_json(PROFILE.read_bytes()).model_copy(
        update={"slots": tuple(slots), "mirrored_y": ("NB",), "schema_version": 3}
    )
    raw = json.dumps(
        {
            "name": "SyntheticOTA",
            "instances": instances,
            "nets": ["vdd", "vss", "sense", "in_a", "in_b", "tail", "bias", "out"],
            "ports": [
                {"name": name, "net": name, "direction": "output" if name == "out" else "input"}
                for name in ("in_a", "in_b", "bias", "out")
            ],
        }
    ).encode()
    return raw, profile


def test_synthetic_ota_tail_feedback_bias_and_compensation(tmp_path: Path) -> None:
    raw, profile = synthetic_ota()
    plan, root = redraw(raw, profile=profile)
    assert not plan.unverified
    x, y = plan.origins["NA"]
    u, v = plan.origins["NB"]
    tx, ty = plan.origins["NT"]
    assert y == v and tx * 2 == x + u and ty < y
    assert plan.origins["CF"][1] < ty
    assert plan.compensation == ("CC",)
    assert device(root, "CC").get("stroke") == "#008ba8"
    assert device(root, "CF").get("stroke") is None
    assert device(root, "NT").get("stroke") is None
    assert plan.orientations["PA"] == "MY" and plan.orientations["PB"] == "R0"
    bias = next(label for label in plan.labels if label.segment.net == "bias")
    assert bias.segment.start == (tx - GATE, ty)
    assert any(e.text == "bias" and e.get("fill") == "#008ba8" for e in root.iter())
    assert any(n.name == "NT" and n.text == "10 µA" for n in plan.annotations)
    folder = tmp_path / "ota"
    write_documentation(folder, raw, profile=profile)
    svg = (folder / "000-overview.svg").read_text(encoding="utf-8")
    table = json.loads((folder / "values.json").read_bytes())
    assert table["definition_sha256"] == plan.definition_sha256
    assert table["values"][4]["branch_current_a"] == "0.00001"
    assert table["values"][4]["source"] == "instances[4]"
    assert "0.00001" not in svg and "W/L 2.00/1.00 µm" in svg


def test_reference_diff_is_electrical_and_matches_by_instance_name() -> None:
    raw = case("inverter")
    data = json.loads(raw)
    devices = data["circuits"][0]["instances"]
    devices.reverse()
    devices[0]["links"].reverse()
    devices[0]["placement"]["origin"]["x"] = "0"
    devices[0]["geometry"]["source"]["reference"] = "synthetic inverter"
    plan, _ = redraw(raw, json.dumps(data).encode())
    assert not plan.changed
    devices[0]["geometry"]["multiplier"] = 2
    plan, root = redraw(raw, json.dumps(data).encode())
    assert plan.changed == ("MP",)
    assert device(root, "MP").get("stroke") == "#008ba8"
    assert device(root, "MN").get("stroke") is None
    devices[1]["links"][-1]["net"] = "vdd"
    plan, _ = redraw(raw, json.dumps(data).encode())
    assert set(plan.changed) == {"MN", "MP"}


@pytest.mark.parametrize("fault", ["missing", "unknown", "ambiguous"])
def test_unresolved_terminal_is_reported_and_never_wired(fault: str) -> None:
    data = json.loads(case("inverter"))
    links = data["circuits"][0]["instances"][0]["links"]
    if fault == "missing":
        links.pop(2)
    elif fault == "unknown":
        links[2]["net"] = "undeclared"
    else:
        links.append({"terminal": "S", "net": "vdd"})
    plan, root = redraw(json.dumps(data).encode())
    assert "MN.S" in plan.unverified
    assert "MN.S" in " ".join(root.itertext())
    x, y = plan.origins["MN"]
    assert all((x, y - PIN) not in (s.start, s.stop) for s in plan.segments)
    assert "vss" not in plan.rails
    with pytest.raises(ValueError):
        Circuit.model_validate_json(json.dumps(data["circuits"][0]))


def test_unpaired_gate_without_a_port_is_not_a_bias_connection() -> None:
    data = json.loads(case("common-source"))
    sheet = data["definition"]["circuits"][0]
    sheet["ports"] = [p for p in sheet["ports"] if p["net"] != "gate"]
    plan, _ = redraw(json.dumps(data).encode())
    assert "MAMP.G" in plan.unverified
    assert all(s.net != "gate" for s in plan.segments)


def test_json_geometry_audit_rejects_overlaps_diagonals_and_close_detours() -> None:
    plan, _ = redraw(case("common-source"))

    def reject(data: dict[str, Any], message: str) -> None:
        drawing = DocumentationDrawing.model_validate_json(json.dumps(data))
        with pytest.raises(ValueError, match=message):
            check_preview_geometry(drawing, CLEARANCE)

    data = json.loads(plan.model_dump_json())
    a, b, c, d = data["labels"][0]["bounds"]
    data["annotations"][0]["bounds"] = [a, b, c, d]
    reject(data, "label boxes")
    data = json.loads(plan.model_dump_json())
    data["segments"][0].update(start=[a, b], stop=[a + 1, b + 1])
    reject(data, "diagonal")
    for gap in (0, 14):
        data["segments"][0].update(start=[a, d + gap], stop=[c, d + gap])
        reject(data, "label/wire")
    data["segments"][0].update(start=[a, d + 15], stop=[c, d + 15])
    check_preview_geometry(DocumentationDrawing.model_validate_json(json.dumps(data)), CLEARANCE)
    cell = Circuit.model_validate_json(json.dumps(json.loads(case("inverter"))["circuits"][0]))
    profile = Readability.model_validate_json(PROFILE.read_bytes())
    native = Drawing.model_validate_json(plan_readable(cell, profile).model_dump_json())
    check_preview_geometry(native)


def test_cli_optional_render_and_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "redraw"
    monkeypatch.setitem(sys.modules, "cairosvg", None)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "preview",
            str(INVERTER),
            str(PROFILE),
            "--cell",
            "Dut",
            "--preview-style",
            "documentation",
            "--reference",
            str(INVERTER),
            "--preview-dir",
            str(folder),
        ],
    )
    main()
    result = json.loads(capsys.readouterr().out)
    assert "skipped" in result["render_check"] and "CairoSVG" in result["render_check"]
    assert not (folder / "000-overview.png").exists()
    assert not result["unverified"]
    table = json.loads((folder / "values.json").read_bytes())
    assert table["values"][0]["geometry"]["w"] == {"value": "120", "unit": "nm"}
    assert "120 nm" not in (folder / "000-overview.svg").read_text(encoding="utf-8")
    fake = SimpleNamespace(svg2png=lambda **kwargs: b"invalid")
    monkeypatch.setitem(sys.modules, "cairosvg", fake)
    svg = (folder / "000-overview.svg").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="invalid PNG"):
        render_check(svg, folder / "bad.png")
    # Also exercise binary output on CI hosts without the optional library.
    header = bytes.fromhex("89504e470d0a1a0a")
    fake.svg2png = lambda **kwargs: header
    assert render_check(svg, folder / "check.png") == "passed"
    assert (folder / "check.png").read_bytes() == header


def test_real_render_when_available(tmp_path: Path) -> None:
    _, root = redraw(case("inverter"))
    path = tmp_path / "preview.png"
    status = render_check(ET.tostring(root, encoding="unicode"), path)
    if status.startswith("skipped"):
        pytest.skip(status)
    assert status == "passed"
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


@pytest.mark.parametrize("name", ["inverter", "common-source", "current-mirror", "track-hold"])
def test_published_redraw_matches_source_terminals_values_and_v4(name: str) -> None:
    from cadence_mcp_bridge._schematic_documentation import check_documentation_links, value_table

    # The gallery pins the exact LF bytes of each tracked public input.
    raw = case(name).replace(b"\r\n", b"\n")
    sheet = read_sheet(raw, None)
    profile = sheet.readability or Readability.model_validate_json(PROFILE.read_bytes())
    source = json.loads(raw)
    circuit = source.get("definition", source)["circuits"][0]
    prior = Circuit.model_validate_json(json.dumps(circuit))
    baseline = plan_readable(prior, profile)
    default = preview_svg(prior, profile, baseline, baseline.overview)
    if name == "inverter":
        assert default == (EXAMPLES / "documentation/inverter-geometry.svg").read_text("utf8")
    drawing = plan_documentation(sheet, profile)
    assert not drawing.unverified
    svg = documentation_svg(sheet, drawing)
    assert svg == (EXAMPLES / f"documentation/{name}.svg").read_text("utf8")
    root = ET.fromstring(svg)
    for part in sheet.instances:
        glyph = device(root, part.name)
        assert ("scale(-1 1)" in glyph.attrib["transform"]) == (
            drawing.orientations[part.name] == "MY"
        )
        if part.kind in {"pmos", "nmos"}:
            pmos = part.kind == "pmos"
            assert (glyph.find(SVG + "circle") is not None) == pmos
            arrow = glyph.find(SVG + "line")
            assert arrow is not None and arrow.get("y1") == ("-24" if pmos else "24")
            assert (int(arrow.attrib["x1"]) > int(arrow.attrib["x2"])) == pmos
    exact = json.loads(json.dumps(value_table(sheet)))["values"]
    assert len(exact) == len(circuit["instances"])
    for entry, part in zip(exact, circuit["instances"], strict=True):
        assert entry["name"] == part["name"]
        for key in ("resistance_ohm", "capacitance_f"):
            assert (key in part) == (key in entry)
            if key in part:
                # The numeric validator may expand exponent notation. Compare exactly.
                assert Decimal(entry[key]) == Decimal(part[key])
        if "geometry" in part:
            for key in ("w", "length", "multiplier", "fingers"):
                assert entry["geometry"][key] == part["geometry"][key]
            body = next(link["net"] for link in part["links"] if link["terminal"] == "B")
            assert any(
                part["name"] in phrase.split(" to ")[0].split("/")
                and phrase.endswith(" to " + body)
                for phrase in drawing.caption.split("Body ties connect ")[1].rstrip(".").split(", ")
            )
    assert all(
        port.net in drawing.rails
        or port.name in drawing.ports
        or any(tag.segment.net == port.net for tag in drawing.labels)
        or f" to {port.net}" in drawing.caption
        for port in sheet.ports
    )
    if name != "inverter":
        for version in (4, 5, 6):
            updated = profile.model_copy(update={"schema_version": version})
            assert plan_documentation(sheet, updated) == drawing
    assert prior == Circuit.model_validate_json(json.dumps(circuit))
    assert default == preview_svg(prior, profile, plan_readable(prior, profile), baseline.overview)
    disconnected = drawing.model_copy(update={"segments": drawing.segments[1:]})
    with pytest.raises(ValueError, match="terminal mismatch"):
        check_documentation_links(sheet, disconnected)
