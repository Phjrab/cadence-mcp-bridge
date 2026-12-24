"""Run the host/guest exchange offline using a fake admitted EDA worker."""

from __future__ import annotations

import ast
import copy
import hashlib
import importlib
import json
import os
import shlex
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import pytest
from test_layout_assura import Rig

from cadence_mcp_bridge import _assura_worker as worker
from cadence_mcp_bridge import layout_assura as adapter
from cadence_mcp_bridge import layout_assura_guest as host
from cadence_mcp_bridge.layout_assura import CheckResult
from cadence_mcp_bridge.layout_assura_guest import GuestAssuraRunner, GuestRoute, guest_asset
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.runtime_context import ExecutionContext


def _digest(value: object) -> str:
    return hashlib.sha256(host._canonical(value)).hexdigest()


class Guest:
    def __init__(
        self, root: Path, patch: pytest.MonkeyPatch, kind: Literal["drc", "lvs"] = "drc"
    ) -> None:
        if os.name == "posix":
            root.chmod(0o700)
        self.rig = Rig(root, patch, kind)
        job = self.rig.job
        self.paths = dict(
            root=str(job.root),
            engine=str(job.engine.path),
            rsf=str(job.run_file.path),
            exporter=str(job.exporter.path),
            deck=str(job.deck),
            options=str(job.options),
        )
        self.route = GuestRoute(
            context_sha256="1" * 64,
            authority_sha256="2" * 64,
            site_sha256="3" * 64,
            worker_sha256=hashlib.sha256(guest_asset()).hexdigest(),
            protected_sha256="4" * 64,
            paths_sha256=_digest(self.paths),
            engine_sha256=job.engine.sha256,
            rsf_sha256=job.run_file.sha256,
            exporter_sha256=job.exporter.sha256,
            profile=job.profile,
            binding=self.rig.request.binding,
            layout_sha256=self.rig.request.expected_layout_sha256,
            extents=self.rig.live.extents,
        )
        self.scope = self.route.scope()
        self.session = SimpleNamespace(check=self.check)
        self.eda = self
        self.rechecks = 0
        self.live = copy.deepcopy(self.scope)
        self.problem = ""
        self.context = SimpleNamespace(
            context_sha256=self.route.context_sha256,
            resolve=lambda name: None,
            contracts=SimpleNamespace(environment=None),
            transport=SimpleNamespace(remote_root="/fictional"),
        )
        patch.setattr(host, "_ssh", lambda env: ["mock"])
        patch.setattr(host, "run_fixed", self.exchange)

    def check(self) -> None:
        self.rechecks += 1

    def observe(self) -> dict[str, object]:
        return {
            **self.live,
            "used_bytes": self.rig.live.used_bytes,
            "hard_quota_bytes": self.rig.live.hard_quota_bytes,
        }

    @contextmanager
    def admit(self, packet: dict[str, Any]) -> Iterator[Guest]:
        assert packet["scope_sha256"] == self.route.sha256
        assert packet["request"] == self.rig.request.model_dump(mode="json")
        yield self

    def program(
        self,
        session: object,
        journal: Any,
        argv: list[str],
        label: str,
        seconds: float,
        limit: int,
    ) -> None:
        assert session is self.session
        assert 0 < seconds < 60 and limit == 8192
        if label == "assura":
            assert argv == [self.paths["engine"], self.paths["rsf"]]
        else:
            assert label == "assura-export" and argv == [self.paths["exporter"]]
        self.rig.dispatch(self.rig.job, Path(journal.job), seconds, export=label == "assura-export")
        if self.problem == "protected":
            self.live["protected_sha256"] = "6" * 64
        if self.problem == "extents":
            self.live["extents_sha256"] = "7" * 64

    def exchange(
        self,
        argv: list[str],
        request: bytes,
        environment: dict[str, str],
        *,
        timeout: float,
        limit: int,
    ) -> tuple[int, bytes, bytes]:
        assert argv[:2] == ["mock", "-c"] and len(argv) == 3
        bootstrap = shlex.split(argv[2])[0]
        assert self.route.worker_sha256 in bootstrap and self.route.site_sha256 in bootstrap
        assert self.rig.request.operation_id not in bootstrap
        assert 0 < timeout <= 60 and limit == 1 << 20
        _grammar(bootstrap)
        response = worker.entry(request, self.admit)  # type: ignore[no-untyped-call]
        if self.problem == "stderr":
            return 1, b"", b"private"
        if self.problem in ("packet_sha256", "report_sha256", "hard_quota_bytes"):
            data = json.loads(response)
            data[self.problem] = 8193 if self.problem == "hard_quota_bytes" else "9" * 64
            response = host._canonical(data)
        return 0, response, b""

    def run(self, seconds: int = 120, budget: int = 8192) -> CheckResult:
        runner = GuestAssuraRunner(cast(ExecutionContext, self.context), lambda request: self.route)
        return runner.run(self.rig.request, timeout_seconds=seconds, disk_bytes=budget)


def _grammar(text: str) -> None:
    # lib2to3 is available on the supported 3.12 CI interpreter. It admits
    # newer features too, so screen explicitly for syntax missing on 2.6.
    if sys.version_info < (3, 13):
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", "lib2to3 package is deprecated", DeprecationWarning)
            refactor = importlib.import_module("lib2to3.refactor")
        refactor.RefactoringTool([]).refactor_string(text, "worker")
    for node in ast.walk(ast.parse(text)):
        assert not isinstance(
            node,
            (
                ast.Set,
                ast.SetComp,
                ast.DictComp,
                ast.AnnAssign,
                ast.JoinedStr,
                ast.Starred,
                ast.NamedExpr,
                ast.AsyncFunctionDef,
                ast.YieldFrom,
                ast.Nonlocal,
            ),
        )
        if isinstance(node, ast.FunctionDef):
            assert node.returns is None and not node.args.kwonlyargs
            assert not any(arg.annotation for arg in node.args.args)
        if isinstance(node, ast.With):
            assert len(node.items) == 1


def test_guest_timeout_at_clock_tick_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = SimpleNamespace(monotonic=lambda: 460.016)
    monkeypatch.setattr(host, "time", clock)
    monkeypatch.setattr(adapter, "time", clock)
    setup = Guest(tmp_path, monkeypatch)
    assert setup.run(seconds=120).count == 0
    assert setup.rig.calls == [False, True]


@pytest.mark.parametrize("kind", ["drc", "lvs"])
def test_guest_reuses_strict_host_parser(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: Literal["drc", "lvs"]
) -> None:
    _grammar(guest_asset().decode("ascii"))
    setup = Guest(tmp_path, monkeypatch, kind)
    if kind == "drc":
        setup.rig.summary.update(
            verdict="VIOLATIONS",
            counts=[1, 0, 0, 0],
            markers=[{"rule_id": "Mock", "layer": "MockA", "box": [10, 12, 20, 13]}],
        )
        assert setup.run().markers[0].object_ids == ("left", "right")
    else:
        setup.rig.summary.update(verdict="MISMATCH", counts=[0, 0, 0, 1], mismatched_pins=["P"])
        assert setup.run().mismatched_pins == ("P",)
    assert setup.rig.calls == [False, True] and setup.rechecks == 3
    with pytest.raises(LayoutRejected):
        setup.run()
    assert setup.rig.calls == [False, True]


@pytest.mark.parametrize(
    "problem",
    [
        "protected",
        "extents",
        "changed",
        "quota",
        "paths",
        "timeout",
        "report_sha256",
        "packet_sha256",
        "hard_quota_bytes",
        "stderr",
        "waived",
        "identity",
        "drift",
    ],
)
def test_rejects_changed_context_and_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    setup = Guest(tmp_path, monkeypatch)
    setup.problem = problem
    if problem == "changed":
        setup.rig.failure = "deck_changed"
    if problem == "paths":
        setup.paths["engine"] = setup.paths["rsf"]
    if problem == "waived":
        setup.rig.summary["waived"] = 1
    if problem == "identity":
        setup.context.context_sha256 = "0" * 64
    if problem == "drift":
        setup.rig.job.options.write_bytes(b"wrong")
    with pytest.raises(LayoutRejected, match="^assura_(unverified|timeout)$"):
        setup.run(1 if problem == "timeout" else 10, 100 if problem == "quota" else 8192)
    if problem in ("paths", "identity", "quota", "timeout", "drift"):
        assert not setup.rig.calls
    if problem in ("protected", "extents", "changed"):
        assert setup.rig.calls == [False]


@pytest.mark.parametrize("key", ["command", "path", "deck", "options", "script"])
def test_guest_rejects_unregistered_fields_before_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    setup = Guest(tmp_path, monkeypatch)
    packet = {
        "request": {**setup.rig.request.model_dump(mode="json"), key: "denied"},
        "scope_sha256": setup.route.sha256,
        "timeout_ms": 2000,
        "disk_bytes": 8192,
    }
    with pytest.raises(ValueError):
        worker.entry(host._canonical(packet), setup.admit)  # type: ignore[no-untyped-call]
    assert setup.rechecks == 0
