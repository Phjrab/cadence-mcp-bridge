"""Offline group assembly never publishes a partial or previously claimed directory."""

import hashlib
import json
from uuid import uuid4

import pytest
from pydantic import ValidationError
from test_native_registration import assembly, enrollment, operator, operator_base

from cadence_mcp_bridge import paper_tran_registry as registry
from cadence_mcp_bridge.__main__ import main

__all__ = ["assembly", "enrollment", "operator", "operator_base"]


def group_input(tmp_path):
    placeholder = tmp_path / "unmeasured.json"
    placeholder.write_bytes(b"{}")
    pin = {"path": str(placeholder), "sha256": hashlib.sha256(b"{}").hexdigest()}
    case = {
        "operation_id": str(uuid4()),
        "criterion": pin,
        "probe_request": pin,
        "observation": pin,
        "reader": pin,
        "diagnostic_input": pin,
        "source_tree_sha256": "1" * 64,
        "ade_state_tree_sha256": "2" * 64,
    }
    return {
        "compiler": {"settings": str(placeholder), "context_id": "lab", "context_sha256": "3" * 64},
        "incumbent_manifest": pin,
        "incumbent_declaration": pin,
        "incumbent_compiled": pin,
        "cases": [case],
    }


def test_duplicate_case_cannot_be_enrolled(tmp_path):
    doc = group_input(tmp_path)
    doc["cases"] *= 2
    with pytest.raises(ValidationError, match="distinct operation ID"):
        registry.TranRegistryGroup.model_validate_json(json.dumps(doc))


def test_other_analysis_cannot_be_admitted_as_a_transient(assembly, tmp_path):
    _, (request, observation, reader), _ = assembly
    doc = group_input(tmp_path)
    case = doc["cases"][0]
    diagnostic = json.loads(request.read_bytes())["baseline_netlist"]
    for key, path in (
        ("probe_request", request),
        ("observation", observation),
        ("reader", reader),
        ("diagnostic_input", tmp_path / diagnostic),
    ):
        case[key] = {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    ade = json.loads(observation.read_bytes())["ade"]
    case["source_tree_sha256"] = ade["source_tree_sha256"]
    case["ade_state_tree_sha256"] = ade["ade_state_tree_sha256"]
    with pytest.raises(ValueError, match="physical observation differ"):
        registry._verify_observed(registry.ObservedTranRoute.model_validate_json(json.dumps(case)))


def test_registry_command_and_exclusive_publication(tmp_path, monkeypatch, capsys):
    source = tmp_path / "group.json"
    source.write_text(json.dumps(group_input(tmp_path)), encoding="utf-8")
    target = tmp_path / "next"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    args = [
        "paper-tran",
        "registry",
        "--group",
        str(source),
        "--sha256",
        digest,
        "--output",
        str(target),
    ]
    calls = []

    def compile_locally(group, stage):
        calls.append(group)
        (stage / "artifact").write_bytes(b"generated")
        if len(calls) == 1:
            raise ValueError("physical observation mismatch")
        return {"execution_authorized": False}

    monkeypatch.setattr(registry, "_prepare", compile_locally)
    assert main(args) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "REJECTED"
    assert not target.exists()
    assert main(args) == 0
    assert (target / "artifact").read_bytes() == b"generated"
    assert not json.loads((target / "proof.json").read_bytes())["execution_authorized"]
    assert main(args) == 2 and len(calls) == 2


def test_registry_inputs_have_closed_public_schema(capsys):
    assert main(["paper-tran", "registry-schema"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["cases"]["maxItems"] == 8
    assert set(schema["$defs"]["ObservedTranRoute"]["required"]) == {
        "operation_id",
        "criterion",
        "probe_request",
        "observation",
        "reader",
        "diagnostic_input",
        "source_tree_sha256",
        "ade_state_tree_sha256",
    }
