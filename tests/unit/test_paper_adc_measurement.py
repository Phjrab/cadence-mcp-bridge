"""Synthetic acquisition with a different clock, tone, width, divider, hierarchy and length."""

from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from cadence_mcp_bridge import _paper_adc_rtl as rtl
from cadence_mcp_bridge._paper_adc_analysis import analog, spectra
from cadence_mcp_bridge.paper_adc_measurement import measure, read_manifest, verify_inputs


def js(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True).encode("ascii")


def fixture(root: Path) -> Path:
    # The PSF and custody are test inputs; no native result is claimed by this fixture.
    settings = root / "support"
    settings.mkdir()
    results = root / "results"
    results.mkdir()
    decl: dict[str, Any] = dict(
        clock_fs_hz=2_000_000.0,
        input_frequency_hz=31_250.0,
        input_dc_v=0.9,
        input_amplitude_peak_v=0.25,
        clock_edges=224,
        stop_fs=112_000_000_000,
        period_fs=500_000_000,
        rising_fs=30_500_000,
        pulse_start_fs=30_000_000,
        clock_window_offsets_fs=[-800000, -400000, 0, 400000, 800000],
        phase_plateau_offsets_from_pulse_start_fs=[125_000_000, 375_000_000],
        logic_low_v=[-0.1, 0.2],
        logic_high_v=[1.7, 2.1],
        time_tolerance_s=2e-15,
        strobe_count=1570,
        signal_order=["clockB", "p_sig", "cmpB", "pA", "pB", "Xint/out", "dacB"],
    )
    deck = b"host unit-test circuit\n"
    reader = b"test reader\n"
    decl["deck_sha256"] = rtl.sha(deck)
    (settings / "long-input.scs").write_bytes(deck)
    (settings / "export.ocn").write_bytes(reader)
    (settings / "criteria.json").write_bytes(js(decl))
    nodes = dict(
        time="time",
        clock="clockB",
        bit="cmpB",
        analog_input="p_sig",
        phase1="pA",
        phase2="pB",
        integrator="Xint/out",
        feedback="dacB",
    )
    file_order = ["time", "pB", "p_sig", "dacB", "clockB", "cmpB", "pA", "Xint/out"]
    f = io.StringIO()
    w = csv.DictWriter(f, fieldnames=file_order, delimiter="\t", lineterminator="\n")
    w.writeheader()

    def row(t_fs: int, clk: float, b: int, phase: int) -> None:
        t = t_fs * 1e-15
        w.writerow(
            dict(
                time=t,
                p_sig=0.9 + 0.25 * math.sin(2 * math.pi * 31250 * t),
                pB=2 * (1 - phase),
                dacB=0.65 + 0.5 * b,
                clockB=clk,
                cmpB=2 * b,
                pA=2 * phase,
                **{"Xint/out": 0.6},
            )
        )

    row(0, 0, 0, 0)
    accum = 0.0
    for i in range(224):
        accum += 0.5 + 0.45 * math.sin(2 * math.pi * i / 64)
        b = int(accum >= 1)
        accum -= b
        for vclk, offset in zip(
            [0.0, 0.2, 1.0, 1.8, 2.0], decl["clock_window_offsets_fs"], strict=True
        ):
            row(i * 500000000 + 30500000 + offset, vclk, b, 0)
        row(i * 500000000 + 155000000, 2, b, 1)
        row(i * 500000000 + 405000000, 0, b, 0)
    row(112000000000, 0, 0, 0)
    wave = f.getvalue().encode("ascii")
    (results / "wave.tsv").write_bytes(wave)
    m = dict(
        schema_version=1,
        circuit="DifferentInput",
        operation_id="8dda9ce6-eef1-4ecf-8806-677aecb65a10",
        source_operation_id="6a1cba89-fcc2-48a3-be2b-5cf398d5fb38",
        parent_revision_sha256="2" * 64,
        plan_sha256="3" * 64,
        execution_input_sha256=rtl.sha(deck),
        reader_sha256=rtl.sha(reader),
        criteria_sha256=rtl.sha(js(decl)),
        compiler_sha256="a" * 64,
        vvp_sha256="b" * 64,
        expected_wave_rows=1570,
        maximum_wave_bytes=256_000,
        signals=nodes,
        acquisition=dict(
            fast_hz=2e6,
            tone_hz=31250.0,
            input_dc_v=0.9,
            input_peak_v=0.25,
            ref_low_v=0.65,
            ref_high_v=1.15,
            supply_low_v=0.0,
            supply_high_v=2.0,
            logic_low_v=[-0.1, 0.2],
            logic_high_v=[1.7, 2.1],
            clock_threshold_v=1.0,
            plateau_logic_v=[0.2, 1.8],
            edge_count=224,
            stop_fs=112000000000,
            first_edge_fs=30500000,
            period_fs=500000000,
            aperture_fs=decl["clock_window_offsets_fs"],
            plateau_fs=[155000000, 405000000],
            time_tolerance_fs=2.0,
            maximum_aperture_gap_fs=800000,
            density_skip_edges=32,
            density_phase_bins=8,
            rail_observation_skip=32,
            low_headroom_v=0.1,
            high_headroom_v=1.9,
            feedback_tolerance_v=0.01,
        ),
        rtl=[
            dict(
                variant="syntax_repaired",
                width=12,
                interpret="signed",
                k=6,
                actual_divider=8,
                output_rate_hz=250000.0,
                fft_count=16,
                fft_first_edge=99,
                fft_last_edge=219,
                minimum_fir_ancestor=32,
                bandwidths_hz=[125000.0, 70000.0],
                windows=["rectangular", "periodic_hann"],
                harmonics=[2, 3],
            )
        ],
    )
    record = dict(
        operation_id=m["operation_id"],
        source_operation_id=m["source_operation_id"],
        source_input_sha256=m["parent_revision_sha256"],
        plan_sha256=m["plan_sha256"],
        input_sha256=m["execution_input_sha256"],
        criteria_sha256=m["criteria_sha256"],
        reader_sha256=m["reader_sha256"],
        wave_sha256=rtl.sha(wave),
        wave_bytes=len(wave),
        psf_tree_sha256="e" * 64,
        samples=1570,
        t_first_s=0.0,
        t_last_s=0.000112,
        columns=file_order,
    )
    (results / "result.json").write_bytes(js(record))
    result_sha = rtl.sha(js(record))
    closure = {
        k: record[k]
        for k in [
            "operation_id",
            "source_input_sha256",
            "input_sha256",
            "plan_sha256",
            "wave_sha256",
            "psf_tree_sha256",
        ]
    }
    events = []
    prior = "1" * 64
    for revision, phase in enumerate(
        ("RESERVED", "DISPATCHED", "RUNNING", "EXTRACTING", "SUCCEEDED"), 1
    ):
        event = dict(
            operation_id=m["operation_id"],
            plan_sha256=m["plan_sha256"],
            revision=revision,
            phase=phase,
            previous_sha256=prior,
            evidence_sha256=result_sha if phase == "SUCCEEDED" else "0" * 64,
        )
        events.append(event)
        prior = rtl.sha(json.dumps(event, sort_keys=True, separators=(",", ":")).encode("ascii"))
    closure.update(
        result_sha256=result_sha,
        events=events,
        reservation_closure={"operation_id": m["operation_id"]},
        raw_bytes=len(wave),
    )
    (results / "custody.json").write_bytes(js(closure))
    p = root / "measurement.json"
    p.write_bytes(js(m))
    return p


def test_different_grid_names_width_divider_and_mixed_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = fixture(tmp_path)
    case = read_manifest(m)
    verify_inputs(case, tmp_path)

    def simulated(_m: Any, v: Any, _artifacts: Any, _edges: Any, bits: Any) -> bytes:
        outputs = dict(rtl.fir_stream(bits, v))
        data = []
        for i, b in enumerate(bits):
            slow = int(i % 8 in [3, 4, 5, 6])
            coded = rtl.wrap(0 if b else 16383, v.width)
            data.append("T " + " ".join(map(str, [i, slow, coded, *([0] * 8), outputs.get(i, 0)])))
        return ("\n".join(data) + "\n").encode("ascii")

    monkeypatch.setattr(rtl, "run_fresh", simulated)
    result = measure(m, tmp_path, tmp_path / "out")
    assert result["analog"]["qualified_edges"] == 224
    assert result["operation_id"] == str(case.operation_id)
    v = result["variants"]["syntax_repaired"]
    assert (v["tone_bin"], v["earliest_fir_input"], v["output_count"]) == (2, 60, 28)
    assert v["qualified_output_supports"] == 16 and len(v["bands"]) == 4

    def forbidden(*args: Any) -> bytes:
        raise AssertionError("cached result relaunched")

    monkeypatch.setattr(rtl, "run_fresh", forbidden)
    assert measure(m, tmp_path, tmp_path / "out") == result
    closure = tmp_path / "results/custody.json"
    source = json.loads(closure.read_bytes())
    source["operation_id"] = "different"
    closure.write_bytes(js(source))
    with pytest.raises(ValueError, match="different case"):
        measure(m, tmp_path, tmp_path / "out")


def test_coherent_spectrum_of_known_signal_distortion_and_noise(tmp_path: Path) -> None:
    case = read_manifest(fixture(tmp_path))
    variant = case.rtl[0]
    # Coherent cosine, its second harmonic, and an uncorrelated-bin spur.
    codes = []
    for j in range(variant.fft_count):
        phase = 2 * math.pi * j / variant.fft_count
        value = round(1000 * math.cos(2 * phase) + 100 * math.cos(4 * phase) + 10 * math.cos(phase))
        codes.append((variant.fft_first_edge + j * variant.actual_divider, value))
    report = spectra(case, variant, codes, [True] * case.acquisition.edge_count)
    band = next(
        b
        for b in report["bands"]
        if b["window"] == "rectangular" and b["bandwidth_hz"] == variant.output_rate_hz / 2
    )
    assert band["fundamental_bins"] == [2] and band["masked_harmonic_bins"] == [4, 6]
    # Rounding each synthetic code to an integer introduces sub-LSB quantization.
    assert band["snr_db"] == pytest.approx(40, abs=0.3)
    assert band["sinad_db"] == pytest.approx(10 * math.log10(1000**2 / (100**2 + 10**2)), abs=0.1)
    flat = [(cycle, 23) for cycle, _ in codes]
    for result in spectra(case, variant, flat, [True] * case.acquisition.edge_count)["bands"]:
        assert result["sinad_db"] is None and result["enob_bits"] is None


def test_reject_wrong_divider_or_changed_wave(tmp_path: Path) -> None:
    m = fixture(tmp_path)
    raw = m.read_bytes()
    d = json.loads(raw)
    d["rtl"][0]["actual_divider"] = 6
    m.write_bytes(js(d))
    with pytest.raises(ValueError, match="divider"):
        read_manifest(m)
    m.write_bytes(raw)
    wave = tmp_path / "results/wave.tsv"
    wave.write_bytes(wave.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="terminal custody"):
        measure(m, tmp_path, tmp_path / "out")


def test_reject_swapped_roles_and_replaced_native_history(tmp_path: Path) -> None:
    path = fixture(tmp_path)
    raw = path.read_bytes()
    recipe = json.loads(raw)
    s = recipe["signals"]
    s["analog_input"], s["bit"] = s["bit"], s["analog_input"]
    path.write_bytes(js(recipe))
    with pytest.raises(ValueError, match="role mapping"):
        verify_inputs(read_manifest(path), tmp_path)
    path.write_bytes(raw)
    closure = tmp_path / "results/custody.json"
    c = json.loads(closure.read_bytes())
    c["events"][1]["evidence_sha256"] = "f" * 64
    closure.write_bytes(js(c))
    with pytest.raises(ValueError, match="history"):
        measure(path, tmp_path, tmp_path / "out")


def test_four_columns_without_auxiliary_phase_nodes(tmp_path: Path) -> None:
    path = fixture(tmp_path)
    m = json.loads(path.read_bytes())
    for name in ("phase1", "phase2", "integrator", "feedback"):
        del m["signals"][name]
    m["acquisition"]["plateau_fs"] = []
    m["expected_wave_rows"] = 2 + 224 * 5
    path.write_bytes(js(m))
    columns = ["time", "cmpB", "p_sig", "clockB"]
    f = io.StringIO()
    w = csv.writer(f, delimiter="\t", lineterminator="\n")
    w.writerow(columns)
    with (tmp_path / "results/wave.tsv").open(newline="") as inp:
        for i, row in enumerate(csv.DictReader(inp, delimiter="\t")):
            if i in (0, 1569) or (i - 1) % 7 < 5:
                w.writerow([row[k] for k in columns])
    edges, bits, valid, _, summary = analog(f.getvalue().encode(), read_manifest(path), columns)
    assert len(edges) == len(bits) == sum(valid) == 224
    assert summary["phase_stats"] == [] and summary["maximum_resolved_feedback_error_v"] is None


def test_analog_only_capture_uses_original_custody_and_all_native_rows(tmp_path: Path) -> None:
    from cadence_mcp_bridge.paper_adc_measurement import measure_apertures

    path = fixture(tmp_path)
    source = json.loads(path.read_bytes())
    for k in ("rtl", "compiler_sha256", "vvp_sha256"):
        source.pop(k)
    out = tmp_path / "apertures"
    out.mkdir()
    report = measure_apertures(js(source), tmp_path, out)
    assert report["edges"] == source["acquisition"]["edge_count"]
    assert report["actual_wave_rows"] == source["expected_wave_rows"]
    assert (out / "decisions.csv").is_file()
    assert "variants" not in report
    source["operation_id"] = str(uuid4())
    with pytest.raises(ValueError):
        measure_apertures(js(source), tmp_path, out)


def test_declared_diagnostics_are_checked_even_outside_primary_window(tmp_path: Path) -> None:
    path = fixture(tmp_path)
    m = json.loads(path.read_bytes())
    m["auxiliary_columns"] = ["/extra"]
    m["qualification_offsets_fs"] = [-400000, 0, 400000]
    path.write_bytes(js(m))
    source = read_manifest(path)
    lines = (tmp_path / "results/wave.tsv").read_text().splitlines()
    head = lines[0].split("\t") + ["/extra"]
    fields = lines[2 + 7].split("\t")
    fields[head.index("cmpB")] = "0.9"
    lines[2 + 7] = "\t".join(fields)
    raw = ("\t".join(head) + "\n" + "".join(x + "\t1\n" for x in lines[1:])).encode()
    assert analog(raw, source, head)[2][1]
    assert not analog(raw, source.model_copy(update={"qualification_offsets_fs": None}), head)[2][1]
    with pytest.raises(ValueError, match="native signal"):
        analog(raw.replace(b"\t1\n", b"\tnan\n", 1), source, head)
    m["qualification_offsets_fs"] = [-1, 0, 1]
    path.write_bytes(js(m))
    with pytest.raises(ValueError, match="qualification"):
        read_manifest(path)


def test_irregular_predeclared_grid_and_criteria_binding(tmp_path: Path) -> None:
    from cadence_mcp_bridge.paper_irregular import verify_plan

    path = fixture(tmp_path)
    m = json.loads(path.read_bytes())
    for key in ("rtl", "compiler_sha256", "vvp_sha256", "acquisition", "signals"):
        m.pop(key)
    m.update(nodes=["/a", "/b/c"], times_fs=[0, 7, 89], time_tolerance_fs=1, expected_wave_rows=3)
    c = tmp_path / "support/criteria.json"
    c.write_bytes(
        js(
            dict(
                operation_id=m["operation_id"],
                source_operation_id=m["source_operation_id"],
                source_input_sha256=m["parent_revision_sha256"],
                deck_sha256=m["execution_input_sha256"],
                reader_sha256=m["reader_sha256"],
                stop_fs=89,
                strobe_count=3,
                timestamp_table_sha256=rtl.sha(b"0\n7\n89\n"),
                time_tolerance_s=1e-15,
                signal_order=["a", "b.c"],
            )
        )
    )
    m["criteria_sha256"] = rtl.sha(c.read_bytes())
    assert verify_plan(js(m), tmp_path).times_fs == (0, 7, 89)
    m["times_fs"][1] = 8
    with pytest.raises(ValueError, match="irregular input"):
        verify_plan(js(m), tmp_path)
