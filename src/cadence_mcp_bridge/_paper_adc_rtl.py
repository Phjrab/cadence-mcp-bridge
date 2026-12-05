"""Replay only the two reviewed Appendix programs, or verify their original retained output."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from collections import deque
from pathlib import Path
from typing import Any

from .paper_adc_case import AdcMeasurementManifest, CicAnalysis

PROGRAMS = {
    "syntax_repaired": "45ccd830b20c4f3b59e080d12458283f5a8a40056a47f416d48105b556b22faa",
    "ratio_corrected": "e1a956f232a49269da318b1df8312c81e717158c5adf70b14bdcfb311848587f",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check(ok: bool, msg: str) -> None:
    if not ok:
        raise ValueError(msg)


def put(path: Path, data: bytes) -> None:
    try:
        with path.open("xb") as f:
            f.write(data)
    except FileExistsError:
        check(path.read_bytes() == data, "different prior local result at " + path.name)


def wrap(x: int, width: int) -> int:
    p = 1 << (width - 1)
    return (x + p) % (2 * p) - p


def fir_stream(bits: list[int], v: CicAnalysis) -> list[tuple[int, int]]:
    r = v.actual_divider
    windows = [deque([0] * r) for _ in range(3)]
    totals = [0] * 3
    pipe = deque([0] * (2 + 2 * r))
    accumulated = []
    for i, b in enumerate(bits):
        x = 0 if b else wrap(16383, v.width)
        for j, w in enumerate(windows):
            totals[j] += x - w.popleft()
            w.append(x)
            x = totals[j]
        pipe.append(x)
        expected = pipe.popleft()
        if i % r == r // 2 - 1:
            accumulated.append((i, wrap(expected - 10500, v.width)))
    return accumulated


def actual_outputs(stdout: bytes, v: CicAnalysis, bits: list[int]) -> list[tuple[int, int]]:
    rows = [
        list(map(int, s.split()[1:]))
        for s in stdout.decode("ascii").splitlines()
        if s.startswith("T ")
    ]
    check(len(rows) == len(bits), "Icarus trace does not cover the entire source")
    out = []
    previous = 0
    for i, row in enumerate(rows):
        check(
            len(row) == 12
            and row[0] == i
            and row[1] in (0, 1)
            and row[2] == wrap(0 if bits[i] else 16383, v.width),
            "RTL edge order or sampled coder value differs",
        )
        if row[1] > previous:
            out.append((i, row[-1]))
        previous = row[1]
    check(
        out == fir_stream(bits, v),
        "independent FIR, original signed output, or divided strobe differs",
    )
    return out


def safe_image(name: str, pin: str) -> Path:
    p = shutil.which(name)
    if not p or sha(Path(p).read_bytes()) != pin:
        raise ValueError("missing or unpinned " + name)
    return Path(p).resolve()


def run_fresh(
    m: AdcMeasurementManifest, v: CicAnalysis, artifacts: Path, edges: list[float], bits: list[int]
) -> bytes:
    source_dir = Path(os.environ.get("CADENCE_MCP_CIC_RTL_DIR", str(artifacts / "rtl-sources")))
    source = (source_dir / (v.variant + ".v")).read_bytes()
    check(sha(source) == PROGRAMS[v.variant], "unreviewed Appendix RTL")
    compiler = safe_image("iverilog", m.compiler_sha256)
    runtime = safe_image("vvp", m.vvp_sha256)
    # This trusted bundled testbench is self-contained and accepts integer parameter overrides.
    tb = Path(__file__).with_name("_paper_adc_capture.sv")
    with tempfile.TemporaryDirectory() as tmp:
        wd = Path(tmp)
        (wd / "source.v").write_bytes(source)
        (wd / "native.stim").write_text("".join(f"{b} {b} 0\n" for b in bits), encoding="ascii")
        (wd / "measured-edge-fs.txt").write_text(
            "".join(f"{round(t * 1e15)}\n" for t in edges), encoding="ascii"
        )
        subprocess.run(
            [
                str(compiler),
                "-g2012",
                "-s",
                "capture_tb",
                "-DMEASURED_CLOCK",
                f"-Pcapture_tb.K={v.k}",
                f"-Pcapture_tb.W={v.width}",
                f"-Pcapture_tb.HIGH_FS={m.acquisition.period_fs // 2}",
                f"-Pcapture_tb.SETUP_FS={abs(m.acquisition.aperture_fs[0])}",
                "-o",
                "case.vvp",
                "source.v",
                str(tb),
            ],
            cwd=wd,
            capture_output=True,
            check=True,
            timeout=120,
        )
        proc = subprocess.run(
            [str(runtime), "case.vvp", "+stim=native.stim"],
            cwd=wd,
            capture_output=True,
            check=True,
            timeout=120,
        )
    return proc.stdout


def read_or_replay(
    m: AdcMeasurementManifest,
    v: CicAnalysis,
    root: Path,
    out: Path,
    edges: list[float],
    bits: list[int],
    frame_sha: str,
    vector_sha: str,
) -> tuple[list[tuple[int, int]], dict[str, Any]]:
    legacy = root / "analysis/rtl/native-replay.json"
    dest = out / (v.variant + "-stdout.txt")
    if legacy.is_file():
        record = json.loads(legacy.read_bytes())
        branch = record["variants"][v.variant]
        raw = (legacy.parent / (v.variant + "-actual-stdout.txt")).read_bytes()
        check(
            record["operation_id"] == str(m.operation_id)
            and record["native_frame_sha256"] == frame_sha
            and record["bits_sha256"] == vector_sha
            and branch["source_sha256"] == PROGRAMS[v.variant]
            and record["compiler_sha256"] == m.compiler_sha256
            and record["runtime_sha256"] == m.vvp_sha256
            and branch["edge_field_mismatches"] == 0
            and branch["fast_edges"] == len(bits)
            and sha(raw) == branch["stdout_sha256"]
            and sha((legacy.parent / (v.variant + ".vcd")).read_bytes()) == branch["vcd_sha256"],
            "retained RTL original hash or operation binding differs",
        )
        mode = "verified retained Icarus"
    else:
        cached = out / (v.variant + "-binding.json")
        bindings = dict(
            operation_id=str(m.operation_id),
            source_sha256=PROGRAMS[v.variant],
            native_frame_sha256=frame_sha,
            bits_sha256=vector_sha,
            compiler=m.compiler_sha256,
            vvp=m.vvp_sha256,
            k=v.k,
            width=v.width,
        )
        if cached.is_file():
            raw = dest.read_bytes()
            check(
                json.loads(cached.read_bytes()) == dict(bindings, stdout_sha256=sha(raw)),
                "different local RTL evidence",
            )
        else:
            raw = run_fresh(m, v, root, edges, bits)
            actual_outputs(raw, v, bits)
            put(dest, raw)
            put(
                cached,
                json.dumps(dict(bindings, stdout_sha256=sha(raw)), sort_keys=True).encode("ascii"),
            )
        mode = "local Icarus"
    outputs = actual_outputs(raw, v, bits)
    return outputs, dict(
        mode=mode,
        source_sha256=PROGRAMS[v.variant],
        stdout_sha256=sha(raw),
        compiler_sha256=m.compiler_sha256,
        runtime_sha256=m.vvp_sha256,
        actual_strobes=len(outputs),
        independent_fir_matches=len(outputs),
    )
