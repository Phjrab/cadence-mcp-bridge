"""Bound measurement recipes for native time-strobe captures and Appendix CIC analysis."""

from __future__ import annotations

import math
from itertools import pairwise
from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Sha = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Node = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_/.$-]+$")]
FsTime = Annotated[int, Field(ge=0, lt=2**63)]


class Recipe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, strict=True)


class SignalMap(Recipe):
    time: Node
    clock: Node
    bit: Node
    analog_input: Node
    phase1: Node | None = None
    phase2: Node | None = None
    integrator: Node | None = None
    feedback: Node | None = None

    @model_validator(mode="after")
    def distinct(self) -> Self:
        declared = self.model_dump(exclude_none=True)
        if len(set(declared.values())) != len(declared) or (self.phase1 is None) != (
            self.phase2 is None
        ):
            raise ValueError("signal roles require distinct original columns")
        return self


class ClockAperture(Recipe):
    fast_hz: Annotated[float, Field(gt=0)]
    tone_hz: Annotated[float, Field(gt=0)]
    input_dc_v: float
    input_peak_v: Annotated[float, Field(gt=0)]
    ref_low_v: float
    ref_high_v: float
    supply_low_v: float
    supply_high_v: float
    logic_low_v: tuple[float, float]
    logic_high_v: tuple[float, float]
    clock_threshold_v: float
    bit_threshold_v: float | None = None
    plateau_logic_v: tuple[float, float]
    edge_count: Annotated[int, Field(ge=2, le=1_000_000)]
    stop_fs: FsTime
    first_edge_fs: FsTime
    period_fs: Annotated[int, Field(gt=0)]
    aperture_fs: tuple[int, ...]
    plateau_fs: tuple[FsTime, ...]
    time_tolerance_fs: Annotated[float, Field(gt=0)]
    maximum_aperture_gap_fs: Annotated[int, Field(gt=0)]
    density_skip_edges: Annotated[int, Field(ge=0)]
    density_phase_bins: Annotated[int, Field(ge=2, le=256)]
    rail_observation_skip: Annotated[int, Field(ge=0)]
    low_headroom_v: float
    high_headroom_v: float
    feedback_tolerance_v: Annotated[float, Field(gt=0)]

    @model_validator(mode="after")
    def check(self) -> Self:
        offsets = self.aperture_fs
        times = [self.first_edge_fs + k for k in offsets] + list(self.plateau_fs)
        if (
            not math.isclose(self.fast_hz * self.period_fs, 1e15, rel_tol=1e-12)
            or not 0 < self.tone_hz < self.fast_hz / 2
            or len(offsets) < 3
            or len(self.plateau_fs) not in (0, 2)
            or offsets[0] >= 0
            or offsets[-1] <= 0
            or 0 not in offsets
            or times != sorted(set(times))
            or times[0] <= 2
            or self.period_fs // 2 <= abs(offsets[0]) + 2
            or times[-1] >= self.period_fs
            or min(b - a for a, b in pairwise(times)) <= 2 * self.time_tolerance_fs
            or self.stop_fs <= (self.edge_count - 1) * self.period_fs + times[-1]
            or not self.logic_low_v[0]
            < self.logic_low_v[1]
            < (self.clock_threshold_v if self.bit_threshold_v is None else self.bit_threshold_v)
            < self.logic_high_v[0]
            < self.logic_high_v[1]
            or not self.ref_low_v < self.ref_high_v
            or not self.supply_low_v
            < self.low_headroom_v
            < self.high_headroom_v
            < self.supply_high_v
            or not self.plateau_logic_v[0] < self.clock_threshold_v < self.plateau_logic_v[1]
            or max(self.density_skip_edges, self.rail_observation_skip) >= self.edge_count
        ):
            raise ValueError("inconsistent analog acquisition grid or voltage references")
        return self


class CicAnalysis(Recipe):
    variant: Literal["syntax_repaired", "ratio_corrected"]
    width: Annotated[int, Field(ge=2, le=32)]
    interpret: Literal["signed", "unsigned"]
    k: Annotated[int, Field(ge=2, le=124)]
    actual_divider: Annotated[int, Field(ge=2)]
    output_rate_hz: Annotated[float, Field(gt=0)]
    fft_count: Annotated[int, Field(ge=8, le=4096)]
    # An inclusive native edge range anchors the selected output window.
    fft_first_edge: Annotated[int, Field(ge=0)]
    fft_last_edge: Annotated[int, Field(ge=0)]
    minimum_fir_ancestor: Annotated[int, Field(ge=0)]
    bandwidths_hz: tuple[float, ...]
    windows: tuple[Literal["rectangular", "periodic_hann"], ...]
    harmonics: tuple[int, ...]


class CaptureFiles(Recipe):
    deck: str = "support/long-input.scs"
    criteria: str = "support/criteria.json"
    reader: str = "support/export.ocn"
    result: str = "results/result.json"
    custody: str = "results/custody.json"
    waveform: str = "results/wave.tsv"

    @model_validator(mode="after")
    def confined(self) -> Self:
        for p in self.model_dump().values():
            if (
                not p
                or len(p) > 240
                or any(z in ("", ".", "..") for z in p.split("/"))
                or any(not (c.isalnum() or c in "-_./") for c in p)
            ):
                raise ValueError("expected a named relative artifact inside case root")
        if len(set(self.model_dump().values())) != 6:
            raise ValueError("duplicate artifact path")
        return self


class CaptureManifest(Recipe):
    """Physical analog acquisition, independent of a downstream digital filter."""

    schema_version: Literal[1]
    circuit: Annotated[str, Field(min_length=1, max_length=96)]
    operation_id: UUID
    source_operation_id: UUID
    # Revisions are the exact simulator input identities.
    parent_revision_sha256: Sha
    execution_input_sha256: Sha
    plan_sha256: Sha
    criteria_sha256: Sha
    reader_sha256: Sha
    expected_wave_rows: Annotated[int, Field(gt=0, le=3_000_000)]
    maximum_wave_bytes: Annotated[int, Field(gt=0, le=256 * 1024**2)]
    expected_result_sha256: Sha | None = None
    expected_psf_sha256: Sha | None = None
    expected_wave_sha256: Sha | None = None
    files: CaptureFiles = Field(default_factory=CaptureFiles)


class IrregularWaveManifest(CaptureManifest):
    """Predeclared finite transient grid including startup and nonperiodic probes."""

    nodes: tuple[Node, ...] = Field(min_length=1, max_length=64)
    times_fs: tuple[FsTime, ...] = Field(min_length=2, max_length=65536)
    time_tolerance_fs: float = Field(gt=0)

    @model_validator(mode="after")
    def check_grid(self) -> Self:
        if (
            self.operation_id == self.source_operation_id
            or len(set(self.nodes)) != len(self.nodes)
            or any(not x.startswith("/") for x in self.nodes)
            or self.times_fs[0] != 0
            or len(self.times_fs) != self.expected_wave_rows
            or any(b - a <= 2 * self.time_tolerance_fs for a, b in pairwise(self.times_fs))
        ):
            raise ValueError("invalid irregular channels or acquisition times")
        return self


class ClockedWaveManifest(CaptureManifest):
    signals: SignalMap
    acquisition: ClockAperture
    auxiliary_columns: tuple[Node, ...] = Field(default=(), max_length=32)
    qualification_offsets_fs: tuple[int, ...] | None = None

    @model_validator(mode="after")
    def check_grid(self) -> Self:
        a = self.acquisition
        nodes = [*self.signals.model_dump(exclude_none=True).values(), *self.auxiliary_columns]
        if len({v.removeprefix("/").replace(".", "/") for v in nodes}) != len(nodes):
            raise ValueError("overlapping waveform channels")
        q = self.qualification_offsets_fs
        if q is not None and (
            tuple(sorted(set(q))) != q
            or 0 not in q
            or q[0] >= 0
            or q[-1] <= 0
            or not set(q).issubset(a.aperture_fs)
        ):
            raise ValueError("qualification requires ordered observed offsets around zero")
        if self.operation_id == self.source_operation_id or self.expected_wave_rows != (
            2 + a.edge_count * (len(a.aperture_fs) + len(a.plateau_fs))
        ):
            raise ValueError("case identity or waveform shape inconsistent")
        return self


class AdcMeasurementManifest(ClockedWaveManifest):
    compiler_sha256: Sha
    vvp_sha256: Sha
    rtl: tuple[CicAnalysis, ...]

    @model_validator(mode="after")
    def check(self) -> Self:
        a = self.acquisition
        if not self.rtl or len({v.variant for v in self.rtl}) != len(self.rtl):
            raise ValueError("case identity, waveform shape or RTL list inconsistent")
        for v in self.rtl:
            rate = a.fast_hz / v.actual_divider
            tone_bin = v.fft_count * a.tone_hz / rate
            first = v.actual_divider // 2 - 1
            if (
                v.actual_divider != 2 * (v.k // 2 + int(v.variant == "syntax_repaired"))
                or not math.isclose(rate, v.output_rate_hz, rel_tol=1e-12)
                or not 0 < a.tone_hz < rate / 2
                or not math.isclose(tone_bin, round(tone_bin), abs_tol=1e-9)
                or v.fft_count % 2
                or not first <= v.fft_first_edge <= v.fft_last_edge < a.edge_count
                or (v.fft_first_edge - first) % v.actual_divider
                or v.fft_last_edge - v.fft_first_edge != (v.fft_count - 1) * v.actual_divider
                or v.fft_first_edge - 2 - 2 * v.actual_divider - 3 * (v.actual_divider - 1)
                < v.minimum_fir_ancestor
                or not v.bandwidths_hz
                or len(v.bandwidths_hz) > 4
                or not all(a.tone_hz <= z <= rate / 2 for z in v.bandwidths_hz)
                or len(set(v.bandwidths_hz)) != len(v.bandwidths_hz)
                or not v.windows
                or len(set(v.windows)) != len(v.windows)
                or len(set(v.harmonics)) != len(v.harmonics)
                or len(v.harmonics) > 16
                or not all(2 <= h <= 32 for h in v.harmonics)
            ):
                raise ValueError(
                    "inconsistent divider, coherent FFT, FIR support, or spectral band"
                )
        return self


def read_manifest(path: Path) -> AdcMeasurementManifest:
    if path.stat().st_size > 128 * 1024:
        raise ValueError("measurement recipe too large")
    return AdcMeasurementManifest.model_validate_json(path.read_bytes())
