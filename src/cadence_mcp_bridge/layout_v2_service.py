"""Typed geometry operations sharing the existing provider, lock and operation journal."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import ValidationError

from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_models import (
    ZERO_DIGEST,
    LayoutDiffRequest,
    LayoutForkRequest,
    LayoutInspectRequest,
    LayoutSelectRequest,
)
from cadence_mcp_bridge.layout_native import NativeLayoutProvider
from cadence_mcp_bridge.layout_v2_engine import (
    check_inventory,
    compute_diff_v2,
    forecast_v2,
    validate_plan_v2,
)
from cadence_mcp_bridge.layout_v2_models import (
    LayoutApplyRequestV2,
    LayoutPlanRequestV2,
    LayoutPlanV2,
    LayoutResultV2,
    LayoutSnapshotV2,
)
from cadence_mcp_bridge.schematic_plan import RevisionBinding


class LayoutServiceV2:
    def __init__(self, provider: NativeLayoutProvider):
        self.provider = provider
        catalog = provider.registration.geometry_catalog
        if catalog is None:
            raise LayoutRejected("layout_geometry_catalog_required")
        self.catalog = catalog

    def _observed(self, document: Any) -> LayoutSnapshotV2:
        snapshot = LayoutSnapshotV2.model_validate_json(json.dumps(document, allow_nan=False))
        if (
            document.get("semantic_sha256") != snapshot.semantic_sha256
            or snapshot.provenance != "native_readback"
            or snapshot.technology.provenance != "native_observed"
            or any(p.association != "native_verified" for p in snapshot.pins)
        ):
            raise LayoutRejected("layout_native_observation_required")
        check_inventory(snapshot, self.catalog)
        return snapshot

    async def inspect(self, request: LayoutInspectRequest) -> LayoutSnapshotV2:
        request = LayoutInspectRequest.model_validate_json(request.model_dump_json())
        data = await self.provider._invoke("inspect", request.model_dump(mode="json"))
        snapshot = self._observed(data)
        if snapshot.binding != request.binding:
            raise LayoutRejected("layout_inspect_binding_mismatch")
        return snapshot

    async def plan(self, request: LayoutPlanRequestV2) -> LayoutPlanV2:
        pack = self.provider.require_rules()
        self.catalog.check(pack, self.catalog.rule_pack_sha256, request.binding)
        before = await self.inspect(LayoutInspectRequest(binding=request.binding))
        try:
            plan, _ = forecast_v2(before, request, pack, self.catalog)
        except ValidationError:
            raise LayoutRejected("layout_geometry_out_of_bounds") from None
        # Leave room for the worker envelope and retained intent. No splitting or resubmission.
        if len(plan.model_dump_json().encode()) > 240_000:
            raise LayoutRejected("layout_plan_too_large")
        return plan

    async def fork(self, request: LayoutForkRequest) -> LayoutResultV2:
        request = LayoutForkRequest.model_validate_json(request.model_dump_json())
        pack = self.provider.require_rules()
        self.catalog.check(pack, self.catalog.rule_pack_sha256, request.binding)
        if request.binding.parent_revision_sha256 != request.expected_baseline_sha256:
            raise LayoutRejected("layout_fork_parent_hash_mismatch")
        raw = await self.provider._invoke("fork", request.model_dump(mode="json"))
        return self._receipt(raw, request)

    async def apply(self, request: LayoutApplyRequestV2) -> LayoutResultV2:
        request = LayoutApplyRequestV2.model_validate_json(request.model_dump_json())
        pack = self.provider.require_rules()
        plan = request.plan
        self.catalog.check(pack, plan.rule_pack_sha256, plan.request.binding)
        if (
            plan.catalog_sha256 != self.catalog.sha256
            or request.expected_plan_sha256 != plan.plan_sha256
        ):
            raise LayoutRejected("layout_expected_plan_digest_mismatch")
        payload = request.model_dump(mode="json")
        # A successful write changes the baseline. Resolve the exact durable identity first.
        raw = await self.provider._invoke("lookup", {"action": "apply", "payload": payload})
        if raw is None:
            current = await self.inspect(LayoutInspectRequest(binding=plan.request.binding))
            validate_plan_v2(current, request, pack, self.catalog)
            raw = await self.provider._invoke("apply", payload)
        return self._receipt(raw, request)

    def _receipt(
        self,
        raw: dict[str, Any],
        request: LayoutForkRequest | LayoutApplyRequestV2,
    ) -> LayoutResultV2:
        intent = request if isinstance(request, LayoutForkRequest) else request.plan.request
        binding = intent.binding
        if raw.get("operation_id") != intent.operation_id:
            raise LayoutRejected("layout_operation_id_mismatch")
        if raw.get("state") == "OUTCOME_UNKNOWN":
            return LayoutResultV2(
                status="OUTCOME_UNKNOWN",
                operation_id=intent.operation_id,
                binding=binding,
                replayed=raw.get("replayed", False),
            )
        identity = {
            "action": "fork" if isinstance(request, LayoutForkRequest) else "apply",
            "payload": request.model_dump(mode="json"),
        }
        receipt_pin = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("ascii")
        ).hexdigest()
        if (
            raw.get("schema_version") != 1
            or raw.get("state") != "SUCCEEDED"
            or raw.get("request_sha256") != receipt_pin
            or type(raw.get("executed")) is not bool
            or type(raw.get("replayed")) is not bool
            or not all(raw.get(k) is True for k in ("saved", "reopened", "source_unchanged"))
            or (raw.get("executed"), raw.get("replayed")) not in ((True, False), (False, True))
        ):
            raise LayoutRejected("layout_reopen_evidence_required")
        before = self._observed(raw["before"])
        after = self._observed(raw["snapshot"])
        if after.binding != binding or not after.owned or after.read_only:
            raise LayoutRejected("layout_owned_receipt_mismatch")
        pack = self.provider.require_rules()
        pack.observed.check_technology(before.technology)
        if isinstance(request, LayoutForkRequest):
            if (
                before.binding.revision_id != binding.parent_revision_id
                or before.semantic_sha256 != request.expected_baseline_sha256
            ):
                raise LayoutRejected("layout_fork_parent_mismatch")
            expected = LayoutSnapshotV2.model_validate(
                {
                    **before.model_dump(),
                    "binding": binding,
                    "owned": True,
                    "read_only": False,
                    "semantic_sha256": ZERO_DIGEST,
                    "provenance": "plan_prediction",
                }
            )
        else:
            expected = validate_plan_v2(before, request, pack, self.catalog)
        diff = compute_diff_v2(before, after, expected=expected)
        if not diff.matches_plan or (
            isinstance(request, LayoutApplyRequestV2)
            and diff != request.plan.preview.predicted_diff
        ):
            raise LayoutRejected("layout_readback_diff_mismatch")
        return LayoutResultV2(
            status="FORK_VERIFIED" if isinstance(request, LayoutForkRequest) else "EDIT_VERIFIED",
            binding=binding,
            new_revision=binding if isinstance(request, LayoutForkRequest) else None,
            operation_id=intent.operation_id,
            snapshot=after,
            diff=diff,
            saved=True,
            reopened=True,
            source_unchanged=True,
            executed=raw["executed"],
            replayed=raw["replayed"],
        )

    async def diff(self, request: LayoutDiffRequest) -> LayoutResultV2:
        current = await self.inspect(LayoutInspectRequest(binding=request.binding))
        prior = RevisionBinding.model_validate(
            {
                **request.binding.model_dump(),
                "revision_id": request.before_revision_id,
                "parent_revision_id": None,
                "parent_revision_sha256": None,
            }
        )
        data = await self.provider._invoke(
            "inspect",
            {
                "binding": prior.model_dump(mode="json"),
                "registered_revision": True,
            },
        )
        before = self._observed(data)
        if (
            before.binding.revision_id != prior.revision_id
            or before.semantic_sha256 != request.expected_before_sha256
        ):
            raise LayoutRejected("layout_diff_baseline_mismatch")
        return LayoutResultV2(
            status="DIFF",
            binding=request.binding,
            snapshot=current,
            diff=compute_diff_v2(before, current),
        )

    async def select(self, request: LayoutSelectRequest) -> LayoutResultV2:
        pack = self.provider.require_rules()
        self.catalog.check(pack, self.catalog.rule_pack_sha256, request.binding)
        snapshot = await self.inspect(LayoutInspectRequest(binding=request.binding))
        if snapshot.semantic_sha256 != request.expected_baseline_sha256:
            raise LayoutRejected("layout_selection_baseline_mismatch")
        return LayoutResultV2(status="SELECTED", binding=request.binding, snapshot=snapshot)
