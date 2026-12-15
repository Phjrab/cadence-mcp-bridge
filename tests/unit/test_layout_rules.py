"""Closed local rule pack, operator and locked observation gates. No EDA."""

import argparse
import hashlib
import json
from unittest.mock import AsyncMock

import jsonschema
import pytest
from layout_rule_fixtures import EXAMPLE, fixture_rules
from test_layout_models import fixture_request, fixture_snapshot
from test_layout_native import probe_registration, provider
from test_runtime_context import make_settings

from cadence_mcp_bridge import _layout_worker as worker
from cadence_mcp_bridge import layout_native as native
from cadence_mcp_bridge.layout_cli import layout_cli
from cadence_mcp_bridge.layout_engine import LayoutRejected, build_plan
from cadence_mcp_bridge.layout_models import (
    LayoutApplyRequest,
    LayoutForkRequest,
    LayoutInspectRequest,
    LayoutSelectRequest,
)
from cadence_mcp_bridge.layout_rules import PACK_LIMIT, LayoutRulePack, read_rule_pack
from cadence_mcp_bridge.layout_service import LayoutService
from cadence_mcp_bridge.runtime_context import RuntimeRejected, load_runtime

SCHEMA = EXAMPLE.parents[2] / "schemas/layout-rule-pack-v1.schema.json"


def test_published_schema_offline_checker_and_private_fields(capsys):
    schema = json.loads(SCHEMA.read_bytes())
    assert schema == LayoutRulePack.model_json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads(EXAMPLE.read_bytes()), schema)
    pack, sha = read_rule_pack(EXAMPLE)
    assert sha == hashlib.sha256(EXAMPLE.read_bytes()).hexdigest()
    assert pack.provenance == "synthetic_placeholder"
    assert pack.observed.grid_dbu == 5
    assert pack.minimum_width_dbu(pack.rules[0].layers) == 1235
    with pytest.raises(LayoutRejected, match="min_width_required"):
        pack.minimum_width_dbu(("unknown", "mock"))
    args = argparse.Namespace(layout_action="validate-rules", file=EXAMPLE, expected_sha256=sha)
    assert layout_cli(args) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "VALID_LOCAL_DOCUMENT",
        "provenance": "synthetic_placeholder",
        "schema": "layout-rule-pack-v1",
        "sha256": sha,
        "execution_authorized": False,
        "drc": "NOT_RUN",
    }
    args.expected_sha256 = "0" * 64
    assert layout_cli(args) == 1
    error = capsys.readouterr().out
    assert "layout_rule_pack_hash_mismatch" in error and EXAMPLE.name not in error


@pytest.mark.parametrize(
    "fault",
    [
        "schema",
        "extra",
        "bool",
        "float",
        "zero",
        "precision",
        "grid",
        "unknown-layer",
        "duplicate",
        "ambiguous-width",
        "missing-source",
        "citation",
        "confirmation",
        "ratio",
        "area",
        "lpp",
        "via-identity",
        "via-layer",
        "via-grid",
        "pcell-identity",
        "parameters",
    ],
)
def test_untrusted_documents_are_rejected(tmp_path, fault):
    doc = json.loads(EXAMPLE.read_bytes())
    obs, rules = doc["observed"], doc["rules"]
    via, pcell = obs["vias"][0], obs["pcells"][0]
    if fault == "schema":
        doc["schema"] = "layout-rule-pack-v2"
    elif fault == "extra":
        doc["script"] = "disallowed"
    elif fault == "bool":
        obs["dbu_per_um"] = True
    elif fault == "float":
        rules[0]["value_um"] = 1.0
    elif fault == "zero":
        rules[0]["value_um"] = "0"
    elif fault == "precision":
        rules[0]["value_um"] = "0." + "1" * 19
    elif fault == "grid":
        obs["manufacturing_grid_um"] = "0.11"
    elif fault == "unknown-layer":
        rules[2]["relative_to"] = ["unsurveyed", "mock"]
    elif fault == "duplicate":
        rules[1]["id"] = rules[0]["id"]
    elif fault == "ambiguous-width":
        rules.append(dict(rules[0], id="other"))
    elif fault == "missing-source":
        del rules[0]["source"]
    elif fault == "citation":
        rules[0]["source"]["page"] = 0
    elif fault == "confirmation":
        rules[0]["drc_confirmed"] = True
    elif fault == "ratio":
        rules[5]["fraction"] = "1.00001"
    elif fault == "area":
        rules[4]["value_um"] = "123"
    elif fault == "lpp":
        obs["layers"].append(obs["layers"][0])
    elif fault == "via-identity":
        obs["vias"].append(dict(via, via_id="unrelated"))
    elif fault == "via-layer":
        via["upper"] = via["lower"]
    elif fault == "via-grid":
        via["bbox_dbu"]["upper_right"]["x"] += 1
    elif fault == "pcell-identity":
        obs["pcells"].append(dict(pcell, master_id="other-id"))
    else:
        pcell["parameters"].append(pcell["parameters"][0])
    file = tmp_path / "private.json"
    file.write_bytes(json.dumps(doc).encode())
    with pytest.raises(LayoutRejected, match="^layout_rule_pack_invalid_or_unreadable$"):
        read_rule_pack(file)


def test_duplicate_json_and_file_bounds_fail_closed(tmp_path):
    path = tmp_path / "bad.json"
    for payload in (
        b"\xff",
        b" " * (PACK_LIMIT + 1),
        EXAMPLE.read_bytes().replace(b'"page":', b'"page":42,"page":', 1),
    ):
        path.write_bytes(payload)
        with pytest.raises(LayoutRejected, match="invalid_or_unreadable"):
            read_rule_pack(path)
    with pytest.raises(LayoutRejected, match="invalid_or_unreadable"):
        read_rule_pack(tmp_path)


async def test_unregistered_tools_stop_before_any_provider_call():
    engine = AsyncMock()
    service = LayoutService(engine)
    snapshot = fixture_snapshot()
    edit = fixture_request(snapshot)
    plan = build_plan(snapshot, edit)
    for action, request in (
        (
            service.fork,
            LayoutForkRequest(
                binding=snapshot.binding,
                operation_id=edit.operation_id,
                expected_baseline_sha256="b" * 64,
            ),
        ),
        (service.plan, edit),
        (service.apply, LayoutApplyRequest(plan=plan, expected_plan_sha256=plan.plan_sha256)),
        (
            service.select,
            LayoutSelectRequest(
                binding=snapshot.binding,
                expected_baseline_sha256=snapshot.semantic_sha256,
            ),
        ),
    ):
        with pytest.raises(LayoutRejected, match="registration_required"):
            await action(request)
    assert not engine.mock_calls
    engine.inspect.return_value = snapshot
    assert await service.inspect(LayoutInspectRequest(binding=snapshot.binding)) == snapshot


def configured(tmp_path, **changes):
    settings = make_settings(tmp_path)
    doc = json.loads(settings.read_bytes())
    context = load_runtime(settings)[0]
    contents = fixture_rules().model_dump(mode="json", by_alias=True)
    contents.update(dict(pdk_id="example-pdk-v1", provenance="operator_transcribed") | changes)
    path = tmp_path / "mock-rules.json"
    path.write_bytes(json.dumps(contents).encode())
    pack, digest = read_rule_pack(path)
    mock_provider = provider().registration.model_copy(
        update={
            "resource_domain_sha256": context.resource_domain_sha256,
            "environment_sha256": context.binding.environment_sha256,
            "native_runtime_manifest_sha256": context.binding.runner_sha256,
            "rule_scope": pack.scope("MockTechnology", digest),
        }
    )
    descriptor = tmp_path / "mock-provider.json"
    descriptor.write_bytes(mock_provider.model_dump_json().encode())
    doc["contexts"][0].update(
        layout_rule_pack_path=str(path),
        layout_rule_pack_sha256=digest,
        layout_provider_binding=str(descriptor),
        layout_provider_sha256=hashlib.sha256(descriptor.read_bytes()).hexdigest(),
    )
    settings.write_bytes(json.dumps(doc).encode())
    return settings, path


def test_missing_pin_or_journal_collision(tmp_path):
    settings, path = configured(tmp_path)
    doc = json.loads(settings.read_bytes())
    doc["contexts"][0]["sweep_journal"] = str(path)
    settings.write_bytes(json.dumps(doc).encode())
    with pytest.raises(RuntimeRejected, match="configuration rejected") as exc:
        load_runtime(settings)
    assert exc.value.reason == "journal_contract_collision"
    del doc["contexts"][0]["layout_rule_pack_sha256"]
    settings.write_bytes(json.dumps(doc).encode())
    with pytest.raises(RuntimeRejected) as exc:
        load_runtime(settings)
    assert exc.value.reason == "runtime_contract_invalid"


def service_for(settings):
    return native.create_layout_service(
        native.BridgeConfig(
            runtime_mode="operator",
            runtime_context_id="context-1",
            runtime_settings_path=settings,
        )
    )


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"provenance": "synthetic_placeholder"}, "synthetic_forbidden"),
        ({"pdk_id": "other-adapter"}, "pdk_registration_required"),
    ],
)
def test_native_binding_rejects_fixtures_and_unrelated_pdk(tmp_path, changes, reason):
    settings, _ = configured(tmp_path, **changes)
    with pytest.raises(LayoutRejected, match=reason):
        service_for(settings).require_rules()


async def test_exact_bytes_rechecked_before_plan_and_apply_in_live_session(tmp_path, monkeypatch):
    settings, path = configured(tmp_path)
    service = service_for(settings)
    before = fixture_snapshot()
    inspect = AsyncMock(return_value=before)
    monkeypatch.setattr(service.provider, "inspect", inspect)
    apply = AsyncMock()
    monkeypatch.setattr(service.provider, "apply", apply)
    plan = await service.plan(fixture_request(before))
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(LayoutRejected, match="hash_mismatch"):
        await service.plan(plan.request)
    with pytest.raises(LayoutRejected, match="hash_mismatch"):
        await service.apply(LayoutApplyRequest(plan=plan, expected_plan_sha256=plan.plan_sha256))
    inspect.assert_awaited_once()
    apply.assert_not_awaited()
    assert await service.inspect(LayoutInspectRequest(binding=before.binding)) == before


def test_exported_pack_scope_and_locked_worker_must_agree_on_technology():
    doc = probe_registration()
    pack = fixture_rules().model_copy(update={"technology_sha256": "a" * 64})
    scope = pack.scope("Tech", "c" * 64)
    doc["rule_scope"] = scope.model_dump(mode="json")
    route = doc["routes"][0]
    tech = fixture_snapshot().technology.model_dump(mode="json")
    route["layer_policy"] = {
        "technology_library": "Tech",
        "layer_purposes": tech["allowed_layer_purposes"],
    }
    bundle = native.build_layout_bundle(
        provider().context,
        native.LayoutRegistration.model_validate_json(json.dumps(doc)),
        native_provider_sha256="c" * 64,
        identity_manifest_sha256="d" * 64,
        confirmation_sha256="e" * 64,
    )
    assert bundle.provider.rule_scope == scope
    registered = json.loads(bundle.assets["registration.json"])
    assert registered["rule_scope"] == doc["rule_scope"]
    worker.check_rule_scope(registered, tech, route)
    with pytest.raises(ValueError, match="technology_mismatch"):
        worker.check_rule_scope(registered, dict(tech, manufacturing_grid_dbu=1), route)
    doc["rule_scope"]["technology_sha256"] = "b" * 64
    with pytest.raises(ValueError, match="protected_technology_required"):
        native.LayoutRegistration.model_validate_json(json.dumps(doc))
    del doc["rule_scope"]
    with pytest.raises(ValueError, match="registration_required"):
        worker.check_rule_scope(doc, tech, route)


@pytest.mark.parametrize("action", ["fork", "apply"])
@pytest.mark.parametrize("fault", ["missing", "mismatch", "valid"])
def test_worker_requires_the_registered_digest_before_entry(monkeypatch, action, fault):
    from io import StringIO
    from types import SimpleNamespace
    from unittest.mock import Mock

    identity = "a" * 64
    request = {
        "schema_version": 1,
        "action": action,
        "layout_manifest_sha256": "b" * 64,
        "identity_manifest_sha256": identity,
        "payload": {"synthetic": True},
    }
    if fault != "missing":
        request["rule_pack_sha256"] = ("c" if fault == "valid" else "d") * 64
    runtime = SimpleNamespace(
        registration={"rule_scope": {"rule_pack_sha256": "c" * 64}},
        manifest={"identity_manifest_sha256": identity},
        accounting=None,
        operations=None,
    )
    entered = Mock(return_value={})
    monkeypatch.setattr(worker.sys, "stdin", StringIO(worker.canonical(request).decode()))
    monkeypatch.setattr(worker, "load_runtime", lambda _: runtime)
    monkeypatch.setattr(worker.LayoutWorker, "__init__", lambda self, *args: None)
    monkeypatch.setattr(worker.LayoutWorker, "execute", entered)
    if fault == "valid":
        worker.main()
        entered.assert_called_once_with(action, request["payload"])
    else:
        with pytest.raises(
            ValueError, match="layout_closed_request|layout_rule_pack_hash_mismatch"
        ):
            worker.main()
        entered.assert_not_called()
