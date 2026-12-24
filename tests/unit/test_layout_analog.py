import hashlib
from pathlib import Path

import pytest
from analog_layout_example import Example, draw, example
from pydantic import ValidationError

from cadence_mcp_bridge.layout_analog import AnalogFloorplan, Route, audit, read_limits
from cadence_mcp_bridge.layout_owned import Device, Layout, Rect, Via

ROOT = Path(__file__).resolve().parents[2] / "docs" / "examples" / "layout"


def test_measured_review_and_picture() -> None:
    bad = example(True)
    fixed = example(False)
    assert {r.split("/")[0] for r in bad.inspect().mandatory_failures} == {
        "mirror_error",
        "centroid_delta",
        "orientation_mismatch",
        "missing_dummies",
        "sensitive_length",
        "clock_clearance",
        "width",
        "vias",
        "unit_lattice",
    }
    assert not fixed.inspect().mandatory_failures
    for tag, e in (("bad", bad), ("fixed", fixed)):
        assert (
            Example.model_validate_json((ROOT / f"synthetic-analog-{tag}.json").read_bytes()) == e
        )
    assert (ROOT / "synthetic-analog-review.svg").read_text(encoding="utf-8") == draw()


def test_exact_measurements() -> None:
    rows = example(True).inspect().metrics
    observed = {(m.rule, m.subject): m.value for m in rows}
    assert observed["centroid_delta", "units"] == 2
    assert observed["mirror_error", "units"] == 4
    assert observed["orientation_mismatch", "units"] == 1
    assert observed["missing_dummies", "units"] == 1
    assert observed["sensitive_length", "Sense"] == 87
    assert observed["clock_clearance", "Sense/Clock"] == 0
    assert observed["width", "sense"] == 2
    assert observed["vias", "sense"] == 1


@pytest.mark.parametrize("field", ["matching", "sensitive_nets", "clock_nets", "bodies", "pins"])
def test_explicit_inputs(field: str) -> None:
    plan = example(False).plan.model_dump()
    del plan[field]
    with pytest.raises(ValidationError):
        AnalogFloorplan.model_validate(plan)


@pytest.mark.parametrize("unknown", [None, True, "estimated", -1, 2.5])
def test_unknown_current_is_not_zero(unknown: object) -> None:
    route = example(False).plan.routes[0].model_dump()
    with pytest.raises(ValidationError):
        Route.model_validate({**route, "current_na": unknown})
    del route["current_na"]
    with pytest.raises(ValidationError):
        Route.model_validate(route)


@pytest.mark.parametrize(
    "block", ["inverter", "transmission_gate", "ota", "comparator", "capacitor_array"]
)
def test_block_policy(block: str) -> None:
    data = example(False).plan.model_dump()
    needs = block in {"ota", "comparator", "capacitor_array"}
    for groups in ((), data["matching"]):
        if bool(groups) == needs:
            AnalogFloorplan.model_validate({**data, "block": block, "matching": groups})
        else:
            with pytest.raises(ValidationError):
                AnalogFloorplan.model_validate({**data, "block": block, "matching": groups})
    if block == "capacitor_array":
        data["matching"][0]["common_centroid"] = False
        with pytest.raises(ValidationError):
            AnalogFloorplan.model_validate(data)


def test_local_binding(tmp_path: Path) -> None:
    f = tmp_path / "fiction.json"
    limits = example(False).limits
    raw = limits.model_dump_json().encode()
    f.write_bytes(raw)
    with pytest.raises(ValueError, match="analog_pack_binding"):
        read_limits(f, hashlib.sha256(raw).hexdigest(), limits.rule_pack_sha256)
    with pytest.raises(ValueError, match="hash_mismatch"):
        read_limits(f, "1" * 64, limits.rule_pack_sha256)


def test_off_net_via_and_rails() -> None:
    e = example(False)
    objects = []
    for obj in e.layout.objects:
        if isinstance(obj, Via):
            obj = obj.model_copy(update={"at": (10, 10)})
        if isinstance(obj, Rect) and obj.object_id == "power":
            obj = obj.model_copy(update={"box": (-50, 20, 50, 28)})
        if isinstance(obj, Device) and obj.object_id == "a1":
            obj = obj.model_copy(update={"at": (-40, 16)})
        objects.append(obj)
    report = audit(Layout(objects=tuple(objects)), e.catalog, e.plan, e.limits)
    assert {"rail_order/supply", "unit_lattice/units", "vias/sense"} <= set(
        report.mandatory_failures
    )
