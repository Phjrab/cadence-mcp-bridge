"""Operator guard tests on invented DBU geometry. No EDA process is launched."""

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from cadence_mcp_bridge import layout_repair_native as native
from cadence_mcp_bridge.layout_native import LayoutRegisteredLibrary
from cadence_mcp_bridge.layout_owned import Catalog, Layer, Layout, Rect
from cadence_mcp_bridge.layout_owned_native import OwnedTarget, owned_digest
from cadence_mcp_bridge.variable_contracts import canonical_digest

LIMITS = {"timeout_seconds": 30, "disk_bytes": 1 << 20}


class Harness:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.pack = root / "toy.json"
        self.pack.write_text(
            json.dumps(
                {
                    "schema": "layout-rule-pack-v1",
                    "provenance": "operator_transcribed",
                    "pdk_id": "toy",
                    "technology_sha256": "a" * 64,
                    "observed": {
                        "dbu_per_um": 10,
                        "manufacturing_grid_um": "0.1",
                        "layers": [{"layer": "Wire", "purpose": "draw"}],
                        "pcells": [],
                        "vias": [],
                    },
                    "rules": [
                        {
                            "id": "Mock",
                            "layers": ["Wire", "draw"],
                            "kind": "min_width",
                            "value_um": "0.2",
                            "drc_confirmed": False,
                            "source": {
                                "document": "Fixture",
                                "item": "Mock",
                                "page": 1,
                                "revision": "Demo",
                            },
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        self.ocean = root / "dummy"
        self.ocean.write_bytes(b"opaque fixture")
        libraries = []
        for name, digest in (
            ("First", None),
            ("Second", None),
            ("Tech", "a" * 64),
            ("Original", "b" * 64),
        ):
            path = root / name
            path.mkdir()
            libraries.append(LayoutRegisteredLibrary(name=name, path=str(path), tree_sha256=digest))
        self.bindings = native.CopyBindings(ocean=str(self.ocean), libraries=tuple(libraries))
        self.scope = native.CopyScope(
            cell="Toy",
            catalog=Catalog(
                dbu_per_um=10,
                grid=1,
                layers=(Layer(layer="Wire", purpose="draw", minimum_width=2),),
            ),
            source_sha256="b" * 64,
            schematic_sha256="c" * 64,
            rule_pack_sha256=hashlib.sha256(self.pack.read_bytes()).hexdigest(),
            technology_sha256="a" * 64,
            pdk_id="toy",
            ocean_sha256=hashlib.sha256(self.ocean.read_bytes()).hexdigest(),
            bindings_sha256=canonical_digest(self.bindings),
            targets=tuple(
                OwnedTarget(
                    library=name,
                    cell="Toy",
                    schematic_library="Original",
                    schematic_cell="Toy",
                    technology_library="Tech",
                )
                for name in ("First", "Second")
            ),
        )
        self.layout = Layout(objects=(Rect(object_id="rail", layer="Wire", box=(0, 0, 4, 4)),))
        self.live = native.CopyObservation(
            scope_sha256=canonical_digest(self.scope),
            source_sha256="b" * 64,
            schematic_sha256="c" * 64,
            technology_sha256="a" * 64,
            protected_sha256="d" * 64,
            layout_tree_sha256=None,
            hard_quota_bytes=LIMITS["disk_bytes"],
            used_bytes=0,
        )
        self.copies = native.NativeCopies(self.scope, self.pack, self.admit)
        self.events: list[tuple[str, bool]] = []
        self.drift: dict[str, object] = {}
        self.record = b"R|rail|Wire|draw|0|0|4|4"
        self.job = root / "job"

    @contextmanager
    def admit(
        self, intent: native.CopyIntent, deadline: float, limit: int
    ) -> Iterator[native.CopyJob]:
        self.events.append(("intent", intent.create))
        assert intent.scope_sha256 == canonical_digest(self.scope)
        assert intent.expected_layout_sha256 == canonical_digest(self.layout)
        assert intent.revision_id == "r0001" and limit == LIMITS["disk_bytes"]
        yield native.CopyJob(
            session=self,
            eda=self,
            observe=lambda: self.live,
            bindings=self.bindings,
            work_root=self.job,
        )

    def launch(
        self,
        job: native.CopyJob | None,
        scope: native.CopyScope,
        target: OwnedTarget,
        script: bytes,
        read_only: bool,
        deadline: float | None,
        limit: int,
    ) -> bytes:
        assert scope == self.scope and target == self.scope.targets[0]
        assert limit == self.live.hard_quota_bytes - self.live.used_bytes
        self.events.append(("invoke", read_only))
        digest = owned_digest(target, scope.catalog, self.layout).encode("ascii")
        assert digest in script
        if not read_only:
            self.live = self.live.model_copy(
                update={"layout_tree_sha256": "e" * 64, "used_bytes": 20}
            )
            return b"MCP_OWNED_SAVED|" + digest + b"\n"
        self.live = self.live.model_copy(update=self.drift)
        return b"\n".join(
            (
                b"MCP_OWNED_OPEN|" + digest,
                self.record,
                b"MCP_LAYOUT_GEOMETRY|2",
                b"END_LAYOUT_GEOMETRY",
                b"MCP_OWNED_END|" + digest,
                b"",
            )
        )

    def program(
        self,
        session: object,
        journal: native._Journal,
        argv: list[str],
        label: str,
        seconds: float,
        limit: int,
    ) -> None:
        # POSIX-only branch exercises fixed argv, actual exclusive files and the frame reader.
        assert session is self and label == "layout" and 0 < seconds <= LIMITS["timeout_seconds"]
        work = Path(journal.work)
        assert argv == [
            str(self.ocean),
            "-nograph",
            "-nocdsinit",
            "-log",
            str(work / "cadence.log"),
            "-cdslib",
            str(work / "cds.lib"),
            "-restore",
            str(work / "layout.ocn"),
        ]
        assert "Second" not in (work / "cds.lib").read_text()
        read_only = Path(journal.job).name == "reopen"
        result = self.launch(
            None,
            self.scope,
            self.scope.targets[0],
            (work / "layout.ocn").read_bytes(),
            read_only,
            None,
            limit,
        )
        if not read_only:
            (self.root / "First" / "Toy" / "layout").mkdir(parents=True)
        (work / "layout.stdout").write_bytes(result)


@pytest.fixture
def harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Harness:
    h = Harness(tmp_path)
    monkeypatch.setattr(native, "_launch", h.launch)
    return h


def test_create_reopen_and_read_only_recheck(harness: Harness) -> None:
    h = harness
    s = h.scope
    h.copies.validate_scope(
        s.cell, s.catalog, s.source_sha256, s.schematic_sha256, s.rule_pack_sha256
    )
    assert h.copies.save("r0001", h.layout, **LIMITS) == h.layout
    assert h.copies.reopen("r0001", h.layout, **LIMITS) == h.layout
    assert h.events == [
        ("intent", True),
        ("invoke", False),
        ("invoke", True),
        ("intent", False),
        ("invoke", True),
    ]
    with pytest.raises(ValueError, match="repair_copy_existence"):
        h.copies.save("r0001", h.layout, **LIMITS)
    assert h.events.count(("invoke", False)) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"layout_tree_sha256": "f" * 64},
        {"protected_sha256": "f" * 64},
        {"source_sha256": "f" * 64},
        {"schematic_sha256": "f" * 64},
        {"technology_sha256": "f" * 64},
        {"scope_sha256": "f" * 64},
        {"used_bytes": 1 << 21},
        {"hard_quota_bytes": 1 << 21},
    ],
)
def test_reject_drift_or_overrun(harness: Harness, change: dict[str, object]) -> None:
    harness.drift = change
    with pytest.raises(ValueError, match="repair_copy_drift|repair_live_custody"):
        harness.copies.save("r0001", harness.layout, **LIMITS)


def test_strict_frames_and_bounded_targets(harness: Harness) -> None:
    h = harness
    for invalid in ("r0000", "r0003", "r1", "r0001/..", "/tmp"):
        with pytest.raises(ValueError, match="repair_target_or_budget"):
            h.copies.save(invalid, h.layout, **LIMITS)
    with pytest.raises(ValueError, match="repair_target_or_budget"):
        h.copies.save("r0001", h.layout, timeout_seconds=0, disk_bytes=1)
    assert h.events == []
    h.record = b"R|rail|Wire|draw|0|0|4|5"
    with pytest.raises(ValueError):
        h.copies.save("r0001", h.layout, **LIMITS)
    assert h.events[-1] == ("invoke", True)


def test_private_scope_and_pins(harness: Harness) -> None:
    h = harness
    s = h.scope
    with pytest.raises(ValueError, match="repair_scope_mismatch"):
        h.copies.validate_scope(
            "Other", s.catalog, s.source_sha256, s.schematic_sha256, s.rule_pack_sha256
        )
    with pytest.raises(ValueError, match="repair_scope_invalid"):
        native.CopyScope.model_validate({**s.model_dump(), "targets": (s.targets[0],) * 2})
    h.pack.write_bytes(h.pack.read_bytes() + b" ")
    with pytest.raises(ValueError, match="hash_mismatch"):
        h.copies.save("r0001", h.layout, **LIMITS)
    assert h.events == []


def test_private_bindings(harness: Harness) -> None:
    h = harness
    h.bindings = h.bindings.model_copy(update={"ocean": str(h.root / "other")})
    with pytest.raises(ValueError, match="repair_live_custody"):
        h.copies.save("r0001", h.layout, **LIMITS)
    assert h.events == [("intent", True)]


def test_synthetic_pack_is_ineligible_even_with_a_matching_pin(harness: Harness) -> None:
    h = harness
    raw = h.pack.read_bytes().replace(b"operator_transcribed", b"synthetic_placeholder")
    h.pack.write_bytes(raw)
    changed = h.scope.model_copy(update={"rule_pack_sha256": hashlib.sha256(raw).hexdigest()})
    with pytest.raises(ValueError, match="repair_private_rules_required"):
        native.NativeCopies(changed, h.pack, h.admit).save("r0001", h.layout, **LIMITS)
    assert h.events == []


def test_deadline_and_quota_stop_before_reopen(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = harness
    ticks = iter((0.0, 1.0, 31.0))
    monkeypatch.setattr(native, "monotonic", lambda: next(ticks))
    with pytest.raises(ValueError, match="repair_copy_deadline"):
        h.copies.save("r0001", h.layout, **LIMITS)
    assert h.events == [("intent", True), ("invoke", False)]
    assert h.live.layout_tree_sha256 is not None
    monkeypatch.setattr(native, "monotonic", lambda: 0.0)
    h.live = h.live.model_copy(update={"used_bytes": h.live.hard_quota_bytes})
    with pytest.raises(ValueError, match="repair_program_bound"):
        h.copies.reopen("r0001", h.layout, **LIMITS)
    assert h.events == [("intent", True), ("invoke", False), ("intent", False)]


@pytest.mark.skipif(os.name != "posix", reason="Private POSIX fixed worker, synthetic launcher")
def test_fixed_program(tmp_path: Path) -> None:
    h = Harness(tmp_path.resolve())
    h.job.mkdir()
    assert h.copies.save("r0001", h.layout, **LIMITS) == h.layout
    assert h.events == [("intent", True), ("invoke", False), ("invoke", True)]
