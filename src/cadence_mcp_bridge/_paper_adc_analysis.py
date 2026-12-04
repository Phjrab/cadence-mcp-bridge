"""Numerical analysis of common-grid analog observations and verified divided-clock codes."""

from __future__ import annotations

import cmath
import csv
import io
import math
from fractions import Fraction
from itertools import pairwise
from typing import Any

from ._paper_adc_rtl import check
from .paper_adc_case import AdcMeasurementManifest, CicAnalysis, ClockedWaveManifest


def analog(
    raw: bytes, m: ClockedWaveManifest, original_columns: list[str]
) -> tuple[list[float], list[int], list[bool], bytes, dict[str, Any]]:
    a, s = m.acquisition, m.signals
    table = csv.reader(io.TextIOWrapper(io.BytesIO(raw), encoding="ascii"), delimiter="\t")
    head = next(table)
    declared = s.model_dump(exclude_none=True)
    cols = [*declared.values(), *m.auxiliary_columns]
    role_index = {role: i for i, role in enumerate(declared)}
    check(
        head == original_columns and len(head) == len(set(head)) and set(head) == set(cols),
        "original native column order or declared signal mapping differs",
    )
    ix = [head.index(k) for k in cols]
    prev = -math.inf

    def sample(t_fs: int) -> list[float]:
        nonlocal prev
        row = next(table, None)
        if row is None or len(row) != len(head):
            raise ValueError("native row count or vector length")
        v = [float(row[i]) for i in ix]
        check(
            all(math.isfinite(z) for z in v)
            and prev < v[0]
            and abs(v[0] * 1e15 - t_fs) <= a.time_tolerance_fs,
            "native signal or time strobe differs",
        )
        prev = v[0]
        return v

    def logic(v: float) -> int | None:
        return 0 if v <= a.plateau_logic_v[0] else 1 if v >= a.plateau_logic_v[1] else None

    sample(0)
    qualification = m.qualification_offsets_fs or a.aperture_fs
    selected = set(qualification)
    center = qualification.index(0)
    edges = []
    bits = []
    valid = []
    source_errors = []
    worst_margin = math.inf
    phases = [
        dict(
            samples=0,
            correct_clocks=0,
            below_low_headroom=0,
            above_high_headroom=0,
            resolved_feedback=0,
            feedback_within_tolerance=0,
        )
        for _ in a.plateau_fs
    ]
    ph_error = 0.0
    # Integer phase arithmetic avoids bin shifts from floating-point modulo.
    period = Fraction(str(a.fast_hz)) / Fraction(str(a.tone_hz))
    density_bins: list[list[tuple[float, int]]] = [[] for _ in range(a.density_phase_bins)]
    vector = io.StringIO()
    w = csv.writer(vector, lineterminator="\n")
    w.writerow(["index", "time_s", "input_v", "bit"])
    for i in range(a.edge_count):
        origin = i * a.period_fs
        all_samples = [sample(origin + a.first_edge_fs + d) for d in a.aperture_fs]
        window = [z for d, z in zip(a.aperture_fs, all_samples, strict=True) if d in selected]
        t, clock, value, vin = window[center][:4]
        bit = int(value > (a.clock_threshold_v if a.bit_threshold_v is None else a.bit_threshold_v))
        rail = a.logic_high_v if bit else a.logic_low_v
        margin = min(min(z[2] - rail[0], rail[1] - z[2]) for z in window)
        worst_margin = min(worst_margin, margin)
        u, v = (
            window[center - 1 : center + 1]
            if clock >= a.clock_threshold_v
            else window[center : center + 2]
        )
        clock_good = False
        if u[1] < a.clock_threshold_v <= v[1]:
            crossing = u[0] + (a.clock_threshold_v - u[1]) * (v[0] - u[0]) / (v[1] - u[1])
            clock_good = (
                abs(crossing - t) * 1e15 <= a.time_tolerance_fs
                and window[0][1] <= a.plateau_logic_v[0]
                and window[-1][1] >= a.plateau_logic_v[1]
                and all(j[1] <= k[1] + 1e-12 for j, k in pairwise(window))
            )
        gap = max((v[0] - u[0]) * 1e15 for u, v in pairwise(window))
        valid.append(
            clock_good and margin >= 0 and gap <= a.maximum_aperture_gap_fs + a.time_tolerance_fs
        )
        bits.append(bit)
        edges.append(t)
        w.writerow([i, format(t, ".17g"), format(vin, ".17g"), bit])
        source_errors.append(
            abs(vin - (a.input_dc_v + a.input_peak_v * math.sin(2 * math.pi * a.tone_hz * t)))
        )
        if i >= a.density_skip_edges:
            idx = (
                (i * period.denominator % period.numerator)
                * a.density_phase_bins
                // period.numerator
            )
            density_bins[idx].append(((vin - a.ref_low_v) / (a.ref_high_v - a.ref_low_v), bit))
        for j, d in enumerate(a.plateau_fs):
            ph = sample(origin + d)
            state = logic(ph[2])
            if i >= a.rail_observation_skip:
                p = phases[j]
                p["samples"] += 1
                if s.phase1 is not None:
                    observed = (logic(ph[role_index["phase1"]]), logic(ph[role_index["phase2"]]))
                    p["correct_clocks"] += int(observed == ((1, 0) if j == 0 else (0, 1)))
                if s.integrator is not None:
                    v_int = ph[role_index["integrator"]]
                    p["below_low_headroom"] += int(v_int < a.low_headroom_v)
                    p["above_high_headroom"] += int(v_int > a.high_headroom_v)
                if state is not None and s.feedback is not None:
                    p["resolved_feedback"] += 1
                    err = abs(ph[role_index["feedback"]] - (a.ref_high_v if state else a.ref_low_v))
                    ph_error = max(ph_error, err)
                    p["feedback_within_tolerance"] += int(err <= a.feedback_tolerance_v)
    sample(a.stop_fs)
    check(next(table, None) is None, "unexpected trailing native samples")
    pop = [
        (math.fsum(x for x, _ in g) / len(g), sum(b for _, b in g) / len(g))
        for g in density_bins
        if g
    ]
    xa = math.fsum(x for x, _ in pop) / len(pop)
    ya = math.fsum(y for _, y in pop) / len(pop)
    xx = math.fsum((x - xa) ** 2 for x, _ in pop)
    yy = math.fsum((y - ya) ** 2 for _, y in pop)
    xy = math.fsum((x - xa) * (y - ya) for x, y in pop)
    stats = dict(
        edges=len(edges),
        qualified_edges=sum(valid),
        worst_aperture_margin_v=worst_margin,
        maximum_input_sine_error_v=max(source_errors),
        phase_stats=phases,
        phase_roles_observed={
            "phase_pair": s.phase1 is not None,
            "integrator": s.integrator is not None,
            "feedback": s.feedback is not None,
        },
        maximum_resolved_feedback_error_v=ph_error
        if any(p["resolved_feedback"] for p in phases)
        else None,
        density_slope=xy / xx if xx > 0 and len(pop) == len(density_bins) else None,
        density_pearson=xy / math.sqrt(xx * yy)
        if xx * yy > 0 and len(pop) == len(density_bins)
        else None,
        density_bin_populations=[len(g) for g in density_bins],
    )
    return edges, bits, valid, vector.getvalue().encode("ascii"), stats


def db(a: float, b: float) -> float | None:
    return 10 * math.log10(a / b) if a > 0 and b > 0 else None


def spectra(
    m: AdcMeasurementManifest, v: CicAnalysis, codes: list[tuple[int, int]], valid: list[bool]
) -> dict[str, Any]:
    r = v.actual_divider
    n = v.fft_count
    rate = v.output_rate_hz
    selected = [(i, x) for i, x in codes if v.fft_first_edge <= i <= v.fft_last_edge]
    check(
        len(selected) == n
        and selected[0][0] == v.fft_first_edge
        and selected[-1][0] == v.fft_last_edge,
        "actual strobes differ from declared FFT range",
    )
    counts = [0]
    for ok in valid:
        counts.append(counts[-1] + int(not ok))
    supports = [(i - 2 - 2 * r - 3 * (r - 1), i - 2 - 2 * r) for i, _ in selected]
    check(supports[0][0] >= v.minimum_fir_ancestor, "startup intersects required FIR support")
    y = [(x if v.interpret == "signed" else x % (1 << v.width)) for _, x in selected]
    avg = math.fsum(y) / n
    k = round(m.acquisition.tone_hz * n / rate)
    bands = []
    for window in v.windows:
        width = int(window == "periodic_hann")
        w = [(0.5 - 0.5 * math.cos(2 * math.pi * j / n)) if width else 1.0 for j in range(n)]
        gain = math.fsum(x * x for x in w) / n
        z = [weight * (value - avg) for weight, value in zip(w, y, strict=True)]
        powers = []
        for j in range(n // 2 + 1):
            val = sum(a * cmath.exp((-2j * math.pi * j / n) * i) for i, a in enumerate(z)) / n
            powers.append((1 if j in (0, n // 2) else 2) * abs(val) ** 2 / gain)
        check(
            math.isclose(
                sum(powers), math.fsum(x * x for x in z) / (n * gain), rel_tol=1e-10, abs_tol=1e-12
            ),
            "Parseval power check",
        )
        for band in v.bandwidths_hz:
            eligible = set(range(1, math.floor(band * n / rate + 1e-10) + 1))
            signal = set(range(k - width, k + width + 1)) & eligible
            harmonic: set[int] = set()
            for h in v.harmonics:
                alias = min((k * h) % n, n - (k * h) % n)
                harmonic.update(range(alias - width, alias + width + 1))
            harmonic = (harmonic & eligible) - signal
            noise = eligible - signal - harmonic
            ps, pd, pn = (math.fsum(powers[j] for j in bins) for bins in (signal, harmonic, noise))
            sn = db(ps, pn + pd)
            bands.append(
                dict(
                    window=window,
                    bandwidth_hz=band,
                    snr_db=db(ps, pn),
                    sinad_db=sn,
                    enob_bits=(sn - 1.76) / 6.02 if sn is not None else None,
                    thd_dbc=db(pd, ps),
                    fundamental_bins=sorted(signal),
                    masked_harmonic_bins=sorted(harmonic),
                )
            )
    return dict(
        actual_divider=r,
        output_rate_hz=rate,
        output_count=len(codes),
        fft_count=n,
        first_fft_edge=selected[0][0],
        last_fft_edge=selected[-1][0],
        tone_bin=k,
        earliest_fir_input=supports[0][0],
        latest_fir_input=supports[-1][1],
        qualified_output_supports=sum(
            counts[last + 1] == counts[first] for first, last in supports
        ),
        signed_code_extrema=[min(y), max(y)],
        bands=bands,
    )
