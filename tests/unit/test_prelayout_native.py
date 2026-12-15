"""Qualified plan and detached readback for two changed stages and a held device."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.candidate_contracts import CandidateSourceTarget
from cadence_mcp_bridge.candidate_selection import CandidateGoal
from cadence_mcp_bridge.parameter_changes import ChangeBaseline
from cadence_mcp_bridge.prelayout_campaign import StageRequest, StageResult
from cadence_mcp_bridge.prelayout_native import (
    Analysis,
    PrelayoutNativeBackend,
    PrelayoutNativeBackendIdentity,
    PrelayoutNativeRegistration,
    PrelayoutNetlistReceipt,
    PrelayoutObservation,
    PrelayoutOwnedBinding,
    PrelayoutStageEnrollment,
    _ota_bench_projection,
    compile_search_candidate,
    plan_prelayout_native,
    prepare_prelayout_edit_program,
    render_prelayout_native_edits,
    verify_prelayout_netlist,
    verify_prelayout_observations,
)
from cadence_mcp_bridge.prelayout_search import (
    Device,
    DeviceFamily,
    Geometry,
    SearchDefinition,
    SearchMetric,
    SearchProposal,
    SearchVariable,
    Target,
    _expand,
    candidate_id,
)
from cadence_mcp_bridge.registered_mos_edit import MosPropertyValue
from cadence_mcp_bridge.registered_mos_sizing import (
    MosSizingBounds,
    MosSizingDimensions,
    MosSizingLength,
    MosSizingSupport,
    MosSizingTarget,
    MosSizingValues,
    RegisteredMosSizingRoute,
)
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import canonical_digest


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def length(number: str) -> MosSizingLength:
    return MosSizingLength(value=number, unit="nm")


def deck(
    mode: Analysis, *, nm_width: str = "1u", pm_length: str = "250n", load: str = "1p"
) -> bytes:
    control = "dcOp dc" if mode == "dc" else "ac ac start=1 stop=1G dec=16"
    return (
        "simulator lang=spectre\n"
        "parameters VDD=1\n"
        'include "/model/gpdk090.scs" section=NN\n'
        "subckt Amplifier vout vin vdd vss\n"
        f"NINPUT (vout vin vss vss) gpdk090_nmos1v w=({nm_width}) l=250n "
        "as=98f ad=98f ps=1.26u pd=1.26u m=(1)*(1) simM=(1)*(1)\n"
        f"PLOAD (vout vin vdd vdd) gpdk090_pmos1v w=(1u) l={pm_length} "
        "as=98f ad=98f ps=1.26u pd=1.26u m=(1)*(1) simM=(1)*(1)\n"
        "NHOLD (vout vin vss vss) gpdk090_nmos1v w=(1u) l=250n "
        "as=98f ad=98f ps=1.26u pd=1.26u m=(1)*(1) simM=(1)*(1)\n"
        "ends Amplifier\nDUT (out in vdd 0) Amplifier\n"
        f"CL (out 0) capacitor c={load}\n{control}\n"
    ).encode("ascii")


def row(value: str | None, units: str | None = None) -> MosPropertyValue:
    return MosPropertyValue(
        oa_type="string" if value is not None else None,
        oa_value=value,
        cdf_type="instData" if value is not None else None,
        cdf_units=units,
        cdf_value=value,
    )


def fixture():
    old_dc, old_ac = deck("dc"), deck("ac")
    baseline = ChangeBaseline(
        revision=RevisionBinding(
            workspace_id="test-workspace",
            design_id="test-amplifier",
            revision_id="base-revision",
            source_baseline_sha256="1" * 64,
        ),
        revision_sha256="2" * 64,
        testbench_revision_sha256="3" * 64,
        fixed_conditions_sha256="4" * 64,
        netlist_sha256=digest(old_dc),
    )
    child = RevisionBinding(
        workspace_id="test-workspace",
        design_id="test-amplifier",
        revision_id="candidate-revision",
        source_baseline_sha256="1" * 64,
        parent_revision_id="base-revision",
        parent_revision_sha256="2" * 64,
    )
    support = MosSizingSupport(
        cadence_version="6.1.5.500.15",
        pdk_release="4.6",
        pdk_identity_sha256="5" * 64,
        adapter_sha256="6" * 64,
        cdf_constraints_sha256="7" * 64,
        lifecycle="headless_wlm_v1",
        w=MosSizingBounds(
            minimum=length("100"),
            maximum=length("3000"),
            grid_step=length("50"),
            grid_origin_nm="0",
        ),
        l=MosSizingBounds(
            minimum=length("100"), maximum=length("500"), grid_step=length("50"), grid_origin_nm="0"
        ),
    )
    routes = []
    for name, master, rail in (
        ("NINPUT", "nmos1v", "vss"),
        ("PLOAD", "pmos1v", "vdd"),
        ("NHOLD", "nmos1v", "vss"),
    ):
        target = MosSizingTarget(
            instance=CandidateSourceTarget(
                instance_path=f"DUT/{name}",
                master_library="gpdk090",
                master_cell=master,
                master_view="symbol",
                property_name="w",
            ),
            netlist_path=f"DUT/{name}",
            netlist_model=f"gpdk090_{master}",
            netlist_terminals=("vout", "vin", rail, rail),
        )
        routes.append(
            RegisteredMosSizingRoute(
                baseline=baseline,
                source_library="Original",
                source_cell="Amplifier",
                testbench_cell="AmplifierTb",
                target=target,
                support=support,
                before={
                    "w": row("1u", "lengthMetric"),
                    "fw": row("1u", "lengthMetric"),
                    "l": row("250n", "lengthMetric"),
                    "m": row("1"),
                    "fingers": row("1"),
                    "as": row("98f", "areaMetric"),
                    "ad": row("98f", "areaMetric"),
                    "ps": row("1.26u", "lengthMetric"),
                    "pd": row("1.26u", "lengthMetric"),
                    "nf": row(None),
                    "model": row(f"gpdk090_{master}"),
                    "dfm": row("Minimum"),
                },
            )
        )
    registration = PrelayoutNativeRegistration(
        baseline=baseline,
        source_footprint_sha256="8" * 64,
        devices=tuple(routes),
        dc_input_sha256=digest(old_dc),
        ac_input_sha256=digest(old_ac),
    )
    assignments = {
        "DUT/PLOAD": MosSizingValues(l=length("300")),
        "DUT/NINPUT": MosSizingValues(w=length("1500")),
    }
    plan = plan_prelayout_native(registration, child, assignments)
    binding = PrelayoutOwnedBinding(
        operation_id="11111111-1111-4111-8111-111111111111",
        owned_copy_operation_id="22222222-2222-4222-8222-222222222222",
        plan_sha256=plan.plan_sha256,
        scope_sha256="9" * 64,
        owned_library="Owned",
        owned_cell="Amplifier",
        owned_view_tree_sha256="a" * 64,
        owned_bench_tree_sha256="b" * 64,
        source_preservation_sha256="c" * 64,
    )
    before = PrelayoutObservation(
        operation_id=binding.operation_id,
        plan_sha256=plan.plan_sha256,
        scope_sha256=binding.scope_sha256,
        stage="baseline",
        revision_sha256="a" * 64,
        testbench_revision_sha256="b" * 64,
        footprint_sha256="8" * 64,
        receipt_sha256="d" * 64,
        source_preservation_sha256="c" * 64,
        devices={route.target.netlist_path: route.before for route in routes},
    )
    changed = {name: props.copy() for name, props in before.devices.items()}
    for name in ("w", "fw"):
        changed["DUT/NINPUT"][name] = row("1.5u", "lengthMetric")
    changed["DUT/PLOAD"]["l"] = row("300n", "lengthMetric")
    saved = before.model_copy(
        update={
            "stage": "saved",
            "revision_sha256": "e" * 64,
            "receipt_sha256": "f" * 64,
            "devices": changed,
        }
    )
    reopened = saved.model_copy(update={"stage": "reopened", "receipt_sha256": "0" * 64})
    return registration, child, assignments, plan, binding, before, saved, reopened


def test_one_candidate_program_edits_two_different_registered_masters():
    registration, child, assignments, plan, *_ = fixture()
    assert [edit.target.netlist_path for edit in plan.edits] == ["DUT/NINPUT", "DUT/PLOAD"]
    assert plan == plan_prelayout_native(
        registration, child, dict(reversed(list(assignments.items())))
    )
    body = render_prelayout_native_edits(registration, plan)
    assert body.count(b"procedure(mcpMosWlmApply(") == 1
    assert body.count(b"procedure(mcpPrelayoutEdit") == 2
    assert b'cv~>instances row~>name=="NINPUT"' in body
    assert b'cv~>instances row~>name=="PLOAD"' in body
    assert b"NHOLD" not in body and b"dbSave(" not in body
    with pytest.raises(ValueError, match="off the registered grid"):
        plan_prelayout_native(
            registration, child, {"DUT/NINPUT": MosSizingValues(w=length("1501"))}
        )


def test_saved_and_detached_contract_rejects_sibling_and_receipt_changes():
    registration, _, _, plan, binding, before, saved, reopened = fixture()
    verify_prelayout_observations(registration, plan, binding, before, saved, reopened)
    drift = {key: props.copy() for key, props in reopened.devices.items()}
    drift["DUT/NHOLD"]["ps"] = row("1.25u", "lengthMetric")
    with pytest.raises(ValueError, match="unselected MOS"):
        verify_prelayout_observations(
            registration,
            plan,
            binding,
            before,
            saved.model_copy(update={"devices": drift}),
            reopened.model_copy(update={"devices": drift}),
        )
    with pytest.raises(ValueError, match="save/reopen identity"):
        verify_prelayout_observations(
            registration,
            plan,
            binding,
            before,
            saved,
            reopened.model_copy(update={"receipt_sha256": saved.receipt_sha256}),
        )


def test_phase_packet_pins_both_callbacks_and_owned_append_view():
    registration, _, _, plan, binding, *_ = fixture()
    packet, skill, callback = prepare_prelayout_edit_program(
        registration, plan, binding, managed_root="/vm/work/.cadence_mcp"
    )
    assert b"/vm/work/.cadence_mcp/native-mcp-v1-jobs/" in skill
    assert packet.edit_source_sha256 == digest(skill)
    assert packet.callback_source_sha256 == digest(callback)
    assert (
        packet.operation_id == binding.operation_id and packet.scope_sha256 == binding.scope_sha256
    )
    assert skill.count(b"procedure(mcpMosVerifyCallbacks(") == 1
    assert b'inst~>name=="NINPUT"' in skill and b'inst~>name=="PLOAD"' in skill
    assert b'cv~>libName=="Owned"' in skill and b'cv~>mode=="a"' in skill
    assert b"@AXES@" not in skill and b"@WORK@" not in skill
    assert b"dbSave(" not in skill and b"dbOpenCellView" not in skill
    with pytest.raises(ValueError, match="independent owned view"):
        prepare_prelayout_edit_program(
            registration,
            plan,
            binding.model_copy(update={"owned_library": "Original"}),
            managed_root="/vm/work/.cadence_mcp",
        )


@pytest.mark.parametrize("mode", ("dc", "ac"))
def test_actual_deck_requires_every_mos_and_exact_conditions(mode):
    registration, _, _, plan, binding, _, _, reopened = fixture()
    actual = deck(mode, nm_width="1500n", pm_length="300n")
    receipt = PrelayoutNetlistReceipt(
        operation_id=binding.operation_id,
        plan_sha256=plan.plan_sha256,
        scope_sha256=binding.scope_sha256,
        analysis=mode,
        reopened_receipt_sha256=reopened.receipt_sha256,
        revision_sha256=reopened.revision_sha256,
        testbench_revision_sha256=reopened.testbench_revision_sha256,
        input_sha256=digest(actual),
        receipt_sha256="1" * 64,
    )
    verify_prelayout_netlist(registration, reopened, receipt, deck(mode), actual)
    for mutation in (
        actual.replace(b"capacitor c=1p", b"capacitor c=2p"),
        actual.replace(b"(vout vin vss vss) gpdk090_nmos1v", b"(vout vin vss vdd) gpdk090_nmos1v"),
        actual.replace(b"simM=(1)*(1)", b"simM=(1)*(6)", 1),
        actual.replace(b"250n as=98f", b"250n as=100f", 1),
    ):
        with pytest.raises(ValueError):
            verify_prelayout_netlist(
                registration,
                reopened,
                receipt.model_copy(update={"input_sha256": digest(mutation)}),
                deck(mode),
                mutation,
            )


def test_ota_retarget_keeps_every_bench_row_and_control_at_its_position():
    before = ["subckt self_cascode_ota_17mos VDD VSS inn inp out", "ends self_cascode_ota_17mos"]
    dut = "DUT (vdd 0 inn inp out) self_cascode_ota_17mos"
    others = [
        "VSUP (vdd 0) vsource dc=1 type=dc",
        "VINN (inn 0) vsource dc=500m mag=-500m",
        "VINP (inp 0) vsource dc=500m mag=500m",
        "CL (out 0) capacitor c=0.000000000001",
    ]
    options = ["simulatorOptions options temp=27"]
    baseline = before + [dut] + others + options
    retarget = before + others + [dut] + options
    assert _ota_bench_projection(retarget) == baseline
    assert _ota_bench_projection(before + others[::-1] + [dut] + options) != baseline
    assert _ota_bench_projection(before + others + options + [dut]) != baseline
    wrong = [line.replace("mag=-500m", "mag=500m") for line in retarget]
    assert _ota_bench_projection(wrong) != baseline


def test_search_join_recompiles_group_ratio_and_preserves_finite_points():
    registration, child, _, direct_plan, *_ = fixture()
    original = Geometry(w_nm=1000, fw_nm=1000, l_nm=250, m=1, fingers=1)
    narrow = original.model_copy(update={"w_nm": 1500, "fw_nm": 1500})
    longer = original.model_copy(update={"l_nm": 300})
    families = {}
    devices = {}
    points = {}
    for route in registration.devices:
        name = route.target.netlist_path.split("/")[-1]
        group = "input" if name == "NINPUT" else "load"
        target = longer if name == "PLOAD" else narrow
        family = DeviceFamily(
            model=route.target.netlist_model,
            lifecycle_sha256=route.support.adapter_sha256,
            constraints_sha256=route.support.cdf_constraints_sha256,
            observed=(original, target),
        )
        family_name = f"family-{name.lower()}"
        families[family_name] = family
        devices[name] = Device(
            family=family_name,
            group=group,
            terminals=route.target.netlist_terminals,
            before=original,
        )
        points[route.target.netlist_path] = tuple(
            MosSizingDimensions(w=length(str(v.w_nm)), l=length(str(v.l_nm)), m=1)
            for v in family.observed
        )
    variables = []
    for name, device, initial, final, axis in (
        ("input-width", "NINPUT", 1000, 1500, "w_nm"),
        ("load-length", "PLOAD", 250, 300, "l_nm"),
    ):
        variables.append(
            SearchVariable(
                name=name,
                axis=axis,
                levels=(initial, final),
                baseline=initial,
                targets=(Target(device=device),),
                initial_direction=1,
                op_key="slope",
                expected_effect="test perturbation",
                risk="test",
            )
        )
    definition = SearchDefinition(
        circuit_id="test-amplifier",
        source_sha256=registration.baseline.revision_sha256,
        conditions_sha256=registration.baseline.fixed_conditions_sha256,
        families=families,
        devices=devices,
        variables=tuple(variables),
        metrics=(
            SearchMetric(
                name="output",
                phase="dc",
                unit="V",
                meaningful_change=0.01,
                goal=CandidateGoal(metric_id="output", unit="V", objective="maximize"),
            ),
        ),
    )
    values = {"input-width": 1500, "load-length": 300}
    proposal = SearchProposal(
        candidate_id=candidate_id(definition, values),
        values=values,
        edits=_expand(definition, values),
        parent_id="base",
        evidence_sha256="d" * 64,
        reason="test",
        expected_effect="test",
        risk="test",
    )
    with pytest.raises(ValueError, match="discrete points lack"):
        compile_search_candidate(registration, child, definition, proposal)
    registered = PrelayoutNativeRegistration.model_validate(
        {**dict(registration), "discrete_points": points}
    )
    candidate = compile_search_candidate(registered, child, definition, proposal)
    assert candidate.edits == direct_plan.edits
    with pytest.raises(ValueError, match="expanded proposal"):
        compile_search_candidate(
            registered, child, definition, proposal.model_copy(update={"edits": proposal.edits[:1]})
        )
    with pytest.raises(ValueError, match="registered discrete geometry"):
        plan_prelayout_native(registered, child, {"DUT/NINPUT": MosSizingValues(w=length("1550"))})


def test_native_stage_lookup_never_spends_and_submit_reuses_original_claim(tmp_path: Path):
    request = StageRequest(
        operation_id="11111111-1111-4111-8111-111111111111",
        campaign_id="22222222-2222-4222-8222-222222222222",
        definition_sha256="a" * 64,
        conditions_sha256="b" * 64,
        phase="geometry",
        predecessors=(),
        candidate=SearchProposal(
            candidate_id="point-one",
            values={"width": 1000},
            edits=(),
            parent_id="root",
            evidence_sha256="c" * 64,
            reason="fixture",
            expected_effect="fixture",
            risk="fixture",
        ),
    )
    enrolled = PrelayoutStageEnrollment(
        operation_id=request.operation_id,
        campaign_id=request.campaign_id,
        request_sha256=canonical_digest(request),
        phase=request.phase,
        scope_sha256="d" * 64,
        runner_sha256="e" * 64,
        plan_sha256="f" * 64,
    )

    class Transport:
        permitted = False
        current = None
        dispatches = 0

        def preflight(self, enrollment, observed):
            assert enrollment == enrolled and observed == request
            return self.permitted

        def lookup(self, enrollment, observed):
            assert enrollment == enrolled and observed == request
            return self.current

        def submit_once(self, enrollment, observed):
            assert enrollment == enrolled and observed == request
            self.dispatches += 1
            self.current = StageResult(
                operation_id=request.operation_id,
                request_sha256=canonical_digest(request),
                status="UNKNOWN",
                reason="dispatch reply lost",
            )
            return self.current

    transport = Transport()
    identity = PrelayoutNativeBackendIdentity(
        campaign_policy_sha256="8" * 64,
        resource_domain_sha256="9" * 64,
        operator_context_sha256="a" * 64,
    )
    store = AnalysisStore(tmp_path / "journal.sqlite")
    backend = PrelayoutNativeBackend(identity, store, transport)
    stable = backend.binding_sha256
    assert not backend.available(request)
    assert not store.path.exists()
    backend.enroll(request, enrolled)
    backend.enroll(request, enrolled)
    with pytest.raises(ValueError, match="cannot be replaced"):
        backend.enroll(request, enrolled.model_copy(update={"scope_sha256": "0" * 64}))
    reopened = PrelayoutNativeBackend(identity, store, transport)
    assert reopened.binding_sha256 == stable == backend.binding_sha256
    later = request.model_copy(
        update={"operation_id": "33333333-3333-4333-8333-333333333333", "phase": "dc_op"}
    )
    reopened.enroll(
        later,
        enrolled.model_copy(
            update={
                "operation_id": later.operation_id,
                "phase": later.phase,
                "request_sha256": canonical_digest(later),
            }
        ),
    )
    assert reopened.binding_sha256 == stable == backend.binding_sha256
    assert backend.lookup(request).status == "UNKNOWN"
    assert backend.submit(request).status == "UNKNOWN"
    assert transport.dispatches == 0
    transport.permitted = True
    assert backend.submit(request).reason == "dispatch reply lost"
    assert reopened.lookup(request) == reopened.submit(request)
    assert transport.dispatches == 1
    fresh_store = AnalysisStore(tmp_path / "reviewed.sqlite")
    automatic = PrelayoutNativeBackend(
        identity, fresh_store, transport, reviewed={request.operation_id: enrolled}
    )
    assert not automatic.available(later)
    assert not fresh_store.path.exists()
    assert automatic.available(request)
    assert automatic.lookup(request) == reopened.lookup(request)
    assert transport.dispatches == 1
    conflicting = PrelayoutNativeBackend(
        identity,
        fresh_store,
        transport,
        reviewed={request.operation_id: enrolled.model_copy(update={"scope_sha256": "0" * 64})},
    )
    with pytest.raises(ValueError, match="cannot be replaced"):
        conflicting.available(request)
    with pytest.raises(ValueError, match="different stage inputs"):
        backend.lookup(request.model_copy(update={"phase": "dc_op"}))
