"""Development CLI for the same typed layout operations exposed through MCP."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from cadence_mcp_bridge.config import BridgeConfig
from cadence_mcp_bridge.errors import BridgeError, InvalidInputError
from cadence_mcp_bridge.layout_engine import LayoutRejected
from cadence_mcp_bridge.layout_floorplan import (
    LayoutFloorplan,
    read_floorplan,
    review_markdown,
    review_summary,
)
from cadence_mcp_bridge.layout_models import (
    LayoutApplyRequest,
    LayoutDiffRequest,
    LayoutForkRequest,
    LayoutInspectRequest,
    LayoutPlanRequest,
    LayoutSelectRequest,
)
from cadence_mcp_bridge.layout_reports import read_layout_report
from cadence_mcp_bridge.layout_rules import LayoutRulePack, read_rule_pack
from cadence_mcp_bridge.layout_server import LAYOUT_ACTIONS, LazyLayoutService
from cadence_mcp_bridge.layout_v2_models import (
    GeometryCatalog,
    LayoutApplyRequestV2,
    LayoutPlanRequestV2,
)
from cadence_mcp_bridge.layout_v2_server import LazyLayoutV2
from cadence_mcp_bridge.layout_verification import (
    DrcResult,
    LayoutCheckRequest,
    LayoutReportContext,
    LvsResult,
    ParsedLayoutReport,
)
from cadence_mcp_bridge.models import ErrorResponse

REQUEST_MODELS: dict[str, type[BaseModel]] = {
    "inspect": LayoutInspectRequest,
    "fork": LayoutForkRequest,
    "plan": LayoutPlanRequest,
    "apply": LayoutApplyRequest,
    "diff": LayoutDiffRequest,
    "select": LayoutSelectRequest,
}


V2_MODELS: dict[str, type[BaseModel]] = {
    **{name + "-v2": model for name, model in REQUEST_MODELS.items()},
    "plan-v2": LayoutPlanRequestV2,
    "apply-v2": LayoutApplyRequestV2,
}


OFFLINE_MODELS: dict[str, type[BaseModel]] = {
    "rule-pack": LayoutRulePack,
    "floorplan": LayoutFloorplan,
    "geometry-catalog": GeometryCatalog,
    "verification-request": LayoutCheckRequest,
    "report-context": LayoutReportContext,
    "drc-result": DrcResult,
    "lvs-result": LvsResult,
    "parsed-report": ParsedLayoutReport,
}


def add_layout_parser(subparsers: argparse._SubParsersAction[Any]) -> None:
    parser = subparsers.add_parser(
        "layout", help="Experimental layout tools and local schema checks.",
        description="Experimental layout interface. Native actions require a registered "
        "development context. Offline checks do not enable native execution.",
    )
    actions = parser.add_subparsers(dest="layout_action", required=True)
    schema = actions.add_parser("schema", help="Local typed request schemas; no VM contact.")
    schema.add_argument(
        "--action", choices=(*LAYOUT_ACTIONS, *V2_MODELS, *OFFLINE_MODELS)
    )
    floorplan = actions.add_parser(
        "validate-floorplan", help="Check a review proposal against its pinned local pack only."
    )
    floorplan.add_argument("--file", type=Path, required=True)
    floorplan.add_argument("--rule-pack", type=Path, required=True)
    floorplan.add_argument("--format", choices=("json", "markdown"), default="json")
    reports = actions.add_parser(
        "parse-report", help="Parse an offline, hash-bound DRC or LVS text subset. No engine runs."
    )
    reports.add_argument("--context-file", type=Path, required=True)
    reports.add_argument("--file", type=Path, required=True)
    rules = actions.add_parser("validate-rules", help="Check one offline rule pack, no VM access.")
    rules.add_argument("--file", type=Path, required=True)
    rules.add_argument("--expected-sha256")
    for name in (*LAYOUT_ACTIONS, *V2_MODELS):
        command = actions.add_parser(name)
        command.add_argument("--request", type=Path, required=True)
        command.add_argument("--settings", type=Path)
        command.add_argument("--context")


def read_layout_request(path: Path) -> bytes:
    # Local envelopes are bounded data; a file path is never forwarded to the worker.
    if path.is_symlink() or path.is_junction() or not path.is_file():
        raise InvalidInputError("Layout request must be a regular local JSON file")
    with path.open("rb") as stream:
        payload = stream.read(1_048_577)
    if len(payload) > 1_048_576:
        raise InvalidInputError("Layout request exceeds the local size limit")
    return payload


async def dispatch_layout(layout: LazyLayoutService, action: str, payload: bytes) -> BaseModel:
    # Keep all dispatch names fixed; no user-controlled callable/module lookup.
    if action == "inspect":
        return await layout.inspect(LayoutInspectRequest.model_validate_json(payload))
    if action == "fork":
        return await layout.fork(LayoutForkRequest.model_validate_json(payload))
    if action == "plan":
        return await layout.plan(LayoutPlanRequest.model_validate_json(payload))
    if action == "apply":
        return await layout.apply(LayoutApplyRequest.model_validate_json(payload))
    if action == "diff":
        return await layout.diff(LayoutDiffRequest.model_validate_json(payload))
    if action == "select":
        return await layout.select(LayoutSelectRequest.model_validate_json(payload))
    raise InvalidInputError("Unknown layout action")


async def dispatch_v2(layout: LazyLayoutV2, action: str, payload: bytes) -> BaseModel:
    if action == "inspect-v2":
        return await layout.inspect(LayoutInspectRequest.model_validate_json(payload))
    if action == "fork-v2":
        return await layout.fork(LayoutForkRequest.model_validate_json(payload))
    if action == "plan-v2":
        return await layout.plan(LayoutPlanRequestV2.model_validate_json(payload))
    if action == "apply-v2":
        return await layout.apply(LayoutApplyRequestV2.model_validate_json(payload))
    if action == "diff-v2":
        return await layout.diff(LayoutDiffRequest.model_validate_json(payload))
    if action == "select-v2":
        return await layout.select(LayoutSelectRequest.model_validate_json(payload))
    raise InvalidInputError("Unknown layout action")


def layout_cli(arguments: argparse.Namespace) -> int:
    try:
        if arguments.layout_action == "validate-floorplan":
            try:
                plan, pack = read_floorplan(arguments.file, arguments.rule_pack)
            except LayoutRejected as exc:
                raise InvalidInputError(
                    "Invalid layout floorplan or rule pack", details={"reason": exc.reason}
                ) from None
            if arguments.format == "markdown":
                print(review_markdown(plan, pack))
            else:
                print(json.dumps(review_summary(plan, pack)))
            return 0
        if arguments.layout_action == "parse-report":
            try:
                report = read_layout_report(arguments.context_file, arguments.file)
            except LayoutRejected as exc:
                raise InvalidInputError(
                    "Invalid offline layout report", details={"reason": exc.reason}
                ) from None
            print(report.model_dump_json())
            return 0
        if arguments.layout_action == "validate-rules":
            try:
                pack, digest = read_rule_pack(arguments.file, arguments.expected_sha256)
            except LayoutRejected as exc:
                raise InvalidInputError(
                    "Invalid layout rule pack", details={"reason": exc.reason}
                ) from None
            print(json.dumps({
                "status": "VALID_LOCAL_DOCUMENT",
                "schema": pack.schema_version,
                "provenance": pack.provenance,
                "sha256": digest,
                "execution_authorized": False,
                "drc": "NOT_RUN",
            }))
            return 0
        if arguments.layout_action == "schema":
            extra_schemas = OFFLINE_MODELS | V2_MODELS
            if arguments.action in extra_schemas:
                print(json.dumps(extra_schemas[arguments.action].model_json_schema()))
                return 0
            schemas = {name: model.model_json_schema() for name, model in REQUEST_MODELS.items()}
            print(json.dumps(schemas[arguments.action] if arguments.action else schemas))
            return 0
        settings_args: dict[str, Any] = {"runtime_mode": "operator"}
        if arguments.settings is not None:
            settings_args["runtime_settings_path"] = arguments.settings
        if arguments.context is not None:
            settings_args["runtime_context_id"] = arguments.context
        settings = BridgeConfig(**settings_args)
        payload = read_layout_request(arguments.request)
        if arguments.layout_action in V2_MODELS:
            result = asyncio.run(dispatch_v2(
                LazyLayoutV2(settings), arguments.layout_action, payload,
            ))
        else:
            result = asyncio.run(dispatch_layout(
                LazyLayoutService(settings), arguments.layout_action, payload,
            ))
    except BridgeError as exc:
        print(ErrorResponse(error=exc.to_envelope()).model_dump_json())
        return 1
    except (OSError, ValidationError):
        error = InvalidInputError("Invalid layout request or development configuration")
        print(ErrorResponse(error=error.to_envelope()).model_dump_json())
        return 1
    except Exception:
        internal = BridgeError("Layout operation failed; inspect retained state before retrying")
        print(ErrorResponse(error=internal.to_envelope()).model_dump_json())
        return 1
    print(result.model_dump_json())
    return 0
