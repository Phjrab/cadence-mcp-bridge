import json
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from test_cmos_delay_service import connected

from cadence_mcp_bridge import paper_tran
from cadence_mcp_bridge.__main__ import main
from cadence_mcp_bridge.analysis_store import AnalysisStore
from cadence_mcp_bridge.prelayout_operator import ContextPin

__all__ = ["connected"]


@pytest.mark.parametrize("response", ["succeeded", "transport_lost"])
def test_tran_only_cli_claim_restarts_without_second_submission(
    connected, response, tmp_path, monkeypatch, capsys
):
    _, native, _, record, _, _ = connected
    base = tmp_path / "paper"
    base.mkdir()

    def leaf(name, data):
        p = base / name
        raw = json.dumps(data).encode()
        p.write_bytes(raw)
        return {"path": str(p), "sha256": sha256(raw).hexdigest()}

    ade = {"source_tree_sha256": "5" * 64, "static_statements_sha256": "7" * 64}
    reg = leaf(
        "registry.json",
        {
            "routes": [
                {
                    "analysis": "tran",
                    "source_cell": "/fixture/cmos",
                    "design_id": "cmos",
                    "analysis_id": "tran",
                    "ade": ade,
                }
            ]
        },
    )
    manifest = leaf("manifest.json", {"registration_sha256": reg["sha256"]})
    native.context.binding.runner_sha256 = manifest["sha256"]
    native.context.binding.analysis_journal = tmp_path / "fixture-native.sqlite"
    native.plan = AsyncMock(
        return_value=SimpleNamespace(
            plan_sha256=record.plan.plan_sha256,
            plan=record.plan,
        )
    )
    native.observe = AsyncMock(
        side_effect=(
            [OSError("lost after claim"), SimpleNamespace(progress=record.progress)]
            if response == "transport_lost"
            else [SimpleNamespace(progress=record.progress)]
        )
    )
    monkeypatch.setattr(ContextPin, "resolve", lambda _: native.context)
    monkeypatch.setattr(AnalysisStore, "operation", lambda _, op: record)
    monkeypatch.setattr(paper_tran, "NativeOperationService", lambda _: native)
    recipe = leaf(
        "case.json",
        {
            "context": {
                "context_id": "local",
                "context_sha256": "a" * 64,
                "settings": str(base / "settings"),
            },
            "runtime_manifest": manifest,
            "compiled_registration": reg,
            "source_tree_sha256": ade["source_tree_sha256"],
            "static_statements_sha256": ade["static_statements_sha256"],
            "submission": {
                "operation_id": record.operation_id,
                "expected_plan_sha256": record.plan.plan_sha256,
                "request": record.plan.request.model_dump(mode="json"),
            },
            "measurements": [
                {
                    "operation_id": record.operation_id,
                    "expected_plan_sha256": record.plan.plan_sha256,
                    "signals": ["vin", "vout"],
                    "maximum_display_points": 2,
                    "window": {"start_s": 0, "stop_s": 2, "maximum_gap_s": 0.025},
                    "delay": {
                        "trigger": {"signal": "vin", "threshold_v": 0.5, "direction": "rising"},
                        "response": {"signal": "vout", "threshold_v": 0.5, "direction": "falling"},
                    },
                }
            ],
        },
    )
    invocation = [
        "paper-tran",
        "run",
        "--recipe",
        recipe["path"],
        "--sha256",
        recipe["sha256"],
        "--journal",
        str(base / "checkpoint.sqlite"),
        "--execute",
    ]
    if response == "transport_lost":
        assert main(invocation) == 2
        assert json.loads(capsys.readouterr().out)["status"] == "REJECTED"
    assert main(invocation) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["cache_hit"] is False
    assert first["measurements"][0]["delay"]["status"] == "ESTIMATED"
    assert main(invocation[:-1]) == 0
    assert json.loads(capsys.readouterr().out) == dict(first, cache_hit=True)
    assert main([*invocation[:-1], "--if-result-sha256", first["original_result_sha256"]]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "status": "UNCHANGED",
        "operation_id": record.operation_id,
        "original_result_sha256": first["original_result_sha256"],
        "cache_hit": True,
    }
    assert main([*invocation[:-1], "--if-result-sha256", "0" * 64]) == 0
    assert json.loads(capsys.readouterr().out) == dict(first, cache_hit=True)
    assert sum(len(call.args) == 2 for call in native.observe.await_args_list) == 1
    assert native.provider.analog_result.await_count == 1
