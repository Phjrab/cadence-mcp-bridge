"""Offline plans support review. No fixture issues authority, calls a VM, or runs a deck."""

import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock

import jsonschema
import pytest
from layout_rule_fixtures import EXAMPLE
from mcp import Client
from pydantic import ValidationError
from test_layout_models import fixture_request, fixture_snapshot
from test_layout_v2_mcp import offline_server
from test_layout_v2_worker import Synthetic

from cadence_mcp_bridge.__main__ import main
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_floorplan import (
    LayoutFloorplan,
    read_floorplan,
    review_markdown,
    review_summary,
)
from cadence_mcp_bridge.layout_server import LazyLayoutService
from cadence_mcp_bridge.layout_service import LayoutService
from cadence_mcp_bridge.layout_v2_server import LazyLayoutV2
from cadence_mcp_bridge.layout_v2_service import LayoutServiceV2

DOCS = Path(__file__).resolve().parents[2] / "docs"
FLOORPLAN = EXAMPLE.with_name("synthetic-floorplan-v1.json")
REVIEW = EXAMPLE.with_name("synthetic-floorplan-review.md")


def test_schema_local_review_and_reproducible_table(capsys, monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("offline review initialized a runtime")

    monkeypatch.setattr("cadence_mcp_bridge.layout_cli.BridgeConfig", fail)
    schema = json.loads((DOCS / "schemas/layout-floorplan-v1.schema.json").read_bytes())
    assert schema == LayoutFloorplan.model_json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(json.loads(FLOORPLAN.read_bytes()), schema)
    assert main(["layout", "schema", "--action", "floorplan"]) == 0
    assert json.loads(capsys.readouterr().out) == schema
    plan, pack = read_floorplan(FLOORPLAN, EXAMPLE)
    args = ["layout", "validate-floorplan", "--file", str(FLOORPLAN), "--rule-pack", str(EXAMPLE)]
    assert main(args) == 0
    response = json.loads(capsys.readouterr().out)
    assert response == review_summary(plan, pack)
    assert response["status"] == "READY_FOR_REVIEW"
    assert response["approval_required_before_fork"] and not response["execution_authorized"]
    assert response["drc"] == response["lvs"] == "NOT_RUN"
    assert response["rule_pack_sha256"] == hashlib.sha256(EXAMPLE.read_bytes()).hexdigest()
    assert main([*args, "--format", "markdown"]) == 0
    table = capsys.readouterr().out
    assert table == REVIEW.read_text(encoding="utf-8") == review_markdown(plan, pack) + "\n"
    for required in ("Block", "Metals", "Supply rail", "Ground rail", "Pin", "Match", "approval"):
        assert required in table
    assert response["floorplan_sha256"] in table


@pytest.mark.parametrize(
    ("address", "value", "reason"),
    [
        ("blocks.1.block_id", "west", "duplicate_identity"),
        ("blocks.1.instances.0", "toy-west", "duplicate_identity"),
        ("blocks.1.bbox_dbu.lower_left.x", 10000, "block_overlap"),
        ("blocks.1.bbox_dbu.upper_right.x", 80000, "off_grid"),
        ("blocks.1.bbox_dbu.upper_right.y", 18101, "off_grid"),
        ("rails.1.role", "supply", "supply_and_ground"),
        ("rails.0.direction", "vertical", "rail_direction"),
        ("rails.0.bbox_dbu.lower_left.y", 4000, "rail_contact"),
        ("rails.0.metal.layer", "Other", "undeclared_metal"),
        ("pins.0.point_dbu.y", 15002, "pin_position"),
        ("pins.1.point_dbu.x", 32000, "pin_edge"),
        ("pins.2.edge", "left", "pin_edge"),
        ("pins.0.metal.purpose", "Other", "undeclared_metal"),
        ("pins.0.block_id", "missing", "pin_position"),
        ("pins.0.name", "PlaceholderOut", "duplicate_identity"),
        ("matching_groups.0.members.0", "absent", "matching_members"),
        ("matching_groups.0.members.1", "toy-west", "matching_members"),
        ("source_layout_sha256", "0" * 64, "pin_required"),
        ("approval", "approved", "extra_forbidden"),
        ("command", "untrusted", "extra_forbidden"),
        ("schema", "layout-floorplan-v2", "literal_error"),
    ],
)
def test_structural_invariants(address, value, reason):
    raw = json.loads(FLOORPLAN.read_bytes())
    *parents, key = address.split(".")
    item = raw
    for name in parents:
        item = item[int(name)] if name.isdigit() else item[name]
    item[int(key) if key.isdigit() else key] = value
    with pytest.raises(ValidationError, match=reason):
        LayoutFloorplan.model_validate_json(json.dumps(raw))


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("rule_pack_sha256", "4" * 64, "hash_mismatch"),
        ("technology_sha256", "3" * 64, "technology_mismatch"),
        ("pdk_id", "another-fictional-process", "technology_mismatch"),
        ("manufacturing_grid_dbu", 1, "technology_mismatch"),
        ("dbu_per_um", 100, "technology_mismatch"),
        ("narrow", None, "below_minimum"),
        ("unknown", None, "technology_mismatch"),
    ],
)
def test_pack_binding(field, value, reason, tmp_path):
    path = tmp_path / "proposal.json"
    doc = json.loads(FLOORPLAN.read_bytes())
    if field == "narrow":
        doc["rails"][0]["bbox_dbu"]["lower_left"]["y"] = 28000
    elif field == "unknown":
        doc["metal_layers"].append({"layer": "Another", "purpose": "mock"})
    else:
        doc[field] = value
    path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(LayoutRejected, match=reason):
        read_floorplan(path, EXAMPLE)


def test_digest_changes_after_legal_edit_and_no_match_declared(tmp_path):
    plan, pack = read_floorplan(FLOORPLAN, EXAMPLE)
    doc = json.loads(FLOORPLAN.read_bytes())
    doc["matching_groups"] = []
    doc["pins"][0]["point_dbu"]["y"] += 5
    p = tmp_path / "new"
    p.write_text(json.dumps(doc), encoding="utf-8")
    changed, _ = read_floorplan(p, EXAMPLE)
    assert "None requested" in review_markdown(changed, pack)
    assert (
        review_summary(plan, pack)["floorplan_sha256"]
        != review_summary(changed, pack)["floorplan_sha256"]
    )


def test_missing_pack_and_duplicate_keys_are_safe_errors(capsys, tmp_path):
    local = tmp_path / "DoNotEcho"
    assert (
        main(["layout", "validate-floorplan", "--file", str(FLOORPLAN), "--rule-pack", str(local)])
        == 1
    )
    error = capsys.readouterr().out
    assert "layout_rule_pack_invalid_or_unreadable" in error and local.name not in error
    local.write_bytes(b'{"rails":[],' + FLOORPLAN.read_bytes()[1:])
    with pytest.raises(LayoutRejected, match="invalid_document"):
        read_floorplan(local, EXAMPLE)


async def test_v1_and_v2_explain_missing_inputs_before_writes(monkeypatch, tmp_path):
    first = AsyncMock()
    second = Synthetic(tmp_path)

    def absent():
        raise LayoutRejected("layout_rule_pack_registration_required")

    monkeypatch.setattr(second, "require_rules", absent)
    monkeypatch.setattr(LazyLayoutService, "get", lambda self: LayoutService(first))
    monkeypatch.setattr(LazyLayoutV2, "get", lambda self: LayoutServiceV2(second))
    async with Client(offline_server()) as client:
        for name, request in [
            ("cadence_layout_fork", second.fork),
            ("cadence_layout_plan", fixture_request(fixture_snapshot())),
            ("cadence_layout_fork_v2", second.fork),
            ("cadence_layout_plan_v2", second.plan),
        ]:
            result = await client.call_tool(name, {"request": request.model_dump(mode="json")})
            assert result.is_error
            error = result.structured_content["error"]
            assert error["details"]["reason"] == "layout_rule_pack_registration_required"
            assert "layout_rule_pack_path" in error["message"]
            assert "layout_rule_pack_sha256" in error["message"]
            assert "rule_scope" in error["message"]
    assert not first.mock_calls and not second.calls and second.writes == 0
