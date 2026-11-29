import hashlib
import json

import pytest

from cadence_mcp_bridge.prelayout_input_join import ExecutedInputJoin, _electrical_lines
from cadence_mcp_bridge.prelayout_retained import ReportLeaf


@pytest.mark.parametrize("mode", ["dc", "ac"])
def test_scope_scratch_alias_to_generated_top_cell(mode):
    def deck(library, cell):
        return (
            f"// Design library name: {library}\n// Design cell name: Grel_{cell}\n"
            "// Design view name: schematic\n// Library name: OwnedOta\n"
            "// Cell name: OTA\n// View name: schematic\nsubckt OTA p n\nends OTA\n"
            f"// Library name: {library}\n// Cell name: Grel_{cell}\n// View name: schematic\n"
            "DUT (p n) OTA\n"
        ).encode()

    native = deck("MCP_GREL_Work", "9a419e2f_04fa_4572_b51e_92d96e553614")
    diag = deck(f"MCP_Prelayout_{mode.upper()}", "38568a72_a4c6_48d5_a72a_1c009ccb6b00")
    expected = _electrical_lines(diag, mode, diagnostic=True)
    assert expected == _electrical_lines(native, mode)
    assert expected != _electrical_lines(native.replace(b"OwnedOta", b"OtherOta"), mode)
    assert expected != _electrical_lines(
        native.replace(b"Cell name: OTA", b"Cell name: FAKE"), mode
    )
    assert expected != _electrical_lines(native.replace(b"(p n)", b"(n p)"), mode)
    assert expected != _electrical_lines(diag, "ac" if mode == "dc" else "dc", diagnostic=True)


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
