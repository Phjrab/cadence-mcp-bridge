"""Synthetic new-work defaults, including concrete writer output and retained identities."""

import json
from decimal import Decimal
from hashlib import sha256

import pytest
from mcp import Client
from test_generic_schematic_workflow import experiment as experiment
from test_m2_inverter import fixture as inverter
from test_personal_draw_oa import _site
from test_research_bench import _definition, _plans
from test_schematic_readability import fixture

from cadence_mcp_bridge.__main__ import main
from cadence_mcp_bridge.design_rules import LAYOUT, POWER, SCHEMATIC
from cadence_mcp_bridge.generic_schematic_display import declared_symbol_frame
from cadence_mcp_bridge.layout_review import drawing_review
from cadence_mcp_bridge.library_visibility import check_visibility
from cadence_mcp_bridge.personal_draw import compile_plan
from cadence_mcp_bridge.personal_registration import Refused, sha
from cadence_mcp_bridge.research_adapters import ResearchMosBlockRequest, prepare_mos_block
from cadence_mcp_bridge.research_bench import BenchNetlistConditions
from cadence_mcp_bridge.research_circuit import ResearchCircuit
from cadence_mcp_bridge.research_generation_preparation import (
    ResearchGenerationPreparationRequest,
    prepare_research_generation,
)
from cadence_mcp_bridge.runtime_context import OperatorService
from cadence_mcp_bridge.schematic_defaults import RoutingError, plan_new_sheets
from cadence_mcp_bridge.schematic_readability import SymbolContact, SymbolFrame
from cadence_mcp_bridge.server import create_server
from cadence_mcp_bridge.variable_contracts import canonical_digest


def frames() -> tuple[SymbolFrame, ...]:
    _, profile = fixture()
    mos = tuple(
        f.model_copy(update={"evidence_sha256": canonical_digest(f)}) for f in profile.symbols
    )
    port = SymbolFrame(
        master="basic/iopin/symbol",
        bbox=(-1, -1, 1, 1),
        pins=(SymbolContact(terminal="P", at=(0, 0), side="left"),),
        evidence_sha256="a" * 64,
    )
    primitives = tuple(
        SymbolFrame(
            master=f"analogLib/{key}/symbol",
            bbox=(-8, -8, 8, 8),
            pins=(
                SymbolContact(terminal="PLUS", at=(0, 8), side="top"),
                SymbolContact(terminal="MINUS", at=(0, -8), side="bottom"),
            ),
            evidence_sha256="b" * 64,
        )
        for key in ("vdc", "vpulse", "cap")
    )
    return (
        *mos,
        port,
        *(declared_symbol_frame(c) for c in _definition().circuits if c.symbol),
        *primitives,
    )


def test_new_plan_routes_dut_and_bench_and_rechecks_native_wires() -> None:
    definition = _definition()
    original = definition.model_dump_json()
    request = ResearchMosBlockRequest(
        definition=definition,
        expected_binding=definition.binding,
        expected_definition_sha256=canonical_digest(definition),
        output_library="OwnedBlock",
        measured_symbols=frames(),
        include_bench=True,
    )
    result = prepare_mos_block(
        ResearchMosBlockRequest.model_validate_json(request.model_dump_json())
    )
    assert result.wiring_mode == "routed"
    assert set(result.wiring_by_cell.values()) == {"routed"}
    assert result.plan.definition_sha256 != result.input_definition_sha256
    source, frame = inverter()
    conditions = BenchNetlistConditions(
        parameters={"m2_vin": "0"},
        includes=(),
        analyses=(("dc", "maxiters=150"),),
        fixed_top_level=("global 0",),
    )
    prepared = prepare_research_generation(
        ResearchGenerationPreparationRequest(
            **request.model_dump(),
            owned_library_path="/owned/OwnedBlock",
            conditions=conditions,
            expected_conditions_sha256=canonical_digest(conditions),
            expected_plan_sha256=result.plan_sha256,
            evidence_sha256=(source.cdf_frame_sha256,),
        ),
        {source.cdf_frame_sha256: frame},
    )
    assert prepared.manifest.wiring_by_cell == result.wiring_by_cell
    assert (
        sha256(prepared.files["definition.private.json"]).hexdigest()
        == result.plan.definition_sha256
    )
    assert prepared.files["save-program.private"].count(b"rdWire(cv list(") > 8
    assert (
        b"m2Wire(cv inst "
        not in prepared.files["save-program.private"].split(b"procedure(m2BlockRun")[-1]
    )
    assert prepared.files["reopen-program.private"].count(b"rdCheckGeometry(cv list(") == 3
    assert definition.model_dump_json() == original
    routed = ResearchCircuit.model_validate_json(prepared.files["definition.private.json"])
    assert plan_new_sheets(routed, ()) == routed
    with pytest.raises(RoutingError, match="cannot replace"):
        plan_new_sheets(routed, (), mode="label_only")


def test_missing_or_ambiguous_measurements_do_not_fall_back() -> None:
    definition = _definition()
    catalog = frames()
    for subset, reason in (
        ((), "measured geometry"),
        (catalog[:2] + catalog[3:], "iopin"),
        (catalog[:3], "@owned"),
        (catalog + catalog, "Duplicate"),
    ):
        with pytest.raises(RoutingError, match=reason):
            plan_new_sheets(definition, subset)
    bad = catalog[0].model_copy(update={"pins": catalog[0].pins[:-1]})
    with pytest.raises(RoutingError, match="terminal names"):
        plan_new_sheets(definition, (bad, *catalog[1:]))
    with pytest.raises(ValueError, match="binding or digest"):
        prepare_mos_block(
            ResearchMosBlockRequest(
                definition=definition,
                expected_binding=definition.binding,
                expected_definition_sha256="0" * 64,
                output_library="OwnedBlock",
            )
        )


def test_legacy_hashes_and_explicit_stubs() -> None:
    definition = _definition()
    bench, dut = _plans(definition)
    assert [canonical_digest(x) for x in (definition, bench, dut)] == [
        "3ac17940f9c3d12454eb3fa61f217febfbdbdaa4f60c1d46721e55f4524c2cd9",
        "d369b29c70d2b312b1fba6ed84970b85ca10b6cb5593024d68862063eeec3c5d",
        "5ce3c5b57b6438c620222c211b0a1ed429770cd9da1e6b012358b26e954b24eb",
    ]
    request = ResearchMosBlockRequest(
        definition=definition,
        expected_binding=definition.binding,
        expected_definition_sha256=canonical_digest(definition),
        output_library=dut.output_library,
        wiring_mode="label_only",
    )
    result = prepare_mos_block(request)
    assert result.plan == dut and result.wiring_mode == "label_only"


def test_topology_and_missing_pair_coverage() -> None:
    site, plan = _site()
    spec = site["drawing"]
    spec["nets"].update({n: "signal" for n in ("Tail", "I", "J", "D1", "D2", "Rail")})
    spec["instances"] = {}
    for name, gate, drain, source in (
        ("X", "I", "D1", "Tail"),
        ("Y", "J", "D2", "Tail"),
        ("U", "D1", "D1", "Rail"),
        ("V", "D1", "D2", "Rail"),
    ):
        spec["instances"][name] = dict(
            role="device",
            variant="Unit",
            access=[
                dict(terminal=k, net=v)
                for k, v in dict(G=gate, D=drain, S=source, B=source).items()
            ],
        )
    spec["symmetry"] = [dict(first="Y", second="X")]
    plan.update(devices=[], pins=[], routes=[], vias=[])
    review = drawing_review(site, plan, {})
    assert [p["kind"] for p in review["candidates"]] == ["current_mirror", "differential_pair"]
    assert "symmetry" not in review["candidates"][1]["unregistered"]
    assert review["checks"]["symmetry"]["status"] == "partial"
    assert review["checks"]["clock"]["status"] == "not_evaluated"
    assert len(review["warnings"]) >= 5
    site["design_review"] = {"omissions": {"clock": "Continuous-time cell"}}
    assert drawing_review(site, plan, {})["checks"]["clock"]["status"] == "omitted"
    site["design_review"]["omissions"]["clock"] = " "
    with pytest.raises(Refused, match="omission"):
        drawing_review(site, plan, {})


@pytest.mark.parametrize("role", ["supply", "ground"])
def test_rail_metrics_from_valid_drawing(role: str) -> None:
    site, plan = _site()
    spec = site["drawing"]
    spec["nets"]["N"] = role
    del spec["pins"]["Stop"]
    plan["pins"] = plan["pins"][:1]
    plan["pins"][0]["box"] = [5, 5, 7, 7]
    site["drawing_bindings"]["spec_sha256"] = sha(spec)
    result = compile_plan(site, plan)
    assert result["placement"]["max_symmetry_error_dbu"] is None
    rail = result["design_review"]["rails"]["N"]
    assert rail["length_dbu"] == 28 and rail["min_width_dbu"] == 2
    assert rail["via_count"] == 1 and rail["segment_sum_ohm"] is None
    assert rail["sharing"]["status"] == "not_evaluated"
    site["design_review"] = dict(
        domains={"A": "analog", "B": "digital"}, sheet_ohms={"Low": "0.1", "High": "0.2"}
    )
    second = compile_plan(site, plan)
    assert second["geometry_sha256"] == result["geometry_sha256"]
    rail = second["design_review"]["rails"]["N"]
    assert Decimal(rail["segment_sum_ohm"]) == Decimal("2.1")
    assert rail["sharing"]["shared_length_dbu"] == 0
    # Feed at an extension, shared until the nearer load at x=6.
    plan["routes"][0]["points"][0] = [2, 6]
    plan["pins"][0]["box"] = [1, 5, 3, 7]
    review = compile_plan(site, plan)["design_review"]
    assert review["rails"]["N"]["sharing"]["shared_segments"] == [
        dict(layer="Low", start=[2, 6], end=[6, 6])
    ]
    assert "analog_digital_shared_segments" in review["warnings"]
    assert review["current_capacity"] == "UNVERIFIED"
    del site["design_review"]["sheet_ohms"]["High"]
    partial = compile_plan(site, plan)["design_review"]["rails"]["N"]
    assert partial["segment_sum_ohm"] is None and partial["layers"]["Low"]["segment_sum_ohm"]


def test_ordinary_library_and_all_views_required() -> None:
    views = {"Core/schematic", "Bench/schematic", "Core/symbol"}
    data = dict(
        session="ordinary",
        library="Demo",
        resolved_paths=["/owned/Demo"],
        views=sorted(views),
        revision_sha256="c" * 64,
    )

    def check(**updates):
        return check_visibility("Demo", "/owned/Demo", views, "c" * 64, data | updates)

    assert check().status == "visible"
    assert check(session="job").status == check(revision_sha256="d" * 64).status == "unverified"
    assert check(resolved_paths=["/other"]).status == "conflict"
    assert check(views=["Core/schematic"]).status == "missing_views"
    missing = check(resolved_paths=[])
    assert missing.status == "unregistered" and "DEFINE Demo" in missing.guidance
    assert "/owned" not in missing.model_dump_json()


async def test_design_rules_are_installed_resources() -> None:
    server = create_server(OperatorService(None))
    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        plan = next(t for t in tools if t.name == "cadence_layout_plan")
        assert LAYOUT in plan.description and POWER in plan.description
        for uri in (SCHEMATIC, LAYOUT, POWER):
            assert uri in server.instructions
            doc = (await client.read_resource(uri)).contents[0].text
            assert doc.startswith("# ") and len(doc) > 800


def test_generic_case_planning_writes_a_fresh_routed_file(tmp_path, experiment, capsys):
    case, _, _ = experiment
    data = case.model_dump(mode="json")
    catalog = {}
    for cell in data["definition"]["circuits"]:
        profile = cell.pop("readability")
        for frame in [*profile["symbols"], profile["port_symbol"]]:
            if frame:
                catalog[frame["master"]] = frame
    source = tmp_path / "input.json"
    symbols = tmp_path / "measured.json"
    output = tmp_path / "new.json"
    source.write_text(json.dumps(data))
    symbols.write_text(json.dumps(list(catalog.values())))
    args = ["schematic", "plan", "--case", str(source), "--output", str(output)]
    assert main(args) == 2 and not output.exists()
    assert "measured geometry" in capsys.readouterr().out
    assert main([*args, "--symbols", str(symbols)]) == 0
    assert json.loads(capsys.readouterr().out)["wiring_mode"] == "routed"
    existing = output.read_bytes()
    assert all(c["readability"] for c in json.loads(existing)["definition"]["circuits"])
    assert main([*args, "--symbols", str(symbols)]) == 2
    assert output.read_bytes() == existing and json.loads(source.read_bytes()) == data
