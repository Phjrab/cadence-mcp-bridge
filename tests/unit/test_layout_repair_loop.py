"""Real MCP calls on serialized synthetic copies. No EDA or remote access."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from mcp import Client

from cadence_mcp_bridge.layout_assura import CheckResult, Marker
from cadence_mcp_bridge.layout_owned import Move, Resize
from cadence_mcp_bridge.layout_repair import (
    Apply,
    Approval,
    Control,
    Lookup,
    PlanInput,
    Rejected,
    Session,
    Submit,
    stop_reason,
)
from cadence_mcp_bridge.layout_repair_fixture import (
    Fixture,
    compare,
    drc,
    sample,
    synthetic_session,
)
from cadence_mcp_bridge.layout_repair_server import create_repair_server
from cadence_mcp_bridge.variable_contracts import canonical_digest


@pytest.mark.parametrize(
    "faults",
    [(), ("width",), ("spacing",), ("open",), ("short",), ("width", "spacing", "open", "short")],
)
async def test_closed_loop_via_mcp(tmp_path: Path, faults: tuple[str, ...]) -> None:
    scope = sample(faults=frozenset(faults))
    source = canonical_digest(scope)
    s = synthetic_session(tmp_path, scope)
    receipts = []
    original = None
    try:
        async with Client(create_repair_server(s)) as c:

            async def tool(name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
                reply = await c.call_tool(
                    "cadence_repair_" + name, {"request": args} if args else {}
                )
                assert not reply.is_error, reply.content
                assert isinstance(reply.structured_content, dict)
                return reply.structured_content

            for _ in range(24):
                v = await tool("inspect")
                t = v["target"]
                phase = t["phase"]
                if phase == "passed":
                    break
                assert not v["stop_reason"]
                op = {"operation_id": str(uuid4())}
                if phase in ("place", "repair"):
                    p = (
                        await tool("plan", {**t, "edits": v["scope"]["placement"]})
                        if phase == "place"
                        else await tool("suggest", t)
                    )
                    assert not p["plan"]["analog"]["mandatory_failures"]
                    job = "apply"
                    args = {
                        **op,
                        "plan": p["plan"]["request"],
                        "expected_plan_sha256": p["plan_sha256"],
                    }
                else:
                    job = "verify"
                    args = {**op, **t}
                await tool(job, args)
                for _ in range(100):
                    status = await tool("status", op)
                    if status["status"] != "pending":
                        break
                    await asyncio.sleep(0.01)
                assert status["status"] == "complete"
                item = await tool("result", op)
                receipts.append(item)
                assert item["receipt"] == status == await tool(job, args)
                assert not item["analog"]["mandatory_failures"]
                if item["check"]:
                    result = CheckResult.model_validate_json(json.dumps(item["check"]))
                    assert result.evidence == "SYNTHETIC"
                    assert result.request.binding.revision_id == t["revision_id"]
                    assert result.request.expected_layout_sha256 == t["layout_sha256"]
                    assert (
                        result.profile.deck_sha256
                        == (scope.drc if "drc" in phase else scope.lvs).deck_sha256
                    )
                    for marker in result.markers:
                        assert marker.layer and marker.box and marker.object_ids
                if original is None:
                    original = (tmp_path / "r0001").read_bytes()
            else:
                pytest.fail("session did not terminate")
            assert [x["receipt"]["phase"] for x in receipts[-4:]] == [
                "drc",
                "lvs",
                "final_drc",
                "final_lvs",
            ]
            assert len({x["layout_sha256"] for x in receipts[-4:]}) == 1
            assert len({x["receipt"]["operation_id"] for x in receipts}) == len(receipts)
            assert len(v["history"]) == len(receipts)
            assert v["iterations"] == 1 + len(faults)
            assert (tmp_path / "r0001").read_bytes() == original
            assert len(list(tmp_path.glob("r[0-9]*"))) == v["iterations"]
            assert canonical_digest(s.scope) == source
            assert v["measured_bytes"] == sum(f.stat().st_size for f in tmp_path.glob("r[0-9]*"))
            assert not drc(s.inspect().layout) and not any(compare(s.inspect().layout))
            if len(faults) == 4:
                assert {x["rule_id"] for x in receipts[1]["check"]["markers"]} == {
                    "TOY.WIDTH",
                    "TOY.SPACE",
                }
                first = next(r["check"] for r in receipts if r["receipt"]["phase"] == "lvs")
                assert (
                    first["mismatched_devices"]
                    and first["mismatched_nets"]
                    and first["mismatched_pins"]
                )
    finally:
        s.close()


def _plan(s: Session, edit: Move | Resize | None = None) -> Apply:
    view = s.inspect()
    p = s.plan(
        PlanInput(**view.target.model_dump(), edits=(edit,) if edit else view.scope.placement)
    )
    return Apply(
        operation_id=str(uuid4()), plan=p.request, expected_plan_sha256=canonical_digest(p)
    )


def _check(s: Session) -> Submit:
    return Submit(operation_id=str(uuid4()), **s.inspect().target.model_dump())


def _wait(s: Session, req: Apply | Submit) -> None:
    s.start(req)
    for _ in range(200):
        if s.status(Lookup(operation_id=req.operation_id)).status != "pending":
            return
        time.sleep(0.01)
    pytest.fail("pending")


@pytest.mark.parametrize(
    "blocked",
    [
        "path",
        "shell",
        "options",
        "waive",
        "deck",
        "cell",
        "command",
        "approval",
        "max_iterations",
        "profile",
        "environment",
    ],
)
async def test_mcp_closed(tmp_path: Path, blocked: str) -> None:
    s = synthetic_session(tmp_path)
    try:
        async with Client(create_repair_server(s)) as c:
            for tool in (await c.list_tools()).tools:
                assert tool.input_schema["additionalProperties"] is False
                for payload in ({blocked: "bad"}, {"request": {blocked: "bad"}}):
                    assert (await c.call_tool(tool.name, payload)).is_error
            assert not s.inspect().history
    finally:
        s.close()


def test_no_lvs_without_clean_drc_or_reuse_after_change(tmp_path: Path) -> None:
    s = synthetic_session(tmp_path)
    try:
        _wait(s, _plan(s))
        req = _check(s)
        with pytest.raises(Rejected):
            s.start(req.model_copy(update={"phase": "lvs"}))
        _wait(s, req)
        with pytest.raises(Rejected):
            s.start(req.model_copy(update={"phase": "lvs", "operation_id": str(uuid4())}))
        with pytest.raises(ValueError):
            _plan(s, Resize(object_id="east", variant="q1"))
        _wait(s, _plan(s, Resize(object_id="lead", width=4)))
        with pytest.raises(Rejected):
            s.start(req.model_copy(update={"operation_id": str(uuid4())}))
        with pytest.raises(Rejected, match="operation_id_conflict"):
            s.start(req.model_copy(update={"phase": "final_drc"}))
    finally:
        s.close()


def test_three_repeated_and_recovery(tmp_path: Path) -> None:
    s = synthetic_session(tmp_path)
    req = _plan(s)
    _wait(s, req)
    _wait(s, _check(s))
    s.close()
    s = synthetic_session(tmp_path)
    try:
        assert s.start(req).status == "complete"
        assert len(s.inspect().history) == 2
        for width in (6, 8):
            _wait(s, _plan(s, Resize(object_id="return", width=width)))
            _wait(s, _check(s))
        assert s.inspect().stop_reason == "same_violation_three_times"
        assert s.inspect().iterations == 3
        assert len(list(tmp_path.glob("r[0-9]*"))) == 3
        with pytest.raises(Rejected):
            _plan(s)
    finally:
        s.close()


def test_increasing_counts(tmp_path: Path) -> None:
    s = synthetic_session(tmp_path)
    try:
        _wait(s, _plan(s))
        first = _check(s)
        _wait(s, first)
        r = s.result(Lookup(operation_id=first.operation_id)).check
        assert r is not None
        reports = []
        for i in range(1, 4):
            markers = tuple(
                Marker(
                    layer="Track", box=(i, j, i + 1, j + 1), rule_id=f"R{i}", object_ids=("lead",)
                )
                for j in range(i)
            )
            reports.append(r.model_copy(update={"markers": markers}))
        assert stop_reason(reports) == "violations_increasing"
        assert stop_reason(reports[:2]) is None
    finally:
        s.close()


def test_analog_conflict_seals_without_dispatch(tmp_path: Path) -> None:
    s = synthetic_session(tmp_path)
    try:
        _wait(s, _plan(s))
        _wait(s, _check(s))
        req = _plan(s, Move(object_id="high", delta=(0, -40)))
        assert "rail_order/supply" in s.plan(req.plan).analog.mandatory_failures
        with pytest.raises(Rejected, match="analog_conflict"):
            s.start(req)
        assert s.inspect().stop_reason == "analog_conflict"
        assert not (tmp_path / "r0002").exists()
    finally:
        s.close()


def test_never_retry_partial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = synthetic_session(tmp_path)

    def fail(*args: Any, **kw: Any) -> None:
        raise TimeoutError

    monkeypatch.setattr(s.copies, "save", fail)
    req = _plan(s)
    _wait(s, req)
    s.close()
    s = synthetic_session(tmp_path)
    try:
        assert s.start(req).status == "unresolved"
        assert s.inspect().stop_reason == "time_limit"
        assert s.inspect().measured_bytes == 0
        assert s.inspect().history[-1].used_bytes == 0
        with pytest.raises(Rejected):
            s.start(req.model_copy(update={"operation_id": str(uuid4())}))
    finally:
        s.close()


def test_caps_and_scope(tmp_path: Path) -> None:
    sample_scope = sample()
    a = sample_scope.model_copy(update={"max_iterations": 1})
    s = synthetic_session(tmp_path, a)
    _wait(s, _plan(s))
    _wait(s, _check(s))
    s.close()
    assert s.inspect().stop_reason == "iteration_limit"
    with pytest.raises(Rejected, match="approval_changed"):
        synthetic_session(tmp_path, sample_scope).inspect()
    for i, reason in enumerate(("disk_limit", "time_limit", "clock_reversed")):
        now = [100.0]
        b = Approval.model_validate({**a.model_dump(), "disk_bytes": 1 if not i else a.disk_bytes})
        f = Fixture(tmp_path, b)

        def clock(values: list[float] = now) -> float:
            return values[0]

        s = Session(tmp_path / f"grant{i}", b, f, f, clock=clock)
        s.enroll()
        now[0] += (0, b.seconds + 1, -1)[i]
        assert s.inspect().stop_reason == reason
        with pytest.raises(Rejected):
            _plan(s)
        s.close()


@pytest.mark.parametrize("fault", ["clean", "spacing", "open", "unexpected"])
def test_control_expectations(tmp_path: Path, fault: str) -> None:
    if fault == "spacing":
        control = Control(
            kind="violation",
            marker=Marker(
                rule_id="TOY.SPACE",
                layer="Track",
                box=(48, 18, 52, 19),
                object_ids=("lead", "spur"),
            ),
        )
    elif fault == "open":
        control = Control(kind="disconnected", nets=("A",), devices=("Q2",))
    else:
        control = Control(kind="clean")
    faults = () if fault == "clean" else ("width" if fault == "unexpected" else fault,)
    a = sample(faults=frozenset(faults)).model_copy(update={"control": control})
    s = synthetic_session(tmp_path, a)
    try:
        _wait(s, _plan(s))
        _wait(s, _check(s))
        if fault in {"clean", "open"}:
            _wait(s, _check(s))
        v = s.inspect()
        assert (
            v.target.phase
            == {
                "clean": "final_drc",
                "unexpected": "stopped",
                "open": "repair",
                "spacing": "repair",
            }[fault]
        )
        if fault == "unexpected":
            assert v.stop_reason == "unexpected_control_result"
    finally:
        s.close()


def test_adapter_mode_before_side_effects(tmp_path: Path) -> None:
    a = sample()
    f = Fixture(tmp_path, a)
    f.evidence = "ASSURA"
    with pytest.raises(Rejected, match="adapter_mode"):
        Session(tmp_path / "journal", a, f, f)
    assert list(tmp_path.iterdir()) == []


def test_tampered_reopen_and_check_cap(tmp_path: Path) -> None:
    a = sample(faults=frozenset()).model_copy(update={"max_checks": 1})
    s = synthetic_session(tmp_path, a)
    try:
        _wait(s, _plan(s))
        _wait(s, _check(s))
        assert s.inspect().stop_reason == "check_limit"
    finally:
        s.close()
    other = tmp_path / "another"
    other.mkdir()
    s = synthetic_session(other)
    try:
        _wait(s, _plan(s))
        (other / "r0001").write_text('{"objects":[]}')
        _wait(s, _check(s))
        assert s.inspect().stop_reason == "dispatch_or_evidence_failed"
    finally:
        s.close()


def test_inverter_geometry_only_and_measured_cap(tmp_path: Path) -> None:
    a = sample(faults=frozenset())
    raw = a.model_dump()
    raw["analog"]["current_policy"] = "inverter_geometry_only"
    for row in raw["analog"]["routes"]:
        row["current_na"] = "UNVERIFIED"
    for metal in raw["limits"]["metals"]:
        metal["nanoamps_per_dbu"] = "UNVERIFIED"
    raw["disk_bytes"] = a.copy_bytes + 8192
    s = synthetic_session(tmp_path, Approval.model_validate(raw))
    try:
        _wait(s, _plan(s))
        spent = (tmp_path / "r0001").stat().st_size
        for _ in range(4):
            _wait(s, _check(s))
        v = s.inspect()
        assert v.target.phase == "passed"
        assert v.measured_bytes == spent
        assert [item.used_bytes for item in v.history] == [spent, 0, 0, 0, 0]
        for item in v.history:
            ev = s.result(Lookup(operation_id=item.operation_id))
            assert ev.analog.current_capacity == "UNVERIFIED"
            assert any(m.rule == "width" for m in ev.analog.metrics)
    finally:
        s.close()


def test_unknown_free_space_never_writes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    s = synthetic_session(tmp_path)

    def unreadable(path: object) -> None:
        raise OSError

    try:
        monkeypatch.setattr(shutil, "disk_usage", unreadable)
        _wait(s, _plan(s))
        assert s.inspect().stop_reason == "disk_unverified"
        assert s.inspect().history[-1].used_bytes is None
        assert not (tmp_path / "r0001").exists()
    finally:
        s.close()
