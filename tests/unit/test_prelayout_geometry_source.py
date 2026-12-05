"""Rebuild a complete multi-device geometry import from immutable local source files."""

import hashlib
import json
from pathlib import Path

import pytest
from test_prelayout_native import deck, fixture

from cadence_mcp_bridge.operator_operations import OperationRejected
from cadence_mcp_bridge.prelayout_campaign import StageRequest
from cadence_mcp_bridge.prelayout_geometry_source import (
    GeometryModeSource,
    GeometrySource,
    GeometryTerminal,
    RetainedGeometryTransport,
    _AppliedValues,
    _static_topology,
)
from cadence_mcp_bridge.prelayout_native import PrelayoutStageEnrollment, compile_search_candidate
from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.prelayout_search import (
    SearchDefinition,
    SearchProposal,
    _expand,
    candidate_id,
)
from cadence_mcp_bridge.variable_contracts import canonical_digest


def put(path, data):
    raw = (
        data
        if isinstance(data, bytes)
        else (
            data.model_dump_json().encode()
            if hasattr(data, "model_dump_json")
            else json.dumps(data, sort_keys=True).encode()
        )
    )
    path.write_bytes(raw)
    return ReportLeaf(path=path, sha256=hashlib.sha256(raw).hexdigest())


def source_files(tmp_path):
    registration, child, _, plan, binding, before, saved, reopened = fixture()
    support = registration.devices[0].support
    families = {}
    devices = {}
    for route in registration.devices:
        name = route.target.netlist_path.rsplit("/", 1)[-1]
        group = "input" if name == "NINPUT" else "load"
        family = route.target.instance.master_cell
        families[family] = dict(
            model=route.target.netlist_model,
            lifecycle_sha256=support.adapter_sha256,
            constraints_sha256=support.cdf_constraints_sha256,
            w_bounds=support.w.model_dump(mode="json"),
            l_bounds=support.l.model_dump(mode="json"),
            multipliers=[1],
            fingers=[1],
        )
        devices[name] = dict(
            family=family,
            group=group,
            terminals=list(route.target.netlist_terminals),
            before=dict(w_nm=1000, fw_nm=1000, l_nm=250, fingers=1, m=1),
        )

    def variable(name, axis, levels, device):
        return dict(
            name=name,
            axis=axis,
            levels=levels,
            baseline=levels[0],
            targets=[dict(device=device)],
            initial_direction=1,
            op_key="test-op",
            expected_effect="fixture",
            risk="fixture",
        )

    definition = SearchDefinition.model_validate_json(
        json.dumps(
            dict(
                circuit_id="fixture-amplifier",
                source_sha256=registration.baseline.revision_sha256,
                conditions_sha256=registration.baseline.fixed_conditions_sha256,
                families=families,
                devices=devices,
                variables=[
                    variable("input-w", "w_nm", [1000, 1500], "NINPUT"),
                    variable("load-l", "l_nm", [250, 300], "PLOAD"),
                ],
                metrics=[dict(phase="ac", name="gain-db", unit="dB", meaningful_change=0.01)],
            )
        )
    )
    values = {"input-w": 1500, "load-l": 300}
    proposal = SearchProposal(
        candidate_id=candidate_id(definition, values),
        values=values,
        edits=_expand(definition, values),
        parent_id="baseline",
        evidence_sha256="1" * 64,
        reason="test",
        expected_effect="test",
        risk="test",
    )
    assert compile_search_candidate(registration, child, definition, proposal) == plan
    request = StageRequest(
        operation_id=binding.operation_id,
        campaign_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        definition_sha256=canonical_digest(definition),
        conditions_sha256=definition.conditions_sha256,
        candidate=proposal,
        phase="geometry",
        predecessors=(),
    )
    enrollment = PrelayoutStageEnrollment(
        request_sha256=canonical_digest(request),
        campaign_id=request.campaign_id,
        phase="geometry",
        scope_sha256=binding.scope_sha256,
        runner_sha256="9" * 64,
        plan_sha256=plan.plan_sha256,
        operation_id=request.operation_id,
    )

    def write(name, data):
        return put(tmp_path / name, data)

    preservation = write("preservation", b'{"fixture":"frozen-before-and-after"}')
    binding = binding.model_copy(update={"source_preservation_sha256": preservation.sha256})

    def phase(name, snapshot, prev):
        payload = snapshot.model_dump(mode="json", exclude={"receipt_sha256"})
        payload.update(
            status="SUCCEEDED",
            previous_receipt_sha256=prev,
            source_preservation_sha256=preservation.sha256,
        )
        return write(name, payload)

    before_ref = phase("before", before, None)
    saved_ref = phase("saved", saved, before_ref.sha256)
    reopened_ref = phase("reopened", reopened, saved_ref.sha256)
    modes = {}
    for mode in ("ac", "dc"):
        source_input = write("base-" + mode, deck(mode))
        actual = write("updated-" + mode, deck(mode, nm_width="1500n", pm_length="300n"))
        receipt = write(
            mode + "-receipt",
            dict(
                operation_id=binding.operation_id,
                scope_sha256=binding.scope_sha256,
                plan_sha256=plan.plan_sha256,
                status="SUCCEEDED",
                analysis=mode,
                input_sha256=actual.sha256,
                previous_receipt_sha256=reopened_ref.sha256,
                reopened_receipt_sha256=reopened_ref.sha256,
                revision_sha256=reopened.revision_sha256,
                testbench_revision_sha256=reopened.testbench_revision_sha256,
            ),
        )
        modes[mode] = GeometryModeSource(
            original_input=source_input, candidate_input=actual, receipt=receipt
        )
    terminal = GeometryTerminal(
        status="VERIFIED",
        operation_id=binding.operation_id,
        owned_copy_operation_id=binding.owned_copy_operation_id,
        request_sha256=enrollment.request_sha256,
        scope_sha256=binding.scope_sha256,
        plan_sha256=plan.plan_sha256,
        runner_sha256=enrollment.runner_sha256,
        registration_sha256=canonical_digest(registration),
        child_sha256=canonical_digest(child),
        binding_sha256=canonical_digest(binding),
        source_preservation_sha256=preservation.sha256,
        baseline_receipt_sha256=before_ref.sha256,
        saved_receipt_sha256=saved_ref.sha256,
        reopened_receipt_sha256=reopened_ref.sha256,
        dc_receipt_sha256=modes["dc"].receipt.sha256,
        ac_receipt_sha256=modes["ac"].receipt.sha256,
    )
    source = GeometrySource(
        request=write("request", request),
        enrollment=write("enrollment", enrollment),
        registration=write("registration", registration),
        child=write("child", child),
        binding=write("binding", binding),
        preservation=preservation,
        baseline=before_ref,
        saved=saved_ref,
        reopened=reopened_ref,
        dc=modes["dc"],
        ac=modes["ac"],
        terminal=write("complete", terminal),
    )
    return definition, request, enrollment, source


def test_round_trip_verifies_original_receipts_and_never_dispatches(tmp_path: Path):
    d, r, e, s = source_files(tmp_path)
    t = RetainedGeometryTransport(d, {r.operation_id: s})
    files = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert t.preflight(e, r)
    result = t.lookup(e, r)
    assert result == t.submit_once(e, r)
    assert (
        result.source_execution_id == r.operation_id
        and result.artifact_sha256 == canonical_digest(s)
    )
    for phase in ("ac", "dc_op"):
        v = RetainedGeometryTransport(d, {r.operation_id: s}).analysis_evidence(
            r.operation_id, phase
        )
        assert (
            v.candidate_id == r.candidate.candidate_id
            and v.conditions_sha256 == d.conditions_sha256
        )
        assert v.geometry_artifact_sha256 == result.artifact_sha256
        registration, _, _, _, _, _, saved, _ = fixture()
        assert v.applied_device_values_sha256 == canonical_digest(
            _AppliedValues(devices=saved.devices)
        )
        assert v.electrical_topology_sha256 == _static_topology(registration, deck(v.analysis))
        assert v.diagnostic_input_sha256 == (s.ac if phase == "ac" else s.dc).candidate_input.sha256
        assert (v.saved_revision_sha256, v.testbench_revision_sha256) == ("e" * 64, "b" * 64)
    other = e.model_copy(update={"runner_sha256": "1" * 64})
    with pytest.raises(ValueError, match="another enrolled request"):
        t.lookup(other, r)
    assert RetainedGeometryTransport(d, {}).lookup(e, r) is None
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == files
    with pytest.raises(ValueError, match="cannot execute"):
        RetainedGeometryTransport(d, {}).submit_once(e, r)
    # Even if the file is replaced later, this process holds the original proof.
    s.saved.path.write_bytes(b"wrong")
    assert t.lookup(e, r) == result
    with pytest.raises(OperationRejected):
        RetainedGeometryTransport(d, {r.operation_id: s}).preflight(e, r)


def test_cache_projection_tracks_full_reopened_rows_and_actual_bench_topology():
    registration, _, _, _, _, before, saved, _ = fixture()
    assert canonical_digest(_AppliedValues(devices=before.devices)) != canonical_digest(
        _AppliedValues(devices=saved.devices)
    )
    assert _static_topology(registration, deck("dc", nm_width="1500n")) == _static_topology(
        registration, deck("dc", nm_width="1u")
    )
    assert _static_topology(registration, deck("dc", load="2p")) != _static_topology(
        registration, deck("dc")
    )


@pytest.mark.parametrize(
    "corruption",
    [
        "swapped-modes",
        "missing-success",
        "foreign-edge",
        "rewritten-deck",
        "old-unknown",
        "saved-alias",
    ],
)
def test_repinned_invalid_custody_cannot_promote_to_analysis(tmp_path, corruption):
    d, r, e, s = source_files(tmp_path)
    terminal = json.loads(s.terminal.path.read_bytes())
    if corruption == "swapped-modes":
        s = s.model_copy(update={"dc": s.ac, "ac": s.dc})
        terminal["dc_receipt_sha256"], terminal["ac_receipt_sha256"] = (
            terminal["ac_receipt_sha256"],
            terminal["dc_receipt_sha256"],
        )
    elif corruption == "old-unknown":
        terminal["status"] = "OUTCOME_UNKNOWN"
    elif corruption == "saved-alias":
        s = s.model_copy(update={"reopened": s.saved})
        terminal["reopened_receipt_sha256"] = s.saved.sha256
    else:
        raw = json.loads(s.dc.receipt.path.read_bytes())
        mode = s.dc
        if corruption == "missing-success":
            raw["status"] = "UNKNOWN"
        elif corruption == "foreign-edge":
            raw["previous_receipt_sha256"] = "7" * 64
        elif corruption == "rewritten-deck":
            actual = put(
                tmp_path / "drift.dc", deck("dc", nm_width="1500n", pm_length="300n", load="9p")
            )
            mode = mode.model_copy(update={"candidate_input": actual})
            raw["input_sha256"] = actual.sha256
        receipt = put(tmp_path / "other.dc-receipt", raw)
        s = s.model_copy(update={"dc": mode.model_copy(update={"receipt": receipt})})
        terminal["dc_receipt_sha256"] = receipt.sha256
    s = s.model_copy(update={"terminal": put(tmp_path / "other-terminal", terminal)})
    with pytest.raises(ValueError):
        RetainedGeometryTransport(d, {r.operation_id: s}).analysis_evidence(r.operation_id, "ac")
