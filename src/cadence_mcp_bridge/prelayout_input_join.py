"""Join a native model-normalized diagnostic to the solver's authenticated input."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from cadence_mcp_bridge.prelayout_retained import ReportLeaf
from cadence_mcp_bridge.research_measurements import _read_op_artifact
from cadence_mcp_bridge.variable_contracts import Digest, VariableModel


class ExecutedInputJoin(VariableModel):
    diagnostic_sha256: Digest
    normalized: ReportLeaf
    model_custody: ReportLeaf
    executed_path: Path
    executed_sha256: Digest | None = None

    def verified_diagnostic(self, mode: Literal["ac", "dc"], dut_sha256: str) -> bytes:
        witness = json.loads(
            _read_op_artifact(self.model_custody.path, self.model_custody.sha256, limit=1 << 20)
        )
        item = witness["validated_modes"][mode]
        if (
            witness["source_views"]["dut"],
            item["raw_sha256"],
            item["normalized_model_only_sha256"],
        ) != (dut_sha256, self.diagnostic_sha256, self.normalized.sha256):
            raise ValueError("model normalization witness differs from the saved revision")
        return _read_op_artifact(self.normalized.path, self.normalized.sha256, limit=1 << 18)

    def verify(self, mode: Literal["ac", "dc"], actual_sha256: str, dut_sha256: str) -> None:
        expected = self.verified_diagnostic(mode, dut_sha256)
        if self.executed_sha256 is not None and self.executed_sha256 != actual_sha256:
            raise ValueError("executed input differs from the enrolled original")
        if not self.executed_path.exists():
            raise FileNotFoundError("awaiting retained native input")
        actual = _read_op_artifact(self.executed_path, actual_sha256, limit=1 << 18)
        if _electrical_lines(expected, mode, diagnostic=True) != _electrical_lines(actual, mode):
            raise ValueError("executed input changed a diagnostic statement")


def _electrical_lines(
    raw: bytes, mode: Literal["dc", "ac"], *, diagnostic: bool = False
) -> list[bytes]:
    rows = raw.replace(b"\r\n", b"\n").split(b"\n")
    for idx, line in enumerate(rows):
        if line.startswith(b"// Generated on: "):
            rows[idx] = b"// Generated on: "
    # HNL emits these two complete headers for the same scratch cell. A DUT
    # library or cell inside a subcircuit is part of the comparison.
    names = {b"MCP_GREL_Work"}
    if diagnostic:
        names.add(b"MCP_Prelayout_" + mode.upper().encode("ascii"))
        if mode == "dc":
            names.add(b"MCP_GREL_WorkDc")
    header = b"// Design library name: "
    positions = [i for i, row in enumerate(rows) if row.startswith(header)]
    if len(positions) != 1:
        return rows
    pos = positions[0]
    library = rows[pos][len(header) :]
    cell = b"// Design cell name: "
    if (
        library not in names
        or pos + 2 >= len(rows)
        or rows[pos + 2] != b"// Design view name: schematic"
    ):
        return rows
    field = rows[pos + 1]
    if not field.startswith(cell):
        return rows
    value = field[len(cell) :]
    if not re.fullmatch(rb"Grel_[0-9a-f]{8}(?:_[0-9a-f]{4}){3}_[0-9a-f]{12}", value):
        return rows
    block = [b"// Library name: " + library, b"// Cell name: " + value, b"// View name: schematic"]
    matches = [i for i in range(pos + 3, len(rows) - 2) if rows[i : i + 3] == block]
    if len(matches) == 1:
        other = matches[0]
        rows[pos : pos + 2] = [header, cell]
        rows[other : other + 2] = [b"// Library name: ", b"// Cell name: "]
    return rows
