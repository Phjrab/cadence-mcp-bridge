"""Exercise both sides with in-process synthetic admission, no subprocess or connection."""

from __future__ import annotations

import ast
import hashlib
import importlib
import json
import shlex
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from cadence_mcp_bridge import _owned_worker as guest
from cadence_mcp_bridge import layout_owned_guest as host
from cadence_mcp_bridge.layout_owned import Catalog, Layer, Layout, Rect
from cadence_mcp_bridge.layout_owned_native import OwnedTarget, owned_digest, render_owned
from cadence_mcp_bridge.runtime_context import ExecutionContext
from cadence_mcp_bridge.variable_contracts import canonical_digest

TARGET = OwnedTarget(
    library="Fresh",
    cell="Toy",
    schematic_library="Ref",
    schematic_cell="Toy",
    technology_library="Technology",
)
CAT = Catalog(dbu_per_um=100, grid=2, layers=(Layer(layer="A", purpose="draw", minimum_width=4),))
PLAN = Layout(objects=(Rect(object_id="rail", layer="A", box=(0, 0, 12, 4)),))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def grammar(text: str) -> None:
    if sys.version_info < (3, 13):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            parser = importlib.import_module("lib2to3.refactor")
            parser.RefactoringTool([]).refactor_string(text, "owned")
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
            ),
        )
        if isinstance(node, ast.FunctionDef):
            assert node.returns is None and not node.args.kwonlyargs


class Site:
    def __init__(self, root: Path, patch: pytest.MonkeyPatch) -> None:
        self.job_id = "first"
        self.problem = ""
        self.calls: list[bool] = []
        self.eda = self
        self.session = SimpleNamespace(check=lambda: None)
        self.cds = b"synthetic"
        self.paths = {k: str(root / k) for k in ("root", "library", "ocean")}
        self.cell = root / "library" / "Toy"
        (root / "library").mkdir(mode=0o700)
        (root / "root").mkdir(mode=0o700)
        (root / "ocean").write_bytes(b"mock")
        self.config = host.GuestCopyScope(
            context_sha256="1" * 64,
            authority_sha256="2" * 64,
            site_sha256="3" * 64,
            worker_sha256=sha(host.guest_asset()),
            ocean_sha256=sha(b"mock"),
            source_sha256="4" * 64,
            schematic_sha256="5" * 64,
            technology_sha256="6" * 64,
            rule_pack_sha256="7" * 64,
            pdk_id="toy",
            cell="Toy",
            design_id="design",
            catalog=CAT,
            destinations=(
                host.GuestDestination(
                    target=TARGET,
                    cds_sha256=sha(self.cds),
                    paths_sha256=sha(
                        json.dumps(self.paths, sort_keys=True, separators=(",", ":")).encode()
                    ),
                ),
            ),
        )
        self.scope = self.config.model_dump(mode="json")
        self.live = {
            **self.scope,
            "materialization": owned_digest(TARGET, CAT, PLAN),
            "layout_tree_sha256": None,
            "protected_sha256": "a" * 64,
            "hard_quota_bytes": 100000,
            "used_bytes": 0,
        }
        context = SimpleNamespace(
            context_sha256="1" * 64,
            contracts=SimpleNamespace(environment=None),
            transport=SimpleNamespace(remote_root="/fictional"),
            resolve=lambda name: None,
        )
        pack = SimpleNamespace(
            provenance="operator_transcribed", pdk_id="toy", technology_sha256="6" * 64
        )
        patch.setattr(host, "read_rule_pack", lambda *args: (pack, "7" * 64))
        patch.setattr(Catalog, "check_pack", lambda self, p: None)
        patch.setattr(host, "_ssh", lambda env: ["mock"])
        patch.setattr(host, "run_fixed", self.exchange)
        self.copies = host.GuestCopies(
            cast(ExecutionContext, context), self.config, root / "unused"
        )
        self.copies.validate_scope("Toy", CAT, "4" * 64, "5" * 64, "7" * 64)

    def observe(self) -> dict[str, Any]:
        return self.live

    @contextmanager
    def admit(self, packet: dict[str, Any]) -> Iterator[Site]:
        assert packet["scope_sha256"] == canonical_digest(self.config)
        assert packet["revision_id"] == "r0001"
        self.plan = Layout.model_validate_json(json.dumps(packet["layout"]))
        yield self

    def render(self, read: bool) -> bytes:
        if self.problem == "script":
            return b"unapproved"
        return render_owned(TARGET, CAT, self.plan, read_only=read)

    def program(
        self, session: object, journal: Any, argv: list[str], label: str, seconds: float, limit: int
    ) -> None:
        assert session is self.session and label == "layout" and 0 < seconds <= 60
        assert argv[0] == self.paths["ocean"] and argv[-2] == "-restore"
        assert limit == 100000 - self.live["used_bytes"]
        read = self.cell.exists()
        assert Path(argv[-1]).read_bytes() == self.render(read)
        self.calls.append(read)
        self.live["used_bytes"] += 20000
        pin = self.live["materialization"]
        if not read:
            (self.cell / "layout").mkdir(parents=True)
            self.live["layout_tree_sha256"] = "d" * 64
            data = f"MCP_OWNED_SAVED|{pin}\n"
        else:
            data = (
                f"MCP_OWNED_OPEN|{pin}\nR|rail|A|draw|0|0|12|4\nMCP_LAYOUT_GEOMETRY|2\n"
                f"END_LAYOUT_GEOMETRY\nMCP_OWNED_END|{pin}\n"
            )
            if self.problem == "geometry":
                data = data.replace("12|4", "10|4")
            if self.problem == "tree":
                self.live["layout_tree_sha256"] = "b" * 64
        if self.problem == "protected":
            self.live["protected_sha256"] = "9" * 64
        (Path(journal.work) / "layout.stdout").write_bytes(("private log\n" + data).encode())

    def exchange(
        self, argv: list[str], raw: bytes, env: dict[str, str], *, timeout: float, limit: int
    ) -> tuple[int, bytes, bytes]:
        assert argv[:2] == ["mock", "-c"] and timeout <= 60 and limit == 1 << 20
        bootstrap = shlex.split(argv[2])[0]
        assert self.config.worker_sha256 in bootstrap and self.config.site_sha256 in bootstrap
        assert b"dbCreate" not in raw and b"ocean" not in raw
        if self.problem == "extra":
            payload = json.loads(raw)
            payload["layout"]["objects"][0]["path"] = "bad"
            raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        response = guest.entry(raw, self.admit)  # type: ignore[no-untyped-call]
        assert b"private log" not in response
        if self.problem == "receipt":
            response = response.replace(sha(raw).encode(), b"0" * 64)
        return 0, response, b""

    def save(self) -> Layout:
        return self.copies.save("r0001", PLAN, timeout_seconds=50, disk_bytes=100000)


def test_guest_timeout_at_clock_tick_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(host, "time", SimpleNamespace(monotonic=lambda: 460.016))
    site = Site(tmp_path, monkeypatch)
    assert site.copies.save("r0001", PLAN, timeout_seconds=120, disk_bytes=100000) == PLAN
    assert site.calls == [False, True]


def test_guest_cycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    grammar(host.guest_asset().decode("ascii"))
    site = Site(tmp_path, monkeypatch)
    assert site.save() == PLAN
    site.job_id = "second"
    assert site.copies.reopen("r0001", PLAN, timeout_seconds=50, disk_bytes=100000) == PLAN
    with pytest.raises(ValueError):
        site.save()
    assert site.calls == [False, True, True]


@pytest.mark.parametrize("problem", ["tree", "geometry", "protected", "receipt", "extra", "script"])
def test_reject_unregistered_inputs_and_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    site = Site(tmp_path, monkeypatch)
    site.problem = problem
    with pytest.raises(ValueError, match="owned_guest_unverified"):
        site.save()
    if problem in ("script", "extra"):
        assert not site.calls


def test_registration_and_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    site = Site(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        site.copies.validate_scope("Other", CAT, "4" * 64, "5" * 64, "7" * 64)
    with pytest.raises(ValueError):
        site.copies.save("r0002", PLAN, timeout_seconds=10, disk_bytes=100000)
    site.live["used_bytes"] = 100001
    with pytest.raises(ValueError):
        site.save()
    assert not site.calls
