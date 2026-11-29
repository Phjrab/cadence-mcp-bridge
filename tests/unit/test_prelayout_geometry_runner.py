"""Production operator selection and closed wire, exercised against a synthetic endpoint."""

import base64
import json
from hashlib import sha256

import pytest
from test_operator_operations import operator
from test_prelayout_geometry_source import put, source_files

from cadence_mcp_bridge import prelayout_geometry_runner as wire
from cadence_mcp_bridge.__main__ import main
from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.prelayout_campaign import CampaignInput
from cadence_mcp_bridge.prelayout_geometry_executor import OwnedGeometryJob
from cadence_mcp_bridge.prelayout_operator import (
    CampaignCatalog,
    ContextPin,
    operator_backend,
    resume_geometry,
)
from cadence_mcp_bridge.prelayout_search import SearchObservation, candidate_id
from cadence_mcp_bridge.runtime_context import load_runtime
from cadence_mcp_bridge.variable_contracts import canonical_digest

__all__ = ["operator"]


@pytest.fixture(params=("legacy", "dedicated"))
def production_catalog(tmp_path, operator, monkeypatch, request):
    dedicated = request.param == "dedicated"
    _, grant, _, settings = operator
    source_dir = tmp_path / "inputs"
    source_dir.mkdir()
    definition, request, entry, source = source_files(source_dir)
    native = put(
        tmp_path / "native.json",
        dict(
            schema_version=1,
            runtime_manifest_sha256=entry.runner_sha256,
            identity_manifest_sha256="a" * 64,
        ),
    )
    confirmed = put(tmp_path / "grant.json", grant)
    data = json.loads(settings.read_bytes())
    data["contexts"][0].update(
        runner_sha256=entry.runner_sha256,
        native_provider_binding=str(native.path),
        native_provider_sha256=native.sha256,
        operator_grant=str(confirmed.path),
        operator_grant_sha256=confirmed.sha256,
    )
    if dedicated:
        for field in (
            "native_provider_binding",
            "native_provider_sha256",
            "operator_grant",
            "operator_grant_sha256",
        ):
            data["contexts"][0].pop(field)
    settings.write_text(json.dumps(data))
    (anchor,) = load_runtime(settings)
    geometry_provider = None
    if dedicated:
        geometry_provider = put(
            tmp_path / "geometry-provider.json",
            {
                **json.loads(native.path.read_bytes()),
                "endpoint": wire.ENDPOINT,
                "context_sha256": anchor.context_sha256,
                "resource_domain_sha256": anchor.resource_domain_sha256,
                "ledger_ref": anchor.binding.ledger_ref,
                "operations": {
                    entry.operation_id: json.loads(source.binding.path.read_bytes())[
                        "owned_copy_operation_id"
                    ]
                },
            },
        )
    inputs = CampaignInput(campaign_id=request.campaign_id, definition=definition)
    writer = OwnedGeometryJob(
        registration=source.registration,
        child=source.child,
        binding=source.binding,
        copy_receipt=put(tmp_path / "copy", {"fixture": "owned"}),
        preservation=source.preservation,
        original_dc=source.dc.original_input,
        original_ac=source.ac.original_input,
        approval_sha256="2" * 64,
        writer_limit_bytes=2 << 20,
    )
    catalog = CampaignCatalog(
        anchor=ContextPin(
            settings=settings,
            context_id=anchor.binding.context_id,
            context_sha256=anchor.context_sha256,
            geometry_provider=geometry_provider,
        ),
        campaign_policy_sha256=canonical_digest(inputs),
        enrollments={entry.operation_id: entry},
        geometry_writers={entry.operation_id: writer},
        geometry={},
        analyses={},
    )
    ref = put(tmp_path / "catalog.json", catalog)
    monkeypatch.setattr(wire, "_ssh", lambda env: ["fixed-test-transport"])

    def fresh():
        return operator_backend(
            ref.path, ref.sha256, inputs, AnalysisStore(anchor.binding.analysis_journal)
        )

    return fresh, catalog, request, source


def test_production_selection_and_same_id_reopen_after_lost_reply(production_catalog, monkeypatch):
    fresh, catalog, request, source = production_catalog
    calls = []
    saved = {}
    detached = {}

    def encode(rows):
        return {
            name: base64.b64encode(row.path.read_bytes()).decode("ascii")
            for name, row in rows.items()
        }

    def stdio(argv, raw, env, *, timeout, limit):
        frame = json.loads(raw)
        assert argv == ["fixed-test-transport", argv[1], "9" * 64, "prelayout_geometry_v1"]
        assert argv[1].endswith("/runtime/" + "9" * 64 + "/provider.py")
        assert timeout == 60 and limit == 1 << 20
        action = frame["action"]
        calls.append(action)
        artifacts = {}
        if action == "preflight":
            status = "READY"
        elif action == "lookup_save":
            artifacts = saved
            status = "ORIGINAL" if saved else "NOT_FOUND"
        elif action == "edit_save":
            assert not saved and len(base64.b64decode(frame["arguments"]["program_base64"])) > 0
            saved.update(encode(dict(baseline=source.baseline, saved=source.saved)))
            raise TimeoutError("host fixture lost the edit reply")
        elif action == "lookup_detached":
            artifacts = detached
            status = "ORIGINAL" if detached else "NOT_FOUND"
        else:
            assert action == "reopen_and_netlist"
            assert frame["arguments"] == {"original_save_sha256": source.saved.sha256}
            assert not detached
            detached.update(
                encode(
                    dict(
                        reopened=source.reopened,
                        dc_input=source.dc.candidate_input,
                        ac_input=source.ac.candidate_input,
                        dc_receipt=source.dc.receipt,
                        ac_receipt=source.ac.receipt,
                        terminal=source.terminal,
                    )
                )
            )
            status, artifacts = "ORIGINAL", detached
        reply = {
            k: frame[k]
            for k in (
                "schema_version",
                "endpoint",
                "action",
                "runtime_manifest_sha256",
                "identity_manifest_sha256",
                "context_sha256",
                "scope_sha256",
                "operation_id",
            )
        }
        reply.update(request_sha256=sha256(raw).hexdigest(), status=status, artifacts=artifacts)
        return 0, json.dumps(reply).encode(), b""

    monkeypatch.setattr(wire, "run_fixed", stdio)
    backend, _ = fresh()
    assert calls == [] and backend.available(request)
    with pytest.raises(TimeoutError):
        backend.submit(request)
    backend, _ = fresh()
    assert backend.lookup(request).status == "UNKNOWN"
    assert calls.count("edit_save") == 1 and calls.count("reopen_and_netlist") == 0
    completed = resume_geometry(backend, catalog, request)
    assert completed.status == "SUCCEEDED"
    backend, _ = fresh()
    assert backend.lookup(request) == completed and backend.submit(request) == completed
    assert calls.count("edit_save") == calls.count("reopen_and_netlist") == 1


def test_uninstalled_wrong_scope_and_commands_fail_closed(production_catalog, monkeypatch):
    fresh, catalog, request, source = production_catalog
    backend, _ = fresh()
    monkeypatch.setattr(
        wire, "run_fixed", lambda *_args, **_kwargs: (1, b"", b"unsupported action")
    )
    with pytest.raises(ValueError, match="endpoint unavailable"):
        backend.available(request)

    def stale(_argv, raw, _env, **_bounds):
        request = json.loads(raw)
        reply = {
            k: request[k]
            for k in (
                "schema_version",
                "endpoint",
                "action",
                "runtime_manifest_sha256",
                "identity_manifest_sha256",
                "context_sha256",
                "scope_sha256",
                "operation_id",
            )
        }
        reply.update(status="READY", artifacts={}, request_sha256="0" * 64)
        return 0, json.dumps(reply).encode(), b""

    monkeypatch.setattr(wire, "run_fixed", stale)
    with pytest.raises(ValueError, match="exact phase"):
        backend.available(request)
    invalid = catalog.model_dump(mode="json")
    invalid["geometry_writers"][request.operation_id]["command"] = "anything"
    with pytest.raises(ValueError, match="extra_forbidden"):
        CampaignCatalog.model_validate_json(json.dumps(invalid))
    invalid = catalog.model_dump(mode="json")
    invalid["geometry"][request.operation_id] = source.model_dump(mode="json")
    with pytest.raises(ValueError, match="one provider"):
        CampaignCatalog.model_validate_json(json.dumps(invalid))


def test_operator_cli_init_status_reopens_geometry_catalog_without_contact(
    production_catalog, tmp_path, monkeypatch, capsys
):
    fresh, catalog, request, _ = production_catalog
    backend, _ = fresh()
    definition = backend.geometry.owned._definition
    baseline = SearchObservation(
        candidate_id=candidate_id(definition, definition.baseline),
        round_index=0,
        values=definition.baseline,
        conditions_sha256=definition.conditions_sha256,
        status="COMPLETE",
        metrics={"gain-db": 20.0},
        op={},
        artifact_sha256="3" * 64,
    )
    inputs = CampaignInput(
        campaign_id=request.campaign_id, definition=definition, retained=(baseline,)
    )
    catalog = catalog.model_copy(update={"campaign_policy_sha256": canonical_digest(inputs)})
    conf = put(tmp_path / "cli-catalog", catalog)
    seeds = put(tmp_path / "cli-seeds", [baseline.model_dump(mode="json")])
    design = put(tmp_path / "cli-search", definition)
    monkeypatch.setattr(
        wire, "run_fixed", lambda *_a, **_kw: pytest.fail("CLI read dispatched native work")
    )
    args = [
        "prelayout",
        "--definition",
        str(design.path),
        "--journal",
        str(catalog.anchor.resolve().binding.analysis_journal),
        "--retained",
        str(seeds.path),
        "--campaign-id",
        request.campaign_id,
        "--native-catalog",
        str(conf.path),
        conf.sha256,
    ]
    assert main([*args, "init"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert main([*args, "status"]) == 0
    readback = json.loads(capsys.readouterr().out)
    assert result["revision"] == readback["revision"]


def test_dedicated_anchor_rejects_wrong_copy_and_binding_changes(
    production_catalog, tmp_path, monkeypatch
):
    fresh, catalog, request, _ = production_catalog
    pin = catalog.anchor
    if pin.geometry_provider is None:
        assert "geometry_provider" not in pin.model_dump(mode="json")
        return
    backend, _ = fresh()
    enrollment = catalog.enrollments[request.operation_id]
    _, _, _, scope, _, _ = backend.geometry.owned._package(enrollment, request)
    original = json.loads(pin.geometry_provider.path.read_bytes())
    monkeypatch.setattr(wire, "run_fixed", lambda *a, **kw: pytest.fail("unexpected dispatch"))
    wrong = "c1ab1234-7618-4d5c-91e7-728b91aa33ff"
    for field, different in (
        ("context_sha256", "e" * 64),
        ("ledger_ref", "another-ledger"),
        ("resource_domain_sha256", "e" * 64),
    ):
        ref = put(tmp_path / field, {**original, field: different})
        with pytest.raises(ValueError, match="another operator context"):
            wire.InstalledGeometryRunner(pin.resolve(), ref)
    ref = put(tmp_path / "copy-pair", {**original, "operations": {request.operation_id: wrong}})
    runner = wire.InstalledGeometryRunner(pin.resolve(), ref)
    with pytest.raises(ValueError, match="not enrolled together"):
        runner.preflight(scope)
    original_runner = pin.geometry_runner()
    pin.geometry_provider.path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="original runner"):
        original_runner.preflight(scope)
