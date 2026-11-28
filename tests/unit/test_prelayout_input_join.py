import hashlib
import json

import pytest

from cadence_mcp_bridge.prelayout_input_join import ExecutedInputJoin
from cadence_mcp_bridge.prelayout_retained import ReportLeaf


def test_model_only_witness_and_actual_solver_bytes_are_separately_required(tmp_path):
    def leaf(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        return ReportLeaf(path=path, sha256=hashlib.sha256(data).hexdigest())

    original, dut = "a" * 64, "d" * 64
    norm = leaf("normalized.scs", b"// Generated on: earlier\nparameters BIAS=0.32\n")
    custody = leaf(
        "custody.json",
        json.dumps(
            {
                "source_views": {"dut": dut},
                "validated_modes": {
                    "ac": {
                        "raw_sha256": original,
                        "normalized_model_only_sha256": norm.sha256,
                    }
                },
            }
        ).encode(),
    )
    path = tmp_path / "used.scs"
    join = ExecutedInputJoin(
        diagnostic_sha256=original, normalized=norm, model_custody=custody, executed_path=path
    )
    with pytest.raises(FileNotFoundError):
        join.verify("ac", "e" * 64, dut)
    used = leaf("used.scs", b"// Generated on: later\nparameters BIAS=0.32\n")
    join.verify("ac", used.sha256, dut)
    with pytest.raises(ValueError, match="saved revision"):
        join.verify("ac", used.sha256, "c" * 64)
    changed = leaf("used.scs", b"// Generated on: later\nparameters BIAS=0.30\n")
    with pytest.raises(ValueError, match="changed a diagnostic statement"):
        join.verify("ac", changed.sha256, dut)
