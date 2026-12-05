"""Measure a registered native capture using the case's signal map, timebase and CIC parameters."""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path
from typing import Any

from ._paper_adc_analysis import analog, spectra
from ._paper_adc_rtl import check, put, read_or_replay, sha
from .paper_adc_case import (
    AdcMeasurementManifest,
    CaptureManifest,
    ClockedWaveManifest,
    read_manifest,
)

__all__ = ["AdcMeasurementManifest", "read_manifest", "verify_inputs", "measure"]


def data(root: Path, name: str, bound: int) -> bytes:
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not 0 < path.stat().st_size <= bound:
        raise ValueError("missing, outside or oversized measurement artifact")
    return path.read_bytes()


def verify_inputs(m: ClockedWaveManifest, root: Path) -> None:
    """Check predeclared measurements against the protected original executable inputs."""
    c_raw = data(root, m.files.criteria, 128 * 1024)
    check(
        sha(c_raw) == m.criteria_sha256
        and sha(data(root, m.files.reader, 2 * 1024**2)) == m.reader_sha256
        and sha(data(root, m.files.deck, 16 * 1024**2)) == m.execution_input_sha256,
        "scope, simulator deck, or original reader digest mismatch",
    )
    c = json.loads(c_raw)
    a = m.acquisition
    s = m.signals
    expected_signal_order = [
        s.clock,
        s.analog_input,
        s.bit,
        s.phase1,
        s.phase2,
        s.integrator,
        s.feedback,
        *m.auxiliary_columns,
    ]

    def canonical_node(node: str) -> str:
        return node.removeprefix("/").replace(".", "/")

    check(
        [canonical_node(node) for node in c["signal_order"]]
        == [canonical_node(node) for node in expected_signal_order if node is not None],
        "acquisition role mapping differs from the original reader",
    )
    # Compare fields whose physical meaning is defined by the native strobe acquisition.
    check(
        c["deck_sha256"] == m.execution_input_sha256
        and c["clock_edges"] == a.edge_count
        and c["stop_fs"] == a.stop_fs
        and c["period_fs"] == a.period_fs
        and c["rising_fs"] == a.first_edge_fs
        and c["strobe_count"] == m.expected_wave_rows
        and c["clock_fs_hz"] == a.fast_hz
        and c["input_frequency_hz"] == a.tone_hz
        and c["input_dc_v"] == a.input_dc_v
        and c["input_amplitude_peak_v"] == a.input_peak_v
        and c["clock_window_offsets_fs"] == list(a.aperture_fs)
        and tuple(c["pulse_start_fs"] + v for v in c["phase_plateau_offsets_from_pulse_start_fs"])
        == a.plateau_fs
        and c["logic_low_v"] == list(a.logic_low_v)
        and c["logic_high_v"] == list(a.logic_high_v)
        and abs(a.time_tolerance_fs - c["time_tolerance_s"] * 1e15) < 1e-10,
        "measurement grid, operating conditions or rail criteria differ from the native recipe",
    )


def native(m: ClockedWaveManifest, root: Path) -> tuple[bytes, dict[str, Any], dict[str, Any], str]:
    return verified_capture(m, root, m.acquisition.stop_fs, m.acquisition.time_tolerance_fs)


def verified_capture(
    m: CaptureManifest, root: Path, stop_fs: int, tolerance_fs: float
) -> tuple[bytes, dict[str, Any], dict[str, Any], str]:
    record_raw = data(root, m.files.result, 128 * 1024)
    record = json.loads(record_raw)
    custody_raw = data(root, m.files.custody, 256 * 1024)
    custody = json.loads(custody_raw)
    wave = data(root, m.files.waveform, m.maximum_wave_bytes)
    check(
        record["operation_id"] == custody["operation_id"] == str(m.operation_id)
        and record["source_operation_id"] == str(m.source_operation_id)
        and record["source_input_sha256"]
        == custody["source_input_sha256"]
        == m.parent_revision_sha256
        and record["plan_sha256"] == custody["plan_sha256"] == m.plan_sha256
        and record["input_sha256"] == custody["input_sha256"] == m.execution_input_sha256
        and record["criteria_sha256"] == m.criteria_sha256
        and record["reader_sha256"] == m.reader_sha256,
        "original ADC result or protected parent belongs to a different case",
    )
    result_sha = sha(record_raw)
    events = custody["events"]
    check(
        [event["phase"] for event in events]
        == ["RESERVED", "DISPATCHED", "RUNNING", "EXTRACTING", "SUCCEEDED"],
        "native terminal journal sequence",
    )
    for idx, event in enumerate(events, 1):
        check(
            event["operation_id"] == str(m.operation_id)
            and event["plan_sha256"] == m.plan_sha256
            and event["revision"] == idx,
            "original per-phase operation binding",
        )
    for prev, following in pairwise(events):
        previous = sha(json.dumps(prev, sort_keys=True, separators=(",", ":")).encode("ascii"))
        check(following["previous_sha256"] == previous, "native journal history changed")
    check(
        custody["reservation_closure"]["operation_id"] == str(m.operation_id),
        "reservation belongs to a different case",
    )
    last = events[-1]
    psf = custody["psf_tree_sha256"]
    check(
        isinstance(psf, str)
        and len(psf) == 64
        and all(c in "0123456789abcdef" for c in psf)
        and record["psf_tree_sha256"] == psf
        and last["phase"] == "SUCCEEDED"
        and custody["reservation_closure"]
        and custody["result_sha256"] == last["evidence_sha256"] == result_sha
        and record["wave_sha256"] == custody["wave_sha256"] == sha(wave)
        and record["wave_bytes"] == custody["raw_bytes"] == len(wave)
        and record["samples"] == m.expected_wave_rows
        and abs(record["t_first_s"] * 1e15) <= tolerance_fs
        and abs(record["t_last_s"] * 1e15 - stop_fs) <= tolerance_fs,
        "incomplete original native waveform or terminal custody",
    )
    for expected, value in [
        (m.expected_result_sha256, result_sha),
        (m.expected_wave_sha256, sha(wave)),
        (m.expected_psf_sha256, psf),
    ]:
        check(expected is None or expected == value, "retained golden output hash differs")
    from cadence_mcp_bridge.paper_tran_trace import span

    with span("native_report", str(m.operation_id)) as timing:
        for key in (
            "finished_unix",
            "overall_seconds",
            "spectre_wall_seconds",
            "reader_wall_seconds",
        ):
            if type(record.get(key)) in (int, float) and 0 <= record[key] < 1e12:
                timing[key] = record[key]
        timing["wave_bytes"] = len(wave)
    return wave, record, custody, sha(custody_raw)


def measure(manifest_path: Path, artifacts_dir: Path, output: Path) -> dict[str, Any]:
    m = read_manifest(manifest_path)
    verify_inputs(m, artifacts_dir)
    wave, record, custody, custody_sha = native(m, artifacts_dir)
    edges, bits, valid, vector, stats = analog(wave, m, record["columns"])
    output.mkdir(parents=True, exist_ok=True)
    recipe_sha = sha(manifest_path.read_bytes())
    binding = json.dumps(
        dict(
            manifest_sha256=recipe_sha,
            wave_sha256=record["wave_sha256"],
            operation_id=str(m.operation_id),
        ),
        sort_keys=True,
    ).encode("ascii")
    put(output / "case-binding.json", binding)
    put(output / "decisions.csv", vector)
    variants = {}
    for v in m.rtl:
        codes, identity = read_or_replay(
            m, v, artifacts_dir, output, edges, bits, record["wave_sha256"], sha(vector)
        )
        summary = spectra(m, v, codes, valid)
        variants[v.variant] = dict(identity=identity, **summary)
        csv_text = "cycle,edge_s,adc_signed,first_fir_input,last_fir_input\n" + "".join(
            f"{i},{edges[i]:.17g},{x},{i - 2 - 2 * v.actual_divider - 3 * (v.actual_divider - 1)},"
            f"{i - 2 - 2 * v.actual_divider}\n"
            for i, x in codes
        )
        put(output / (v.variant + "-codes.csv"), csv_text.encode("ascii"))
    report = dict(
        schema_version=1,
        circuit=m.circuit,
        operation_id=str(m.operation_id),
        source_operation_id=str(m.source_operation_id),
        parent_revision_sha256=m.parent_revision_sha256,
        plan_sha256=m.plan_sha256,
        execution_input_sha256=m.execution_input_sha256,
        manifest_sha256=recipe_sha,
        reader_sha256=m.reader_sha256,
        criteria_sha256=m.criteria_sha256,
        psf_sha256=record["psf_tree_sha256"],
        wave_sha256=record["wave_sha256"],
        terminal_result_sha256=custody["result_sha256"],
        custody_sha256=custody_sha,
        actual_wave_rows=record["samples"],
        actual_wave_bytes=len(wave),
        decisions_sha256=sha(vector),
        measurement_basis="native deterministic transient with sequential Icarus replay",
        analog=stats,
        variants=variants,
    )
    put(
        output / "measurement.json",
        (json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("ascii"),
    )
    return report


def measure_apertures(raw: bytes, root: Path, output: Path) -> dict[str, Any]:
    """Measure original clocked analog samples without requiring an FFT-length record."""
    m = ClockedWaveManifest.model_validate_json(raw)
    verify_inputs(m, root)
    wave, record, custody, custody_sha = native(m, root)
    _, bits, valid, vector, stats = analog(wave, m, record["columns"])
    put(output / "decisions.csv", vector)
    transitions = sum(a != b for a, b in pairwise(bits))
    return dict(
        operation_id=str(m.operation_id),
        plan_sha256=m.plan_sha256,
        execution_input_sha256=m.execution_input_sha256,
        wave_sha256=record["wave_sha256"],
        psf_sha256=record["psf_tree_sha256"],
        terminal_result_sha256=custody["result_sha256"],
        custody_sha256=custody_sha,
        actual_wave_rows=record["samples"],
        decisions_sha256=sha(vector),
        edges=len(bits),
        qualified_edges=sum(valid),
        **(
            {"qualification_offsets_fs": list(m.qualification_offsets_fs)}
            if m.qualification_offsets_fs
            else {}
        ),
        ones=sum(bits),
        transitions=transitions,
        analog=stats,
    )
