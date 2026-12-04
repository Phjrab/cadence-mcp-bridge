"""Verify one enrolled irregular transient and reduce every channel in a single pass."""

import csv
import io
import json
import math
from pathlib import Path
from typing import Any

from ._paper_adc_rtl import check, sha
from .paper_adc_case import IrregularWaveManifest
from .paper_adc_measurement import data, verified_capture


def verify_plan(raw: bytes, root: Path) -> IrregularWaveManifest:
    m = IrregularWaveManifest.model_validate_json(raw)
    criteria = data(root, m.files.criteria, 512 * 1024)
    c = json.loads(criteria)
    grid = "".join(f"{t}\n" for t in m.times_fs).encode("ascii")
    check(
        sha(criteria) == m.criteria_sha256
        and c["deck_sha256"]
        == m.execution_input_sha256
        == sha(data(root, m.files.deck, 16 * 1024**2))
        and c["reader_sha256"] == m.reader_sha256 == sha(data(root, m.files.reader, 2 * 1024**2))
        and c["operation_id"] == str(m.operation_id)
        and c["source_input_sha256"] == m.parent_revision_sha256
        and c["source_operation_id"] == str(m.source_operation_id)
        and c["stop_fs"] == m.times_fs[-1]
        and c["strobe_count"] == len(m.times_fs)
        and c["timestamp_table_sha256"] == sha(grid)
        and abs(c["time_tolerance_s"] * 1e15 - m.time_tolerance_fs) < 1e-10
        and tuple("/" + n.removeprefix("/").replace(".", "/") for n in c["signal_order"])
        == m.nodes,
        "irregular input, grid or channel mapping differs from enrolled criteria",
    )
    return m


def measure_irregular(raw: bytes, root: Path) -> dict[str, Any]:
    m = verify_plan(raw, root)
    wave, record, _, custody_sha = verified_capture(m, root, m.times_fs[-1], m.time_tolerance_fs)
    rows = csv.reader(io.TextIOWrapper(io.BytesIO(wave), encoding="ascii"), delimiter="\t")
    columns = ["time_s", *m.nodes]
    check(next(rows, None) == record["columns"] == columns, "irregular waveform header")
    bounds = [[math.inf, -math.inf] for _ in m.nodes]
    previous = -math.inf
    for t, row in zip(m.times_fs, rows, strict=True):
        check(len(row) == len(columns), "irregular vector size")
        observed, *values = map(float, row)
        check(
            previous < observed and abs(observed * 1e15 - t) <= m.time_tolerance_fs,
            "irregular sample time",
        )
        previous = observed
        for z, b in zip(values, bounds, strict=True):
            check(math.isfinite(z), "nonfinite observation")
            b[0] = min(b[0], z)
            b[1] = max(b[1], z)
    return dict(
        operation_id=str(m.operation_id),
        plan_sha256=m.plan_sha256,
        execution_input_sha256=m.execution_input_sha256,
        wave_sha256=record["wave_sha256"],
        psf_sha256=record["psf_tree_sha256"],
        custody_sha256=custody_sha,
        actual_wave_rows=len(m.times_fs),
        ranges=dict(zip(m.nodes, bounds, strict=True)),
        waveform=m.files.waveform,
        scope="CAPTURE_VERIFIED_ONLY",
    )
