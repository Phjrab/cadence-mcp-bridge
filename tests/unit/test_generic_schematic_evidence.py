"""Independent circuit declarations, Spectre spellings and signal/axis regressions."""

from pathlib import Path

import pytest

from cadence_mcp_bridge.generic_schematic_evidence import (
    GenericMeasurementRule,
    GenericTraceFrame,
    measure_frame,
    validate_rule_selectors,
    verify_generic_netlist,
)
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase

EXAMPLES = Path(__file__).resolve().parents[2] / "docs/examples/generic-schematic"
MODEL = "/models/gpdk.scs"
CS = b"""simulator lang=spectre
global 0
include "/models/gpdk.scs" section=NN
subckt GsCommonSourceA2 gate drain vdd vss
MAMP (drain gate vss vss) gpdk090_nmos1v w=(1.5u) l=250n as=420f ad=420f ps=3.56u \\
    pd=3.56u m=(1)*(1) simM=(1)*(1)
RLOAD (vdd drain) resistor r=10K
CLOAD (drain vss) capacitor c=100f
ends GsCommonSourceA2
XCORE (vin vout vdd 0) GsCommonSourceA2
VSUP (vdd 0) vsource dc=1 type=dc
VDRIVE (vin 0) vsource dc=400m mag=1 type=dc
simulatorOptions options temp=27
dcOp dc
dcOpInfo info what=oppoint where=rawfile
saveOptions options save=allpub
"""


def case(name="common-source-r2"):
    return GenericSchematicCase.model_validate_json((EXAMPLES / f"{name}.json").read_bytes())


def compare(raw):
    spec = case()
    return verify_generic_netlist(
        spec.definition,
        spec.ground_net,
        raw,
        analysis_kind="dc",
        expected_include=MODEL,
        expected_section="NN",
    )


def test_named_formals_and_equivalent_dimensions():
    original = compare(CS)
    assert compare(CS.replace(b"r=10K", b"r=10k")).semantic_sha256 == original.semantic_sha256
    paired = (
        CS.replace(b"gate drain vdd vss\n", b"vss drain vdd gate\n")
        .replace(b"XCORE (vin vout vdd 0)", b"XCORE (0 vout vdd vin)")
        .replace(b"(1.5u)", b"1500n")
        .replace(b"420f", b"0.42p")
        .replace(b"(1)*(1)", b"(1.0)*(1.00)")
        .replace(b"10K", b"10000")
        .replace(
            b"RLOAD (vdd drain) resistor r=10000\nCLOAD (drain vss) capacitor c=100f",
            b"CLOAD (drain vss) capacitor c=100f\nRLOAD (vdd drain) resistor r=10000",
        )
    )
    result = compare(paired)
    assert original.raw_sha256 != result.raw_sha256
    assert original.semantic_sha256 == result.semantic_sha256
    assert (result.instances, result.cells) == (6, 2)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (b"gate drain vdd vss\n", b"vss drain vdd gate\n"),
        (b"gate vss vss)", b"gate vss vdd)"),
        (b"gpdk090_nmos1v", b"gpdk090_pmos1v"),
        (b"m=(1)*(1)", b"m=(1)*(2)"),
        (b"ad=420f", b"ad=419f"),
        (b"dc=400m", b"dc=450m"),
        (b"100f", b"101f"),
        (b"VSUP (vdd 0)", b"VSUP (0 vdd)"),
        (b"NN", b"SS"),
        (b"temp=27", b"temp=35"),
        (b"temp=27", b"temp=27 scale=2"),
        (b"dcOp dc", b"dcOp dc start=0"),
        (b"dcOp dc", b"dcOp dc\nfoo ac"),
        (b"VDRIVE (vin 0) vsource dc=400m mag=1 type=dc\n", b""),
    ],
)
def test_changed_electrical_input_rejected(old, new):
    assert old in CS
    with pytest.raises(ValueError):
        compare(CS.replace(old, new))


def test_single_generated_formal_must_match_all_internal_and_external_contacts():
    renamed = CS.replace(b"vss", b"_net17")
    assert compare(CS).semantic_sha256 == compare(renamed).semantic_sha256
    for mismatch in (
        renamed.replace(b"XCORE (vin vout vdd 0)", b"XCORE (vin vout 0 vdd)"),
        renamed.replace(b"gate _net17 _net17)", b"gate _net17 vdd)"),
        renamed.replace(b"gate drain vdd _net17", b"gate drain _net16 _net17"),
        renamed.replace(b"_net17", b"other"),
    ):
        with pytest.raises(ValueError):
            compare(mismatch)


def test_all_examples_resolve_selectors_and_pin_source():
    import hashlib

    source = hashlib.sha256((EXAMPLES / "design-basis.md").read_bytes()).hexdigest()
    for name in ("common-source-r2", "current-mirror", "track-hold-r2"):
        spec = case(name)
        assert spec.definition.binding.source_baseline_sha256 == source
        validate_rule_selectors(spec.definition, spec.rules)
    spec = case()
    for invalid in ("/TYPO/MAMP:id", "/XCORE/MAMP:gm", "/XCORE/RLOAD:id", "/XCORE/missing"):
        rule = spec.rules[1].model_copy(update={"signals": (invalid,)})
        with pytest.raises(ValueError):
            validate_rule_selectors(spec.definition, (rule,))


def test_post_freeze_bridge_distinguishes_repeated_internal_nodes():
    spec = case("repeated-bridge")
    assert {r.signals[0] for r in spec.rules} == {
        "/XARRAY/ARM_A/tap",
        "/XARRAY/ARM_B/tap",
        "/XARRAY/pick_a",
        "/XARRAY/pick_b",
    }
    # Independent analytic DC reference, with a ten-kilohm cross load.
    total = (1.0 + 0.25) * 2 / 5
    diff = ((1.0 - 0.25) / 3) / (1 / 3 + 1 / 2 + 2 / 10)
    hi, lo = (total + diff) / 2, (total - diff) / 2
    values = {
        "/XARRAY/pick_a": hi,
        "/XARRAY/pick_b": lo,
        "/XARRAY/ARM_A/tap": (1 + 2 * hi) / 3,
        "/XARRAY/ARM_B/tap": (0.25 + 2 * lo) / 3,
    }
    frame = GenericTraceFrame.model_validate(
        dict(
            analysis="dc",
            axis=(0.0,),
            signals={s: {"unit": "V", "real": (v,)} for s, v in values.items()},
        )
    )
    assert all(m.passed for m in measure_frame(frame, spec.rules))
    signals = frame.signals
    a, b = "/XARRAY/ARM_A/tap", "/XARRAY/ARM_B/tap"
    swapped = frame.model_copy(update={"signals": {**signals, a: signals[b], b: signals[a]}})
    assert {m.name for m in measure_frame(swapped, spec.rules) if not m.passed} == {
        "tap_a",
        "tap_b",
    }


def test_original_floating_output_declarations_are_preserved():
    for original, net in (("common-source", "vout"), ("track-hold", "held")):
        with pytest.raises(ValueError, match=f"floating internal net .*/{net}"):
            case(original)


def test_signed_ac_and_original_units():
    spec = case()
    frame = GenericTraceFrame.model_validate(
        {
            "analysis": "ac",
            "axis": (1000,),
            "signals": {
                "/vin": {"real": (0,), "imag": (1,), "unit": "V"},
                "/vout": {"real": (1,), "imag": (-2,), "unit": "V"},
            },
        }
    )
    (gain,) = measure_frame(frame, spec.rules)
    assert gain.value == -2 and gain.passed
    frame.signals["/vin"] = frame.signals["/vin"].model_copy(update={"imag": (0.0,)})
    with pytest.raises(ValueError, match="zero"):
        measure_frame(frame, spec.rules)
    with pytest.raises(ValueError, match="inventory"):
        measure_frame(frame.model_copy(update={"signals": {}}), spec.rules)


def test_window_checks_endpoints_and_interior_and_measured_resolution():
    rule = GenericMeasurementRule.model_validate(
        dict(
            name="held",
            analysis="tran",
            metric="span",
            signals=("/out",),
            unit="V",
            minimum=0,
            maximum=0.1,
            start=0.5,
            stop=2.5,
            max_gap=1.1,
        )
    )
    frame = GenericTraceFrame.model_validate(
        dict(
            analysis="tran",
            axis=(0, 1, 2, 3),
            signals={"/out": {"real": (0, 1, 0.2, 0.6), "unit": "V"}},
        )
    )
    (metric,) = measure_frame(frame, (rule,))
    assert metric.value == pytest.approx(0.8) and metric.points == 4 and not metric.passed
    for change in ({"max_gap": 0.99}, {"stop": 4}):
        with pytest.raises(ValueError):
            measure_frame(frame, (rule.model_copy(update=change),))
