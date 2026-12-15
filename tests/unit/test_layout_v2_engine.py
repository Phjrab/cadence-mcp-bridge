"""Independent integer-coordinate oracles for the additive layout contract."""

import json
from pathlib import Path

import jsonschema
import pytest
from layout_v2_fixtures import approved, baseline

from cadence_mcp_bridge import _layout_worker as worker
from cadence_mcp_bridge.__main__ import main
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import LayoutPlanRequest
from cadence_mcp_bridge.layout_rules import read_rule_pack
from cadence_mcp_bridge.layout_v2_engine import (
    check_inventory,
    compute_diff_v2,
    forecast_v2,
    validate_plan_v2,
)
from cadence_mcp_bridge.layout_v2_models import (
    GeometryCatalog,
    LayoutPlanRequestV2,
    LayoutSnapshotV2,
)


def coords(box):
    a, b = box.lower_left, box.upper_right
    return a.x, a.y, b.x, b.y


def test_documented_geometry_preview_requires_no_provider(capsys):
    docs = Path(__file__).resolve().parents[2] / "docs"
    examples = docs / "examples" / "layout"
    schema = json.loads((docs / "schemas" / "layout-geometry-catalog-v2.schema.json").read_bytes())
    assert main(["layout", "schema", "--action", "geometry-catalog"]) == 0
    assert json.loads(capsys.readouterr().out) == GeometryCatalog.model_json_schema() == schema
    raw = (examples / "synthetic-geometry-catalog-v2.json").read_bytes()
    jsonschema.validate(json.loads(raw), schema)
    catalog = GeometryCatalog.model_validate_json(raw)
    before = LayoutSnapshotV2.model_validate_json(
        (examples / "synthetic-geometry-baseline-v2.json").read_bytes()
    )
    request = LayoutPlanRequestV2.model_validate_json(
        (examples / "synthetic-geometry-request-v2.json").read_bytes()
    )
    pack, digest = read_rule_pack(
        examples / "synthetic-rule-pack-v1.json", catalog.rule_pack_sha256
    )
    assert before.provenance == "synthetic_fixture"
    assert pack.provenance == "synthetic_placeholder"
    catalog.check(pack, digest, request.binding)
    plan, predicted = forecast_v2(before, request, pack, catalog)
    assert predicted.provenance == "plan_prediction"
    assert plan.preview.created == 3
    assert plan.plan_sha256 == "27fa8a248e6abfa3655eca2c3cb5fac14fc0d93408c1c776e93e77a948c9da6e"
    assert {c.object_id for c in plan.preview.predicted_diff.changes} == {
        "joint",
        "placed",
        "track",
    }
    assert validate_plan_v2(before, approved(plan), pack, catalog) == predicted


def test_exact_synthetic_coordinates_hash_and_diff():
    before, request, pack, catalog = baseline()
    plan, after = forecast_v2(before, request, pack, catalog)
    assert plan.preview.created == 3
    assert after.provenance == "plan_prediction"
    assert after.semantic_sha256 == worker.snapshot_digest(after.model_dump(mode="json"))
    assert after.semantic_sha256 != before.semantic_sha256
    assert coords(after.geometry.placements[0].bbox_dbu) == (200, -105, 310, 100)
    assert coords(after.geometry.vias[0].bbox_dbu) == (4950, 2450, 5050, 2550)
    assert coords(after.shapes[0].bbox_dbu) == (0, -620, 5620, 3000)
    assert coords(plan.preview.expected_bbox_dbu) == (0, -620, 5620, 3000)
    assert {c.object_id for c in plan.preview.predicted_diff.changes} == {
        "placed",
        "joint",
        "track",
    }
    assert all(c.kind == "created" for c in plan.preview.predicted_diff.changes)
    assert validate_plan_v2(before, approved(plan), pack, catalog) == after
    check_inventory(after, catalog)
    with pytest.raises(ValueError):
        LayoutPlanRequest.model_validate_json(request.model_dump_json())


@pytest.mark.parametrize(
    ("index", "edit", "reason"),
    [
        (0, {"master_id": "other"}, "registered_schematic_master"),
        (0, {"schematic_instance_id": "other"}, "registered_schematic_master"),
        (0, {"orientation": "MY"}, "unsupported_orientation"),
        (0, {"origin_um": ["3.3", "1"]}, "off_grid"),
        (0, {"origin_um": ["0", "999999999999"]}, "bounds"),
        (1, {"layer": "unknown"}, "unregistered_layer_purpose"),
        (1, {"width_um": "123"}, "below_min_width"),
        (1, {"width_um": "123.5"}, "half_width_off_grid"),
        (1, {"width_um": "125.01"}, "fractional_dbu"),
        (1, {"points_um": [["0", "0"], ["2", "2"]]}, "manhattan"),
        (1, {"points_um": [["0", "0"], ["0", "0"]]}, "manhattan"),
        (1, {"points_um": [["0", "0"], ["100", "0"], ["10", "0"]]}, "manhattan"),
        (2, {"via_id": "unknown"}, "via_definition_required"),
        (2, {"object_id": "placed"}, "duplicate_layout_object"),
    ],
)
def test_requests_fail_closed(index, edit, reason):
    before, request, pack, catalog = baseline()
    doc = request.model_dump(mode="json")
    doc["edits"][index].update(edit)
    with pytest.raises(LayoutRejected, match=reason):
        forecast_v2(before, LayoutPlanRequestV2.model_validate_json(json.dumps(doc)), pack, catalog)


@pytest.mark.parametrize(
    "fault", ["value", "missing", "extra", "type", "duplicate", "master-schema"]
)
def test_schematic_typed_parameter_map_required(fault):
    before, request, pack, catalog = baseline()
    doc = request.model_dump(mode="json")
    params = doc["edits"][0]["parameters"]
    if fault == "value":
        params[0]["value"] = "9"
    elif fault == "missing":
        params.pop()
    elif fault == "extra":
        params.append(dict(params[0], name="extra"))
    elif fault == "type":
        params[0]["value_type"] = "float"
    elif fault == "duplicate":
        params.append(params[0])
    else:
        pack = pack.model_copy(update={"observed": pack.observed.model_copy(update={"pcells": ()})})
    with pytest.raises(ValueError, match="cdf_mismatch|duplicate_pcell|pcell_not_observed"):
        forecast_v2(before, LayoutPlanRequestV2.model_validate_json(json.dumps(doc)), pack, catalog)


def test_absent_or_changed_rules_do_not_grant_a_default():
    before, request, pack, catalog = baseline()
    observed = pack.observed
    for override, reason in [
        ({"observed": observed.model_copy(update={"vias": ()})}, "via_not_observed"),
        ({"rules": pack.rules[1:]}, "min_width_required"),
        ({"observed": observed.model_copy(update={"dbu_per_um": 20})}, "technology_mismatch"),
    ]:
        with pytest.raises(LayoutRejected, match=reason):
            forecast_v2(before, request, pack.model_copy(update=override), catalog)
    with pytest.raises(LayoutRejected, match="registration_mismatch"):
        forecast_v2(
            before, request, pack, catalog.model_copy(update={"rule_pack_sha256": "d" * 64})
        )


def test_tampered_plan_or_cdf_and_unowned_targets_rejected():
    before, request, pack, catalog = baseline()
    plan, after = forecast_v2(before, request, pack, catalog)
    changed = after.model_dump(mode="json")
    del changed["semantic_sha256"]
    changed["geometry"]["placements"][0]["parameters"][0]["value"] = "3"
    actual = LayoutSnapshotV2.model_validate_json(json.dumps(changed))
    with pytest.raises(LayoutRejected, match="pcell_readback_mismatch"):
        check_inventory(actual, catalog)
    diff = compute_diff_v2(after, actual, expected=after)
    assert diff.matches_plan is False and diff.unexpected_object_ids == ("placed",)
    assert diff.changes[0].fields == ("parameters",)
    forged = plan.model_copy(
        update={
            "normalized_edits": tuple(reversed(plan.normalized_edits)),
            "plan_sha256": "0" * 64,
        }
    )
    forged = type(plan).model_validate_json(forged.model_dump_json())
    with pytest.raises(LayoutRejected, match="reconstruction"):
        validate_plan_v2(before, approved(forged), pack, catalog)
    with pytest.raises(LayoutRejected, match="stale_layout_baseline"):
        forecast_v2(after, request, pack, catalog)
    parent = LayoutSnapshotV2.model_validate(
        {
            **before.model_dump(),
            "owned": False,
            "read_only": True,
            "semantic_sha256": "0" * 64,
        }
    )
    with pytest.raises(LayoutRejected, match="owned_working_revision"):
        forecast_v2(
            parent,
            request.model_copy(update={"expected_baseline_sha256": parent.semantic_sha256}),
            pack,
            catalog,
        )
