"""Render and decode a fixed, read-only OCEAN acquisition for an admitted solve."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import PurePosixPath
from uuid import UUID, uuid5

from cadence_mcp_bridge._native_rendering import path as native_path
from cadence_mcp_bridge.generic_schematic_evidence import (
    AnalysisKind,
    GenericTrace,
    GenericTraceFrame,
)
from cadence_mcp_bridge.generic_schematic_workflow import GenericSchematicCase, digest
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class GenericSolveBinding(VariableModel):
    case_sha256: Digest
    stage_operation_id: str
    native_operation_id: OperationId
    analysis: AnalysisKind
    input_sha256: Digest
    psf_tree_sha256: Digest
    plan_sha256: Digest


def _picks(case: GenericSchematicCase, binding: GenericSolveBinding) -> list[str]:
    if binding.case_sha256 != case.acquisition_sha256 or binding.stage_operation_id != str(
        uuid5(UUID(case.operation_id), "solve_" + binding.analysis)
    ):
        raise ValueError("native capture belongs to a different candidate or stage")
    picks = sorted({s for r in case.rules if r.analysis == binding.analysis for s in r.signals})
    if not picks or len(picks) > 64:
        raise ValueError("unsupported native trace inventory")
    return picks


def _header(binding: GenericSolveBinding, picks: list[str]) -> str:
    return "GS_PSF_V1|" + digest([binding.model_dump(mode="json"), picks])


_PREAMBLE = """procedure(gsData(name alias result)
  let((v)
    v=errset(getData(alias ?result result) nil)
    unless(v && car(v) v=errset(getData(name ?result result) nil))
    if(v then car(v) else nil)))
procedure(gsScalar(w)
  let((vec)
    cond((numberp(w) w)
      ((w && drIsWaveform(w))
        vec=drGetWaveformYVec(w)
        if(drVectorLength(vec)==1 then drGetElem(vec 0) else nil))
      (t nil))))
"""


def build_reader(
    case: GenericSchematicCase, binding: GenericSolveBinding, *, jobs_root: str
) -> bytes:
    """Run in a new reader directory owned by the operator with the original PSF read-only."""
    picks = _picks(case, binding)
    root = native_path(jobs_root)  # type: ignore[no-untyped-call]
    psf = PurePosixPath(root, binding.native_operation_id, "work", "psf")
    lines = [
        _PREAMBLE,
        "let((port result view axes ys w x y n k t0 sample)",
        '  port=outfile("generic-observed-frame.txt")',
        f'  unless(port && openResults("{psf}") exit(1))',
        f'  fprintf(port "{_header(binding, picks)}\\n")',
    ]
    for s in picks:
        lines.append(f'  fprintf(port "S|{s}|{"A" if s.endswith(":id") else "V"}\\n")')
    if binding.analysis == "dc":
        lines.append('  fprintf(port "R|0")')
        for s in picks:
            if s.endswith(":id"):
                lines += [
                    '  result="dcOpInfo-info" view=errset(selectResult(result) nil)',
                    '  unless(view && car(view) result="dcOpInfo"',
                    "    view=errset(selectResult(result) nil))",
                ]
            else:
                lines.append('  result="dcOp" view=errset(selectResult(result) nil)')
            lines += [
                "  unless(view && car(view) close(port) exit(1))",
                f'  sample=gsScalar(gsData("{s}" "{s[1:].replace("/", ".")}" result))',
                "  unless(numberp(sample) && imag(sample)==0 close(port) exit(1))",
                '  fprintf(port "|%.17g" real(sample))',
            ]
        lines.append('  fprintf(port "\\n") n=1')
    else:
        # 32 bytes per binary64 field covers a sign, exponent, separator and 17 digits.
        fields = 1 + len(picks) * (2 if binding.analysis == "ac" else 1)
        maximum = min(65536, 1048576 // len(picks), ((8 << 20) - 32768) // (3 + fields * 32))
        lines += [
            f'  result="{binding.analysis}" view=errset(selectResult(result) nil)',
            "  unless(view && car(view) close(port) exit(1))",
        ]
        for s in picks:
            lines += [
                f'  w=gsData("{s}" "{s[1:].replace("/", ".")}" result)',
                "  unless(w && drIsWaveform(w) close(port) exit(1))",
                "  x=drGetWaveformXVec(w) y=drGetWaveformYVec(w)",
                "  unless(drVectorLength(x)==drVectorLength(y) && (!n || n==drVectorLength(x))",
                "    close(port) exit(1))",
                "  n=drVectorLength(x) axes=cons(x axes) ys=cons(y ys)",
            ]
        lines += [
            f"  unless(n>=2 && n<={maximum} close(port) exit(1))",
            "  ys=reverse(ys)",
            "  for(k 0 sub1(n)",
            "    t0=drGetElem(car(axes) k)",
            "    foreach(x axes unless(drGetElem(x k)==t0 close(port) exit(1)))",
            '    fprintf(port "R|%.17g" t0)',
            "    foreach(y ys sample=drGetElem(y k)",
            "      unless(numberp(sample) close(port) exit(1))",
        ]
        if binding.analysis == "ac":
            lines.append('      fprintf(port "|%.17g|%.17g" real(sample) imag(sample)))')
        else:
            lines += [
                "      unless(imag(sample)==0 close(port) exit(1))",
                '      fprintf(port "|%.17g" real(sample)))',
            ]
        lines.append('    fprintf(port "\\n"))')
    lines += ['  fprintf(port "END|%d\\n" n)', "  close(port))", "exit(0)", ""]
    return "\n".join(lines).encode("ascii")


def export_results(
    case: GenericSchematicCase,
    binding: GenericSolveBinding,
    *,
    jobs_root: str,
    raw_frame: bytes,
    executed_input: bytes,
    reader_sha256: str,
) -> dict[str, bytes]:
    """Decode only a whole frame from the bound reader; physical custody is held by the site."""
    picks = _picks(case, binding)
    if (
        len(raw_frame) > 8 << 20
        or hashlib.sha256(build_reader(case, binding, jobs_root=jobs_root)).hexdigest()
        != reader_sha256
        or hashlib.sha256(executed_input).hexdigest() != binding.input_sha256
    ):
        raise ValueError("incorrect original PSF reader or used-input binding")
    lines = raw_frame.decode("ascii").splitlines()
    units = ["A" if s.endswith(":id") else "V" for s in picks]
    prefix = [_header(binding, picks), *(f"S|{s}|{u}" for s, u in zip(picks, units, strict=True))]
    rows = len(lines) - len(prefix) - 1
    if (
        lines[: len(prefix)] != prefix
        or rows < 1
        or rows > 65536
        or rows * len(picks) > 1048576
        or lines[-1] != f"END|{rows}"
        or not raw_frame.endswith(b"\n")
        or (binding.analysis == "dc") != (rows == 1)
    ):
        raise ValueError("incomplete PSF frame or wrong trace inventory")
    axis = []
    stride = 2 if binding.analysis == "ac" else 1
    real: list[list[float]] = [[] for _ in picks]
    imag: list[list[float]] = [[] for _ in picks]
    for line in lines[len(prefix) : -1]:
        words = line.split("|")
        if words[0] != "R" or len(words) != 2 + len(picks) * stride:
            raise ValueError("bad native PSF row")
        values = [float(s) for s in words[1:]]
        if not all(math.isfinite(v) for v in values):
            raise ValueError("nonfinite native sample")
        axis.append(values[0])
        for i in range(len(picks)):
            real[i].append(values[1 + i * stride])
            if stride == 2:
                imag[i].append(values[2 + i * stride])
    frame = GenericTraceFrame(
        analysis=binding.analysis,
        axis=tuple(axis),
        signals={
            s: GenericTrace(
                unit="A" if u == "A" else "V",
                real=tuple(real[i]),
                imag=tuple(imag[i]) if stride == 2 else None,
            )
            for i, (s, u) in enumerate(zip(picks, units, strict=True))
        },
    )
    trace = frame.model_dump_json().encode("ascii")
    custody = dict(
        operation_id=binding.stage_operation_id,
        native_operation_id=binding.native_operation_id,
        input_sha256=binding.input_sha256,
        plan_sha256=binding.plan_sha256,
        psf_tree_sha256=binding.psf_tree_sha256,
        reader_sha256=reader_sha256,
        frame_sha256=hashlib.sha256(raw_frame).hexdigest(),
        trace_sha256=hashlib.sha256(trace).hexdigest(),
    )
    return {
        "trace": trace,
        "psf": json.dumps(custody, sort_keys=True, separators=(",", ":")).encode("ascii"),
        "input": executed_input,
    }
