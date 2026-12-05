"""Bounded native waveform measurements for declarative schematic cases."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from typing import Annotated, Literal, Self

from pydantic import Field, FiniteFloat, model_validator

from cadence_mcp_bridge.generic_schematic_netlist import (
    verify_generic_netlist as verify_generic_netlist,
)
from cadence_mcp_bridge.research_circuit import Child, Mos, ResearchCircuit
from cadence_mcp_bridge.variable_contracts import VariableModel

AnalysisKind = Literal["dc", "ac", "tran"]
Selector = Annotated[
    str,
    Field(pattern=r"^(/[A-Za-z_][A-Za-z_0-9!#-]*)+(:[A-Za-z][A-Za-z0-9_]*)?$", max_length=256),
]
Unit = Literal["V", "A", "V/V", "A/A"]


class GenericMeasurementRule(VariableModel):
    name: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
    analysis: AnalysisKind
    metric: Literal["value", "real_ratio", "magnitude_ratio", "max_abs_difference", "span", "delta"]
    signals: Annotated[tuple[Selector, ...], Field(min_length=1, max_length=2)]
    unit: Unit
    minimum: FiniteFloat
    maximum: FiniteFloat
    start: FiniteFloat | None = None
    stop: FiniteFloat | None = None
    max_gap: Annotated[FiniteFloat, Field(gt=0)] | None = None

    @model_validator(mode="after")
    def bounds(self) -> Self:
        pair = self.metric in {"real_ratio", "magnitude_ratio", "max_abs_difference"}
        if len(self.signals) != 1 + pair or len(set(self.signals)) != len(self.signals):
            raise ValueError("measurement requires the declared number of distinct traces")
        ratio = self.metric in {"real_ratio", "magnitude_ratio"}
        if ratio != (self.unit in {"V/V", "A/A"}) or self.minimum > self.maximum:
            raise ValueError("invalid measurement unit or acceptance bounds")
        if self.analysis == "dc":
            if self.start is not None or self.stop is not None or self.max_gap is not None:
                raise ValueError("DC operating-point measurements have no window")
            if self.metric in {"span", "delta"}:
                raise ValueError("window measurement requires a varying axis")
        else:
            if self.start is None or self.stop is None or not 0 <= self.start <= self.stop:
                raise ValueError("a bounded sample coordinate or window is required")
            if (self.start == self.stop) != (
                self.metric in {"value", "real_ratio", "magnitude_ratio"}
            ):
                raise ValueError("point and window measurements require different extents")
            if self.start < self.stop and self.max_gap is None:
                raise ValueError("window measurement requires a maximum observed sampling gap")
            if self.analysis == "ac" and (self.start <= 0 or not ratio):
                raise ValueError("AC transfer requires a ratio at a positive observed frequency")
        return self


class GenericTrace(VariableModel):
    unit: Literal["V", "A"]
    real: Annotated[tuple[FiniteFloat, ...], Field(min_length=1, max_length=65536)]
    imag: Annotated[tuple[FiniteFloat, ...], Field(min_length=1, max_length=65536)] | None = None


class GenericTraceFrame(VariableModel):
    analysis: AnalysisKind
    axis: Annotated[tuple[FiniteFloat, ...], Field(min_length=1, max_length=65536)]
    signals: Annotated[dict[Selector, GenericTrace], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def common_axis(self) -> Self:
        if len(self.axis) * len(self.signals) > 1_048_576:
            raise ValueError("native waveform size limit")
        if self.analysis == "dc" and self.axis != (0.0,):
            raise ValueError("one DC operating point required")
        if self.axis[0] < 0 or (self.analysis == "ac" and self.axis[0] <= 0):
            raise ValueError("invalid native coordinate")
        if any(x >= y for x, y in zip(self.axis, self.axis[1:], strict=False)):
            raise ValueError("native coordinates must be strictly increasing")
        for trace in self.signals.values():
            if len(trace.real) != len(self.axis) or (trace.imag is not None) != (
                self.analysis == "ac"
            ):
                raise ValueError("trace axes or complex components differ")
            if trace.imag is not None and len(trace.imag) != len(self.axis):
                raise ValueError("incomplete AC imaginary components")
        return self


class GenericMetric(VariableModel):
    name: str
    unit: Unit
    value: FiniteFloat
    passed: bool
    points: int


def validate_rule_selectors(
    definition: ResearchCircuit, rules: tuple[GenericMeasurementRule, ...]
) -> None:
    """Resolve each voltage or MOS DC operating-point selector against the named hierarchy."""
    cells = {c.name: c for c in definition.circuits}
    for rule in rules:
        for selector in rule.signals:
            path, _, quantity = selector[1:].partition(":")
            parts = path.split("/")
            cell = cells[definition.bench]
            for instance in parts[:-1]:
                child = next((i for i in cell.instances if i.name == instance), None)
                if not isinstance(child, Child):
                    raise ValueError(f"unknown hierarchical instance in {selector}")
                cell = cells[child.circuit]
            if quantity:
                device = next((i for i in cell.instances if i.name == parts[-1]), None)
                if rule.analysis != "dc" or not isinstance(device, Mos) or quantity != "id":
                    raise ValueError(f"unsupported DC device operating-point selector {selector}")
                unit = "A"
            else:
                if parts[-1] not in cell.nets:
                    raise ValueError(f"unknown voltage net in {selector}")
                unit = "V"
            if rule.unit.split("/")[0] != unit:
                raise ValueError("metric selector quantity differs from its declared unit")


def _window(axis: tuple[float, ...], rule: GenericMeasurementRule) -> list[tuple[int, float]]:
    """Return a left index and interpolation weight for each requested coordinate."""
    if rule.analysis == "dc":
        return [(0, 0.0)]
    assert rule.start is not None and rule.stop is not None
    if rule.start < axis[0] or rule.stop > axis[-1]:
        raise ValueError("requested measurement interval is outside the native waveform")
    i = bisect_right(axis, rule.start) - 1
    j = bisect_left(axis, rule.stop)
    if rule.max_gap is not None and any(axis[k + 1] - axis[k] > rule.max_gap for k in range(i, j)):
        raise ValueError("native sample gap exceeds measurement resolution")

    def bracket(t: float) -> tuple[int, float]:
        pos = bisect_right(axis, t) - 1
        if axis[pos] == t:
            return pos, 0.0
        if rule.analysis == "ac" or rule.max_gap is None:
            raise ValueError(
                "measurement requires a measured coordinate or bounded time interpolation"
            )
        return pos, (t - axis[pos]) / (axis[pos + 1] - axis[pos])

    result = [bracket(rule.start)]
    if rule.start < rule.stop:
        result.extend((k, 0.0) for k in range(i + 1, j))
        result.append(bracket(rule.stop))
    return result


def _samples(trace: GenericTrace, points: list[tuple[int, float]]) -> list[complex]:
    def at(i: int) -> complex:
        return complex(trace.real[i], trace.imag[i] if trace.imag is not None else 0.0)

    return [at(i) if w == 0 else at(i) + w * (at(i + 1) - at(i)) for i, w in points]


def measure_frame(
    frame: GenericTraceFrame, rules: tuple[GenericMeasurementRule, ...]
) -> tuple[GenericMetric, ...]:
    """Evaluate the rules for this analysis on its shared native axis; limits are inclusive."""
    selected = [r for r in rules if r.analysis == frame.analysis]
    if not selected or len({r.name for r in selected}) != len(selected):
        raise ValueError("empty analysis rule set or duplicate metric")
    if set(frame.signals) != {s for r in selected for s in r.signals}:
        raise ValueError("captured native signal inventory differs from the registered rules")
    result = []
    for rule in selected:
        if any(s not in frame.signals for s in rule.signals):
            raise ValueError("missing registered native signal")
        traces = [frame.signals[s] for s in rule.signals]
        if any(t.unit != rule.unit.split("/")[0] for t in traces):
            raise ValueError("native measurement unit mismatch")
        pts = _window(frame.axis, rule)
        a = _samples(traces[0], pts)
        if rule.metric in {"real_ratio", "magnitude_ratio", "max_abs_difference"}:
            b = _samples(traces[1], pts)
            if rule.metric == "max_abs_difference":
                value = max(abs(x - y) for x, y in zip(a, b, strict=True))
            else:
                if b[0] == 0:
                    raise ValueError("zero measured denominator")
                ratio = a[0] / b[0]
                value = ratio.real if rule.metric == "real_ratio" else abs(ratio)
        elif rule.metric == "value":
            value = a[0].real
        elif rule.metric == "span":
            value = max(x.real for x in a) - min(x.real for x in a)
        else:
            value = (a[-1] - a[0]).real
        if not math.isfinite(value):
            raise ValueError("nonfinite native metric")
        result.append(
            GenericMetric(
                name=rule.name,
                unit=rule.unit,
                value=value,
                passed=rule.minimum <= value <= rule.maximum,
                points=len(pts),
            )
        )
    return tuple(result)
