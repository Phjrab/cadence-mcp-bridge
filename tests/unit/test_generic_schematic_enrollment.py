"""Prospective registration and grant binding from an isolated host receipt chain."""

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4, uuid5

import pytest
from test_generic_schematic_evidence import CS, EXAMPLES
from test_generic_schematic_workflow import FixtureSite

from cadence_mcp_bridge import generic_schematic_enrollment as enrollment
from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.designs import DesignProfile
from cadence_mcp_bridge.generic_schematic_cli import SchematicCatalog
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase, execute
from cadence_mcp_bridge.native_registration import prepared
from cadence_mcp_bridge.prelayout_retained import ReportLeaf, leaf_bytes


def leaf(path):
    return ReportLeaf(path=path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def save(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return leaf(path)


class FixtureWithDecks(FixtureSite):
    def file(self, name, content):
        if name == "dc.scs":
            content = CS
        if name == "ac.scs":
            content = CS.replace(
                b"dcOp dc\ndcOpInfo info what=oppoint where=rawfile",
                b"ac ac start=1000 stop=1000000 dec=4 annotate=status",
            )
        return super().file(name, content)


@pytest.fixture
def campaign(tmp_path):
    example = EXAMPLES / "common-source-r2.json"
    case = GenericSchematicCase.model_validate_json(example.read_bytes())
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    receiver = tmp_path / "stop.py"
    receiver.write_text("raise AssertionError('unexpected fixture dispatch')", encoding="ascii")
    site = save(
        tmp_path / "site.json",
        dict(
            schema_version=1,
            evidence_root=str(evidence),
            runtime_sha256="1" * 64,
            receiver=leaf(receiver).model_dump(mode="json"),
            bindings=[leaf(receiver).model_dump(mode="json")],
            design_library="LIB",
            model_include="/models/gpdk.scs",
        ),
    )
    catalog = SchematicCatalog(
        schema_version=1,
        site=site,
        journal=tmp_path / "fixture.sqlite",
        cases={"test": leaf(example)},
    )
    physical = FixtureWithDecks(evidence)
    physical.model_include = "/models/gpdk.scs"
    physical.identity_sha256 = site.sha256
    original = execute(case, physical, AnalysisStore(catalog.journal), stop_after="netlist")
    assert original["evidence_verified"] == ["save", "reopen", "netlist"]
    source = enrollment.RegistrationSite.model_validate_json(
        json.dumps(
            dict(
                native_operation_id=str(uuid4()),
                design_id="fixture",
                analysis_id="fixture-dc",
                measurement_id="bias",
                result_reservation_bytes=4194304,
                source_cell="/test/Lib/" + case.definition.bench,
                source_state="/test/seed",
                source_cell_sha256="2" * 64,
                source_state_sha256="3" * 64,
                input_sha256=leaf(evidence / "dc.scs").sha256,
                libraries=[dict(name="Lib", path="/test/Lib")],
            )
        )
    )
    return catalog, case, source, original


@pytest.mark.parametrize("mode", ["dc", "ac"])
def test_prepare_uses_original_mode_and_is_idempotent(campaign, tmp_path, mode):
    catalog, case, source, original = campaign
    deck = leaf(tmp_path / "evidence" / (mode + ".scs"))
    source = source.model_copy(
        update={"input_sha256": deck.sha256, "analysis_id": "fixture-" + mode}
    )
    output = tmp_path / "prepared"
    packet = enrollment.prepare(catalog, "test", mode, source, output)
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    assert set(before) == {"reader.json", "probe.json", "preparation.json"}
    assert enrollment.prepare(catalog, "test", mode, source, output) == packet
    assert before == {p.name: p.read_bytes() for p in output.iterdir()}
    assert (
        packet.original == deck and packet.netlist_receipt_sha256 == original["receipts"]["netlist"]
    )
    assert packet.stage_operation_id == str(uuid5(UUID(case.operation_id), "solve_" + mode))
    assert packet.probe.validation_request.values == ()
    assert packet.probe.inputs.analysis == mode
    if mode == "dc":
        assert packet.collector_signals == ("/XCORE/MAMP:id", "/vout")
        assert [n.selector for n in packet.reader.nodes] == ["/vout"]
    else:
        assert packet.collector_signals == ("/vin", "/vout")
        assert packet.reader.transfer.positive_input == packet.reader.nodes[0].logical_id
        assert packet.reader.transfer.positive_output == packet.reader.nodes[1].logical_id
    other = source.model_copy(update={"native_operation_id": str(uuid4())})
    with pytest.raises(ValueError, match="different contents"):
        enrollment.prepare(catalog, "test", mode, other, output)
    assert before == {p.name: p.read_bytes() for p in output.iterdir()}


def test_nested_dc_voltages_keep_v1_and_use_top_level_stock_probe_in_v2():
    case = GenericSchematicCase.model_validate_json(
        (EXAMPLES / "repeated-bridge.json").read_bytes()
    )
    (dc,) = case.definition.analyses
    picks = tuple(sorted({s for rule in case.rules for s in rule.signals}))
    assert len(picks) == 4 and all(s.startswith("/XARRAY/") for s in picks)
    for version, expected in [(1, list(picks)), (2, ["/lower"])]:
        reader = enrollment._stock_reader(case, dc, "bias", picks, version)
        assert [node.selector for node in reader.nodes] == expected


def test_prepare_rejects_another_deck_or_bench_before_output(campaign, tmp_path):
    catalog, _, source, _ = campaign
    output = tmp_path / "rejected"
    ac = leaf(tmp_path / "evidence/ac.scs")
    for changes, reason in [
        ({"input_sha256": ac.sha256}, "original input"),
        ({"source_cell": "/other/Cell"}, "testbench"),
    ]:
        with pytest.raises(ValueError, match=reason):
            enrollment.prepare(catalog, "test", "dc", source.model_copy(update=changes), output)
    assert not output.exists()


@pytest.fixture
def stock(campaign, tmp_path, monkeypatch):
    catalog, case, source, _ = campaign
    packet = enrollment.prepare(catalog, "test", "dc", source, tmp_path / "prepared")
    profile = DesignProfile.model_validate_json(
        json.dumps(
            dict(
                schema_version=1,
                design_id=source.design_id,
                environment_id="test",
                pdk_adapter_id="test",
                binding=dict(
                    library="Lib",
                    cell=case.definition.bench,
                    view="schematic",
                    ade=dict(kind="ade_l", state="state1"),
                ),
                allowed_analyses=["dc"],
                allowed_variables=[],
                allowed_measurements=["bias"],
                allowed_corners=["nn"],
                protected_source=True,
                work_copy_policy="owned_copy_only",
            )
        )
    )
    designs = Mock()
    designs.profile.return_value = profile
    designs.variable_set.return_value = None
    designs.analyses_for.return_value = [
        SimpleNamespace(analysis="dc", analysis_id=source.analysis_id)
    ]
    environment = SimpleNamespace(
        host=SimpleNamespace(hostname="fixture", user="fixture"),
        paths=SimpleNamespace(
            workspace_root="/test", managed_root="/test/managed", protected_roots=[]
        ),
    )
    ctx = SimpleNamespace(
        contracts=SimpleNamespace(designs=designs, environment=environment),
        binding=SimpleNamespace(runner_sha256=None),
    )
    # Use the actual stock parser and the same typed fingerprints produced by its host stage.
    _, ade, deck_sha = prepared(ctx, packet.probe)
    model = dict(path="/models/gpdk.scs", file_sha256="4" * 64)
    ade.update(
        source_tree_sha256=source.source_cell_sha256,
        ade_state_tree_sha256=source.source_state_sha256,
        model_includes=[dict(model, section="NN")],
    )
    libraries = [dict(name="Lib", path="/test/Lib", tree_sha256="5" * 64)]
    observation = dict(
        schema_version=1,
        status="REGISTRATION_FINGERPRINTS_PREPARED_NOT_AUTHORIZED",
        source_cell=source.source_cell,
        source_state=source.source_state,
        libraries=libraries,
        model_files=[model],
        ade=ade,
        baseline_input_sha256=deck_sha,
        operator_uid=500,
        helper_sha256="6" * 64,
        execution_authorized=False,
        new_simulations=0,
        new_reservations=0,
    )
    route = dict(
        design_id=source.design_id,
        analysis_id=source.analysis_id,
        analysis="dc",
        source_cell=source.source_cell,
        source_state=source.source_state,
        ade=ade,
        libraries=libraries,
        model_files=[model],
        variables=[],
        reader=packet.reader.model_dump(mode="json"),
    )
    compiled = save(tmp_path / "compiled.json", dict(routes=[route]))
    manifest = save(
        tmp_path / "manifest.json",
        dict(registration_sha256=compiled.sha256, files={"provider.py": {"sha256": "7" * 64}}),
    )
    ctx.binding.runner_sha256 = manifest.sha256
    installed = enrollment.InstalledStock(
        context=enrollment.ContextPin(
            settings=tmp_path / "settings", context_id="test", context_sha256="8" * 64
        ),
        runtime_manifest=manifest,
        compiled_registration=compiled,
        observation=save(tmp_path / "observation.json", observation),
        runtime_loader=save(tmp_path / "loader.json", {}),
        jobs_root="/test/managed/jobs",
    )
    monkeypatch.setattr(enrollment.ContextPin, "resolve", lambda _: ctx)
    planner = Mock(spec=["plan"])
    planner.plan = AsyncMock(return_value=SimpleNamespace(plan_sha256="9" * 64))
    monkeypatch.setattr(enrollment, "NativeOperationService", lambda _: planner)
    return catalog, packet, installed, planner, ctx


def test_bind_plans_without_submit_and_reuses_original_enrollment(stock, tmp_path):
    catalog, packet, installed, planner, _ = stock
    packet = enrollment.PreparedSolve.model_validate_json(
        (tmp_path / "prepared/preparation.json").read_bytes()
    )
    out = tmp_path / "enrolled"
    bound = enrollment.bind(catalog, "test", packet, installed, out)
    assert not catalog.solves
    stages = bound.solves["test"]
    assert set(stages) == {"solve_dc"}
    solve = enrollment.SolveEnrollment.model_validate_json(leaf_bytes(stages["solve_dc"]))
    collector = enrollment.CollectorEnrollment.model_validate_json(leaf_bytes(solve.collector))
    assert collector.case_sha256 == solve.case_sha256 == packet.case_sha256
    assert (
        collector.native_operation_id
        == solve.submission.operation_id
        == packet.source.native_operation_id
    )
    assert collector.plan_sha256 == solve.submission.expected_plan_sha256 == "9" * 64
    assert solve.diagnostic_input == packet.original
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    assert set(before) == {"catalog.json", "collector.json", "solve.json"}
    assert enrollment.bind(bound, "test", packet, installed, out) == bound
    assert {p.name: p.read_bytes() for p in out.iterdir()} == before
    assert planner.plan.await_count == 2
    with pytest.raises(ValueError, match="different enrollment"):
        enrollment.bind(bound, "test", packet, installed, tmp_path / "other")
    assert not (tmp_path / "other").exists()


@pytest.mark.parametrize(
    "mismatch", ["receipt", "observation", "profile", "ambiguous", "reader", "runtime"]
)
def test_bind_rejects_mixed_proofs_even_with_locally_valid_hashes(stock, tmp_path, mismatch):
    catalog, packet, installed, planner, ctx = stock
    observation = json.loads(leaf_bytes(installed.observation))
    compiled = json.loads(leaf_bytes(installed.compiled_registration))
    if mismatch == "receipt":
        packet = packet.model_copy(update={"netlist_receipt_sha256": "f" * 64})
    elif mismatch == "observation":
        observation["baseline_input_sha256"] = "f" * 64
    elif mismatch == "profile":
        # Two agreeing inputs must still match the stock parser's profile.
        observation["ade"]["design_profile_sha256"] = "f" * 64
        compiled["routes"][0]["ade"]["design_profile_sha256"] = "f" * 64
    elif mismatch == "ambiguous":
        compiled["routes"] *= 2
    elif mismatch == "reader":
        compiled["routes"][0]["reader"]["nodes"][0]["selector"] = "/other"
    registration = save(tmp_path / "alternate-registration.json", compiled)
    manifest = save(
        tmp_path / "alternate-manifest.json",
        dict(registration_sha256=registration.sha256, files={"provider.py": {"sha256": "7" * 64}}),
    )
    ctx.binding.runner_sha256 = "f" * 64 if mismatch == "runtime" else manifest.sha256
    installed = installed.model_copy(
        update=dict(
            compiled_registration=registration,
            runtime_manifest=manifest,
            observation=save(tmp_path / "alternate-observation.json", observation),
        )
    )
    with pytest.raises(ValueError, match="differs|expected one"):
        enrollment.bind(catalog, "test", packet, installed, tmp_path / "rejected")
    planner.plan.assert_not_awaited()
    assert not (tmp_path / "rejected").exists()


def test_denied_grant_does_not_publish_any_enrollment(stock, tmp_path):
    catalog, packet, installed, planner, _ = stock
    planner.plan.side_effect = ValueError("fixture operator grant denied")
    with pytest.raises(ValueError, match="grant denied"):
        enrollment.bind(catalog, "test", packet, installed, tmp_path / "denied")
    assert not (tmp_path / "denied").exists()
    assert not catalog.solves


def test_changed_original_after_prepare_is_rejected_before_grant_lookup(stock, tmp_path):
    catalog, packet, installed, planner, _ = stock
    packet.original.path.write_bytes(CS + b"// changed after capture\n")
    with pytest.raises(ValueError):
        enrollment.bind(catalog, "test", packet, installed, tmp_path / "changed")
    planner.plan.assert_not_awaited()
    assert not (tmp_path / "changed").exists()


def test_one_native_operation_cannot_pay_for_both_dc_and_ac(stock, tmp_path):
    catalog, dc, installed, planner, _ = stock
    bound = enrollment.bind(catalog, "test", dc, installed, tmp_path / "original")
    original_leaf = bound.solves["test"]["solve_dc"]
    original_bytes = leaf_bytes(original_leaf)
    ac_source = dc.source.model_copy(
        update={
            "analysis_id": "fixture-ac",
            "input_sha256": leaf(tmp_path / "evidence/ac.scs").sha256,
        }
    )
    ac = enrollment.prepare(bound, "test", "ac", ac_source, tmp_path / "prepared-ac")
    assert ac.source.native_operation_id == dc.source.native_operation_id
    assert ac.stage_operation_id != dc.stage_operation_id and ac.original != dc.original
    with pytest.raises(ValueError, match="native operation is already bound"):
        enrollment.bind(bound, "test", ac, installed, tmp_path / "duplicate")
    assert planner.plan.await_count == 1
    assert leaf_bytes(original_leaf) == original_bytes
    assert not (tmp_path / "duplicate").exists()
