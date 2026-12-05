"""Full saved TRAN vectors in one bounded, reusable artifact with an independent display budget."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Annotated, Any, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge.native_service import NativeOperationQuery
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.research_transient import ResearchTransientQuery, _evaluate_samples, _Point
from cadence_mcp_bridge.variable_contracts import Digest, LogicalId, VariableModel, canonical_digest

MAX_VECTOR_BYTES = 16 << 20
MAX_VECTOR_SAMPLES = 65_536
Node = Annotated[
    str, Field(pattern=r"^/[A-Za-z][A-Za-z0-9_]{0,62}(?:/[A-Za-z][A-Za-z0-9_]{0,62}){0,7}$")
]
_NUMBER = re.compile(rb"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


class VectorSignal(VariableModel):
    signal_id: LogicalId
    voltage_node: Node


class TranVectorPlan(NativeOperationQuery):
    """Operator identity for an original, immutable PSF. Run from an owned capture directory."""

    executed_input_sha256: Digest
    psf_tree_sha256: Digest
    terminal_receipt_sha256: Digest
    signals: tuple[VectorSignal, ...] = Field(min_length=1, max_length=6)
    maximum_samples: int = Field(ge=2, le=MAX_VECTOR_SAMPLES, default=MAX_VECTOR_SAMPLES)

    @model_validator(mode="after")
    def unique_vectors(self) -> Self:
        if min(
            len({s.signal_id for s in self.signals}), len({s.voltage_node for s in self.signals})
        ) != len(self.signals):
            raise ValueError("duplicate signal ID or source node")
        return self


def render_reader(plan: TranVectorPlan) -> str:
    """The native owner binds ./psf, rejects an occupied output, and seals the closed file."""
    plan = TranVectorPlan.model_validate_json(plan.model_dump_json())
    names = " ".join(f'"{s.voltage_node}"' for s in plan.signals)
    header = (
        "PAPER_TRAN_V1|"
        + canonical_digest(plan)
        + "|"
        + "|".join(s.signal_id for s in plan.signals)
    )
    return f'''procedure(paperReadTran()
 let((axes values lengthNow count port time value)
  when(isFile("paper-tran.tsv") error("TRAN_OUTPUT_EXISTS"))
  openResults("./psf")
  selectResult('tran)
  axes=nil values=nil
  foreach(node list({names})
   let((wave axis points)
    wave=getData(node ?result 'tran)
    unless(wave error("TRAN_SIGNAL"))
    axis=drGetWaveformXVec(wave) points=drGetWaveformYVec(wave)
    lengthNow=drVectorLength(axis)
    unless(lengthNow>=2 && lengthNow<={plan.maximum_samples} && lengthNow==drVectorLength(points)
     error("TRAN_LENGTH"))
    when(count && count!=lengthNow error("TRAN_AXIS_LENGTH"))
    count=lengthNow axes=cons(axis axes) values=cons(points values)))
  axes=reverse(axes) values=reverse(values)
  port=outfile("paper-tran.tsv")
  unless(port error("TRAN_OPEN"))
  fprintf(port "{header}\\n")
  for(i 0 count-1
   time=drGetElem(car(axes) i)
   fprintf(port "%d\\t%.17g" i time)
   foreach(axis axes unless(drGetElem(axis i)==time error("TRAN_DISTINCT_AXES")))
   foreach(points values value=drGetElem(points i) fprintf(port "\\t%.17g" value))
   fprintf(port "\\n"))
  fprintf(port "END|%d\\n" count)
  close(port)
  printf("PAPER_TRAN_CLOSED|{canonical_digest(plan)}|%d\\n" count)
  t))
let((done) done=errset(paperReadTran() t) if(done then exit(0) else exit(1)))
'''


def read_vector(plan: TranVectorPlan, data: bytes, expected_sha256: str) -> dict[str, list[_Point]]:
    if (
        len(data) > MAX_VECTOR_BYTES
        or hashlib.sha256(data).hexdigest() != expected_sha256
        or not data.endswith(b"\n")
    ):
        raise ValueError("truncated, oversized or changed saved vector")
    lines = data.splitlines()
    count = len(lines) - 2
    ids = [signal.signal_id for signal in plan.signals]
    header = "PAPER_TRAN_V1|" + canonical_digest(plan) + "|" + "|".join(ids)
    if (
        not 2 <= count <= plan.maximum_samples
        or lines[0] != header.encode()
        or lines[-1] != f"END|{count}".encode()
    ):
        raise ValueError("wrong vector source, inventory, or count")
    waves: dict[str, list[_Point]] = {name: [] for name in ids}
    previous = -1.0
    for index, line in enumerate(lines[1:-1]):
        cells = line.split(b"\t")
        if (
            len(line) > 1024
            or len(cells) != len(ids) + 2
            or cells[0] != str(index).encode()
            or any(not _NUMBER.fullmatch(c) for c in cells[1:])
        ):
            raise ValueError("invalid saved vector row")
        time, *values = map(float, cells[1:])
        if (
            not math.isfinite(time)
            or time < 0
            or time <= previous
            or not all(map(math.isfinite, values))
        ):
            raise ValueError("nonfinite sample or unordered saved axis")
        previous = time
        for name, value in zip(ids, values, strict=True):
            waves[name].append(_Point(time_s=time, value_v=value))
    return waves


def measure_vector(
    plan: TranVectorPlan, query: ResearchTransientQuery, path: Path, raw_sha256: Digest
) -> dict[str, Any]:
    if (query.operation_id, query.expected_plan_sha256) != (
        plan.operation_id,
        plan.expected_plan_sha256,
    ) or not set(query.signals) <= {s.signal_id for s in plan.signals}:
        raise ValueError("transient query and original capture identities differ")
    data = _read_op_artifact(path, raw_sha256, limit=MAX_VECTOR_BYTES)
    waves = read_vector(plan, data, raw_sha256)
    output = _evaluate_samples(query, waves, "NATIVE_SAVED_VECTOR", None)
    output.update(
        raw_sha256=raw_sha256,
        plan_sha256=canonical_digest(plan),
        source=plan.model_dump(mode="json"),
        original_samples=len(next(iter(waves.values()))),
    )
    return output
