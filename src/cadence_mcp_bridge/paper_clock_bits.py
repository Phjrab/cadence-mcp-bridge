"""Read a settled decision after each measured clock crossing on an original shared PSF axis."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable
from typing import Annotated, Any, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.research_tran_vector import _NUMBER, TranVectorPlan
from cadence_mcp_bridge.variable_contracts import canonical_digest

FRAME_BYTES = 262144
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Voltage = Annotated[float, Field(allow_inf_nan=False)]


class ClockBitPlan(TranVectorPlan):
    """Ordered selectors are clock, decision, and actual analog input."""

    expected_edges: int = Field(ge=1, le=512)
    first_edge_s: Positive
    period_s: Positive
    edge_tolerance_s: Positive
    sample_delay_s: Positive
    maximum_bracket_s: Positive
    stop_s: Positive
    clock_threshold_v: Voltage
    bit_low_max_v: Voltage
    bit_high_min_v: Voltage

    @model_validator(mode="after")
    def acquisition(self) -> Self:
        if (
            len(self.signals) != 3
            or self.bit_low_max_v >= self.bit_high_min_v
            or self.edge_tolerance_s * 2 >= self.period_s
            or self.maximum_bracket_s >= self.period_s / 2
            or self.sample_delay_s + self.maximum_bracket_s >= self.period_s
            or self.first_edge_s
            + (self.expected_edges - 1) * self.period_s
            + self.edge_tolerance_s
            + self.sample_delay_s
            > self.stop_s
        ):
            raise ValueError("invalid clocked decision acquisition interval or voltage margins")
        return self


def render_clock_reader(plan: ClockBitPlan) -> str:
    """Read the original analog samples once and retain edge and decision brackets."""
    plan = ClockBitPlan.model_validate_json(plan.model_dump_json())
    names = " ".join(f'"{s.voltage_node}"' for s in plan.signals)
    return f"""procedure(paperReadBits()
 let((axes ys wave x y n port t0 t1 c0 c1 pending edge count x0 x1 cLo cHi crossIdx)
  when(isFile("paper-clock-bits.txt") error("BIT_OUTPUT_EXISTS"))
  unless(openResults("./psf") && selectResult('tran) error("BIT_RESULT"))
  foreach(node list({names})
   wave=getData(node ?result 'tran)
   unless(wave wave=getData(substring(node 2) ?result 'tran))
   unless(wave && drIsWaveform(wave) error("BIT_NODE"))
   x=drGetWaveformXVec(wave) y=drGetWaveformYVec(wave)
   unless(drVectorLength(x)==drVectorLength(y) && (!n || n==drVectorLength(x)) error("BIT_GRID"))
   n=drVectorLength(x) axes=cons(x axes) ys=cons(y ys))
  axes=reverse(axes) ys=reverse(ys)
  unless(n>=2 && n<={plan.maximum_samples} error("BIT_SAMPLE_LIMIT"))
  port=outfile("paper-clock-bits.txt") unless(port error("BIT_OPEN"))
  fprintf(port "PAPER_CLOCK_BITS_V1|{canonical_digest(plan)}|%d|%.17g|%.17g\\n"
   n drGetElem(car(axes) 0) drGetElem(car(axes) sub1(n)))
  count=0
  for(i 0 sub1(n)
   t1=drGetElem(car(axes) i)
   foreach(axis axes unless(t1==drGetElem(axis i) error("BIT_SHARED_AXIS")))
   foreach(vec ys unless(numberp(drGetElem(vec i)) && imag(drGetElem(vec i))==0 error("BIT_REAL")))
   c1=real(drGetElem(car(ys) i))
   when(i>0
    unless(t1>t0 error("BIT_AXIS_ORDER"))
    when(c0<{plan.clock_threshold_v} && c1>={plan.clock_threshold_v}
     when(pending || count>={plan.expected_edges} error("BIT_EXTRA_EDGE"))
     edge=t0+({plan.clock_threshold_v}-c0)*(t1-t0)/(c1-c0)
     pending=edge+{plan.sample_delay_s} x0=t0 x1=t1 cLo=c0 cHi=c1 crossIdx=i)
    when(pending && pending<=t1
     unless(t0<=pending error("BIT_BRACKET"))
     fprintf(port "E|%d|%.17g|%.17g|%.17g|%.17g|%d|%.17g|%.17g|%.17g|%.17g"
      crossIdx x0 x1 cLo cHi i t0 t1 c0 c1)
     foreach(vec cdr(ys) fprintf(port "|%.17g|%.17g"
      real(drGetElem(vec sub1(i))) real(drGetElem(vec i))))
     fprintf(port "\\n") count=count+1 pending=nil))
   t0=t1 c0=c1)
  unless(count=={plan.expected_edges} && !pending error("BIT_MISSING_EDGE"))
  fprintf(port "END|%d\\n" count) close(port)
  printf("PAPER_CLOCK_BITS_CLOSED|{canonical_digest(plan)}|%d\\n" count) t))
let((done) done=errset(paperReadBits() t) if(done then exit(0) else exit(1)))
"""


def read_clock_bits(plan: ClockBitPlan, raw: bytes, expected_sha256: str) -> dict[str, Any]:
    if len(raw) > FRAME_BYTES or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("invalid clock capture size or digest")
    rows = raw.splitlines()
    if (
        not raw.endswith(b"\n")
        or len(rows) != plan.expected_edges + 2
        or rows[-1] != f"END|{plan.expected_edges}".encode()
    ):
        raise ValueError("incomplete clock capture")
    header = rows[0].split(b"|")
    if len(header) != 5 or header[:2] != [b"PAPER_CLOCK_BITS_V1", canonical_digest(plan).encode()]:
        raise ValueError("clock capture belongs to another plan")

    def number(token: bytes) -> float:
        if len(token) > 48 or not _NUMBER.fullmatch(token) or not math.isfinite(float(token)):
            raise ValueError("invalid original PSF sample")
        return float(token)

    def index(token: bytes) -> int:
        if len(token) > 8 or not token.isdigit() or str(int(token)).encode() != token:
            raise ValueError("invalid PSF index")
        return int(token)

    n = index(header[2])
    start, end = map(number, header[3:])
    if (
        not 2 <= n <= plan.maximum_samples
        or start != 0
        or not math.isclose(end, plan.stop_s, rel_tol=1e-10, abs_tol=0)
    ):
        raise ValueError("incomplete original PSF axis")
    samples = []
    prior_i = 0
    prior_t = -1.0
    for ordinal, line in enumerate(rows[1:-1]):
        fields = line.split(b"|")
        if len(fields) != 15 or fields[0] != b"E":
            raise ValueError("invalid edge bracket inventory")
        ei, si = index(fields[1]), index(fields[6])
        e0, e1, clock_left, clock_right = map(number, fields[2:6])
        t0, t1, s_clock_left, s_clock_right, b0, b1, a0, a1 = map(number, fields[7:])
        if not (
            prior_i < ei <= si < n
            and prior_t <= e0 < e1 <= t1 <= end
            and start <= t0 < t1
            and e1 - e0 <= plan.maximum_bracket_s
            and t1 - t0 <= plan.maximum_bracket_s
            and clock_left < plan.clock_threshold_v <= clock_right
        ):
            raise ValueError("source index, edge polarity or bracket width mismatch")
        edge = e0 + (plan.clock_threshold_v - clock_left) * (e1 - e0) / (clock_right - clock_left)
        target = edge + plan.sample_delay_s
        if (
            abs(edge - (plan.first_edge_s + ordinal * plan.period_s)) > plan.edge_tolerance_s
            or not t0 <= target <= t1
            or min(s_clock_left, s_clock_right) < plan.clock_threshold_v
        ):
            raise ValueError("clock cadence or settled decision phase differs")
        if max(b0, b1) <= plan.bit_low_max_v:
            bit = 0
        elif min(b0, b1) >= plan.bit_high_min_v:
            bit = 1
        else:
            raise ValueError("decision bracket is indeterminate or changes logic state")
        samples.append(
            {
                "cycle": ordinal,
                "edge_s": edge,
                "sample_s": target,
                "bit": bit,
                "input_v": a0 + (a1 - a0) * (target - t0) / (t1 - t0),
                "edge_index": ei,
                "sample_index": si,
            }
        )
        prior_i, prior_t = si, t1
    return {
        "operation_id": plan.operation_id,
        "psf_tree_sha256": plan.psf_tree_sha256,
        "plan_sha256": canonical_digest(plan),
        "frame_sha256": expected_sha256,
        "original_samples": n,
        "samples": samples,
        "simulation_calls": 0,
    }


def project_clock_brackets(
    plan: ClockBitPlan, waveform: Iterable[tuple[float, float, float, float]]
) -> bytes:
    """Independent offline projection of an already authenticated, common-axis analog record."""
    rows: list[str] = []
    previous = None
    pending = None
    count = 0
    start = 0.0
    for position, current in enumerate(waveform):
        if position >= plan.maximum_samples or not all(map(math.isfinite, current)):
            raise ValueError("invalid original PSF sample")
        t1, c1, b1, a1 = current
        count = position + 1
        if previous is None:
            start = t1
        else:
            t0, c0, b0, a0 = previous
            if t0 >= t1:
                raise ValueError("unordered original PSF")
            if c0 < plan.clock_threshold_v <= c1:
                if pending is not None or len(rows) >= plan.expected_edges:
                    raise ValueError("extra clock edge")
                edge = t0 + (plan.clock_threshold_v - c0) * (t1 - t0) / (c1 - c0)
                pending = (edge + plan.sample_delay_s, (position, t0, t1, c0, c1))
            if pending is not None and pending[0] <= t1:
                values = (*pending[1], position, t0, t1, c0, c1, b0, b1, a0, a1)
                rows.append("E|" + "|".join(format(v, ".17g") for v in values))
                pending = None
        previous = current
    if previous is None or pending is not None or len(rows) != plan.expected_edges:
        raise ValueError("missing original clock edge or settled decision")
    header = f"PAPER_CLOCK_BITS_V1|{canonical_digest(plan)}|{count}|{start:.17g}|{previous[0]:.17g}"
    frame = ("\n".join([header, *rows, f"END|{len(rows)}"]) + "\n").encode("ascii")
    read_clock_bits(plan, frame, hashlib.sha256(frame).hexdigest())
    return frame
