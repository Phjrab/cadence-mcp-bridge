"""Join a native model-normalized diagnostic to the solver's authenticated input."""

from __future__ import annotations

import json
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
        if _electrical_lines(expected) != _electrical_lines(actual):
            raise ValueError("executed input changed a diagnostic statement")


def _electrical_lines(raw: bytes) -> list[bytes]:
    # Preserve position, type and number of comments. Stock HNL dates and owned
    # scratch cell names can change between netlisting and a fresh solver job.
    prefixes = (b"// Generated on: ", b"// Design cell name: ", b"// Cell name: ")
    rows = []
    for line in raw.replace(b"\r\n", b"\n").split(b"\n"):
        if line in (
            b"// Design library name: MCP_GREL_WorkDc",
            b"// Library name: MCP_GREL_WorkDc",
        ):
            line = line.removesuffix(b"Dc")
        rows.append(next((prefix for prefix in prefixes if line.startswith(prefix)), line))
    return rows
