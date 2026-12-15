"""A synthetic fixed worker, with independent readback frames and the existing job journal."""

import copy
import hashlib
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from layout_v2_fixtures import approved, baseline
from test_layout_native import probe_registration, provider
from test_layout_worker import Runtime
from test_shared_reservations import root as root_fixture

from cadence_mcp_bridge import _layout_geometry as geo
from cadence_mcp_bridge import _layout_rendering as render
from cadence_mcp_bridge import _layout_worker as worker
from cadence_mcp_bridge import _native_operations as ops
from cadence_mcp_bridge import _shared_reservations as ledger
from cadence_mcp_bridge import layout_native as native
from cadence_mcp_bridge.layout_models import (
    LayoutDiffRequest,
    LayoutForkRequest,
    LayoutInspectRequest,
    LayoutSelectRequest,
)
from cadence_mcp_bridge.layout_v2_service import LayoutServiceV2

root = root_fixture
BEFORE = b"""MCP_LAYOUT_FRAME|1
TECH|10|5
LPP|PlaceholderLower|mock
LPP|PlaceholderUpper|mock
END_LAYOUT_FRAME
MCP_LAYOUT_GEOMETRY|2
"""
EDITED = b"""J|placed|MockInst|PlaceholderLibrary|PlaceholderDevice|R0|300|-100|295|-110|500|0
A|placed|toySpan|float|333.5
A|placed|toyCount|int|33
V|joint|PlaceholderLink|R0|5000|2500|4950|2450|5050|2550
W|track|PlaceholderLower|mock|1240|0|-620|5620|3000|0|0|5000|0|5000|3000
"""
END = b"END_LAYOUT_GEOMETRY\n"


class Synthetic(Runtime):
    geometry_adapter = geo

    def __init__(self, root):
        super().__init__(root)
        sample, plan, self.pack, self.catalog = baseline()
        self.registration = SimpleNamespace(geometry_catalog=self.catalog)
        self.geometry_catalog = self.catalog.model_dump(mode="json")
        self.policy = {
            "technology_library": "Tech",
            "layer_purposes": [p.model_dump() for p in self.pack.observed.layers],
        }
        base = sample.binding.model_copy(
            update={
                "revision_id": sample.binding.parent_revision_id,
                "parent_revision_id": None,
                "parent_revision_sha256": None,
            }
        )
        self.parent = {
            "binding": base.model_dump(mode="json"),
            "owned": False,
            "read_only": True,
            "layer_policy": self.policy,
            "path": "/observed/Design/Source/layout",
            "cellview": {"library": "Design", "cell": "Source", "view": "layout"},
        }
        self.original, _ = self.parse(self.parent)
        self.binding = sample.binding.model_copy(
            update={"parent_revision_sha256": self.original["semantic_sha256"]}
        )
        self.child = dict(
            probe_registration()["routes"][0],
            binding=self.binding.model_dump(mode="json"),
            layer_policy=self.policy,
        )
        self.fork = LayoutForkRequest(
            binding=self.binding,
            operation_id=str(uuid4()),
            expected_baseline_sha256=self.original["semantic_sha256"],
        )
        self.current, _ = self.parse(self.child)
        self.plan = plan.model_copy(
            update={
                "edits": (plan.edits[0].model_copy(update={"orientation": "R0"}), *plan.edits[1:]),
                "binding": self.binding,
                "expected_baseline_sha256": self.current["semantic_sha256"],
            }
        )
        self.readback = EDITED
        self.calls = []

    def parse(self, route, rows=b""):
        return worker.parse_frame(
            BEFORE + rows + END,
            route,
            render,
            geometry_catalog=self.geometry_catalog,
            geometry_adapter=geo,
        )

    def require_rules(self):
        return self.pack

    async def _invoke(self, action, payload):
        self.calls.append(action)
        dispatch = worker.LayoutWorker(self, ledger, ops)
        if action == "inspect":
            parent = payload["binding"]["revision_id"] == self.parent["binding"]["revision_id"]
            return self.original if parent else self.current
        if action == "lookup":
            return dispatch.lookup(payload["payload"]["plan"]["request"]["operation_id"], payload)
        return dispatch.execute(action, payload)

    def inspect_for_write(self, action, request):
        before = self.original if action == "fork" else self.current
        return copy.deepcopy(before), {}, self.child

    def write(self, session, action, request, before, selectors, route, job):
        self.writes += 1
        script = geo.view_script(
            render,
            self.geometry_catalog,
            route,
            source=self.parent["cellview"] if action == "fork" else None,
            selectors=selectors,
            tech=before["technology"],
            commands=None if action == "fork" else request["plan"]["normalized_edits"],
        )
        body = render.execution_script(script).split(b"procedure(mcpLayoutRun()")[-1]
        assert b"mcpV2Source(" in body and b"mcpV2Collect(" in body
        assert body.index(b"dbSave(cv)") < body.index(b"dbClose(cv)") < body.rindex(b'"r")')
        if action == "apply":
            for cmd in (b"dbCreateParamInst(", b"dbCreatePath(", b"dbCreateVia("):
                assert body.count(cmd) == 1
            assert b"dbCopyCellView" not in body
        else:
            assert b"dbCopyCellView" in body and b'"a")' not in body
        self.current, _ = self.parse(route, self.readback if action == "apply" else b"")
        return {"snapshot": self.current, "saved": True, "reopened": not self.failure}


async def test_full_offline_roundtrip_and_replay(root):
    fixture = Synthetic(root)
    service = LayoutServiceV2(fixture)
    counter = (root / ledger.LEDGER).read_bytes()
    fork = await service.fork(fixture.fork)
    assert fork.status == "FORK_VERIFIED" and fork.snapshot.owned
    assert (await service.fork(fixture.fork)).replayed
    plan = await service.plan(fixture.plan)
    receipt = await service.apply(approved(plan))
    assert receipt.status == "EDIT_VERIFIED" and receipt.diff.matches_plan
    assert {c.object_id for c in receipt.diff.changes} == {"placed", "track", "joint"}
    assert receipt.saved and receipt.reopened and receipt.source_unchanged
    replay = await LayoutServiceV2(fixture).apply(approved(plan))
    assert fixture.calls[-1] == "lookup" and replay.replayed and not replay.executed
    assert receipt.snapshot == replay.snapshot
    assert receipt.snapshot == await service.inspect(LayoutInspectRequest(binding=fixture.binding))
    diff = await service.diff(
        LayoutDiffRequest(
            binding=fixture.binding,
            before_revision_id=fixture.binding.parent_revision_id,
            expected_before_sha256=fixture.fork.expected_baseline_sha256,
        )
    )
    assert len(diff.diff.changes) == 3
    selected = await service.select(
        LayoutSelectRequest(
            binding=fixture.binding,
            expected_baseline_sha256=receipt.snapshot.semantic_sha256,
        )
    )
    assert selected.snapshot == receipt.snapshot
    assert fixture.writes == 2 and (root / ledger.LEDGER).read_bytes() == counter


def test_bundle_attests_catalog_and_renderer(tmp_path):
    fixture = Synthetic(tmp_path)
    doc = probe_registration()
    doc["libraries"].append(
        {
            "name": "PlaceholderLibrary",
            "path": "/observed/PlaceholderLibrary",
            "tree_sha256": "c" * 64,
        }
    )
    next(lib for lib in doc["libraries"] if lib["name"] == "Tech")["tree_sha256"] = "f" * 64
    doc["routes"] = [fixture.parent, fixture.child]
    doc["geometry_catalog"] = fixture.geometry_catalog
    doc["rule_scope"] = fixture.pack.scope("Tech", fixture.catalog.rule_pack_sha256).model_dump(
        mode="json"
    )
    doc["protected_views"].append(
        {
            "path": "/observed/Design/ExampleSource/schematic",
            "tree_sha256": "b" * 64,
        }
    )

    def registered():
        return native.LayoutRegistration.model_validate_json(worker.canonical(doc))

    bundle = native.build_layout_bundle(
        provider().context,
        registered(),
        native_provider_sha256="c" * 64,
        identity_manifest_sha256="d" * 64,
        confirmation_sha256="e" * 64,
    )
    assert bundle.provider.geometry_catalog == fixture.catalog
    manifest = json.loads(bundle.assets["manifest.json"])
    assert (
        manifest["files"]["geometry.py"]["sha256"]
        == hashlib.sha256(bundle.assets["geometry.py"]).hexdigest()
    )
    geo.check_registration(json.loads(bundle.assets["registration.json"]))
    doc["protected_views"][-1]["tree_sha256"] = "a" * 64
    with pytest.raises(ValueError, match="protected_schematic"):
        registered()
    with pytest.raises(ValueError, match="scope"):
        geo.check_registration(doc)


@pytest.mark.parametrize(
    ("original", "bad"),
    [
        (b"toySpan|float|333.5", b"toySpan|float|333.4"),
        (b"toyCount|int", b"toyCount|float"),
        (b"PlaceholderLink", b"UnknownVia"),
        (b"PlaceholderDevice", b"UnknownDevice"),
        (b"|4950|", b"|4955|"),
        (b"|295|", b"|296|"),
        (b"|1240|", b"|1230|"),
        (b"W|track", b"W|joint"),
        (b"J|placed", b"Z|placed"),
        (b"V|joint", b"V|-"),
    ],
)
def test_fail_closed_readback(tmp_path, original, bad):
    fixture = Synthetic(tmp_path)
    with pytest.raises(ValueError):
        fixture.parse(fixture.child, EDITED.replace(original, bad))


async def test_no_adoption_or_repeated_uncertain_dispatch(root):
    fixture = Synthetic(root)
    service = LayoutServiceV2(fixture)
    request = approved(await service.plan(fixture.plan))
    with pytest.raises(ValueError, match="verified_fork_required"):
        await service.apply(request)
    assert fixture.writes == 0
    await service.fork(fixture.fork)
    fixture.failure = True
    with pytest.raises(ValueError, match="reopen"):
        await service.apply(request)
    replay = await service.apply(request)
    assert replay.replayed and replay.status == "OUTCOME_UNKNOWN" and not replay.executed
    assert fixture.writes == 2
    # An uncertain destination cannot be adopted even if it looks unchanged.
    fixture.current, _ = fixture.parse(fixture.child)
    renewed = fixture.plan.model_copy(update={"operation_id": str(uuid4())})
    with pytest.raises(ValueError, match="already_sealed"):
        await service.apply(approved(await service.plan(renewed)))
    assert fixture.writes == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("request_sha256", "0" * 64),
        ("operation_id", str(uuid4())),
        ("executed", 1),
        ("reopened", False),
        ("source_unchanged", False),
    ],
)
async def test_prior_receipt_fields_required(root, field, value):
    fixture = Synthetic(root)
    service = LayoutServiceV2(fixture)
    raw = await fixture._invoke("fork", fixture.fork.model_dump(mode="json"))
    raw[field] = value
    with pytest.raises(ValueError, match="layout_(operation_id_mismatch|reopen_evidence_required)"):
        service._receipt(raw, fixture.fork)


@pytest.mark.parametrize(
    "fault", ["width", "via", "parameter", "normalization", "digest", "catalog"]
)
async def test_guest_rechecks_before_any_write_even_on_rehashed_request(root, fault):
    fixture = Synthetic(root)
    service = LayoutServiceV2(fixture)
    await service.fork(fixture.fork)
    request = approved(await service.plan(fixture.plan)).model_dump(mode="json")
    plan = request["plan"]
    placement, path, via = plan["request"]["edits"]
    if fault == "width":
        path["width_um"] = "1"
    elif fault == "via":
        via["via_id"] = "unregistered"
    elif fault == "parameter":
        placement["parameters"][0]["value"] = "9"
    elif fault == "normalization":
        plan["normalized_edits"].reverse()
    elif fault == "catalog":
        plan["catalog_sha256"] = "0" * 64
    else:
        plan["expected_semantic_sha256"] = "0" * 64
    plan["plan_sha256"] = "0" * 64
    request["expected_plan_sha256"] = plan["plan_sha256"] = worker.digest(plan)
    with pytest.raises(ValueError, match="layout_"):
        await fixture._invoke("apply", request)
    assert fixture.writes == 1
    assert not (root / ledger.JOBS / fixture.plan.operation_id).exists()


async def test_exact_same_id_conflict_and_incomplete_frame(root):
    fixture = Synthetic(root)
    service = LayoutServiceV2(fixture)
    await service.fork(fixture.fork)
    request = approved(await service.plan(fixture.plan))
    # Structurally valid, but the newly requested via is absent after reopening.
    fixture.readback = b"".join(
        r for r in EDITED.splitlines(keepends=True) if not r.startswith(b"V|")
    )
    with pytest.raises(ValueError, match="readback_geometry_mismatch"):
        await service.apply(request)
    assert (await service.apply(request)).status == "OUTCOME_UNKNOWN"
    tampered = request.model_dump(mode="json")
    tampered["plan"]["normalized_edits"].reverse()
    with pytest.raises(ValueError, match="replay_conflict"):
        await fixture._invoke("apply", tampered)
    assert fixture.writes == 2


def test_distinct_frame_required_and_no_geometry_runtime_fallback(tmp_path):
    fixture = Synthetic(tmp_path)
    with pytest.raises(ValueError, match="unregistered_frame"):
        worker.parse_frame(BEFORE + END, fixture.child, render)
    for raw in (BEFORE, BEFORE + END + END, BEFORE + b"\n" + END):
        with pytest.raises(ValueError, match="layout_geometry"):
            worker.parse_frame(
                raw,
                fixture.child,
                render,
                geometry_catalog=fixture.geometry_catalog,
                geometry_adapter=geo,
            )
    view = geo.view_script(render, fixture.geometry_catalog, fixture.parent)
    assert b"dbSave(" not in view and b"dbCopyCellView" not in view
    assert b"cdfGetInstCDF" in view and b"mcpV2CheckNumber" in view
    with pytest.raises(ValueError, match="owned_working_revision"):
        geo.view_script(render, fixture.geometry_catalog, fixture.parent, commands=[])
