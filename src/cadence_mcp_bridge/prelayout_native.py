"""Plan and verify registered, owned multi-device sizing candidates."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from importlib.resources import files
from typing import Annotated, Literal, Protocol, Self

from pydantic import Field, model_validator

from cadence_mcp_bridge._mos_wlm_phase import VERIFY_WLM_CALLBACKS
from cadence_mcp_bridge.analysis_store import MAX_RECORDS, AnalysisStore
from cadence_mcp_bridge.errors import ConfigurationError, InvalidInputError
from cadence_mcp_bridge.mos_wlm_skill import render_mos_wlm_skill
from cadence_mcp_bridge.native_diagnostics import OperationId
from cadence_mcp_bridge.parameter_changes import ChangeBaseline
from cadence_mcp_bridge.prelayout_campaign import Mode, Stage, StageRequest, StageResult
from cadence_mcp_bridge.prelayout_search import Geometry, SearchDefinition, SearchProposal, _expand
from cadence_mcp_bridge.prelayout_search import candidate_id as search_candidate_id
from cadence_mcp_bridge.registered_mos_edit import (
    MosEditSnapshot,
    MosProperty,
    MosPropertyValue,
    NativeMosEditSave,
    RegisteredMosEditBinding,
)
from cadence_mcp_bridge.registered_mos_sizing import (
    MosSizingCount,
    MosSizingDimensions,
    MosSizingLength,
    MosSizingPlan,
    MosSizingValues,
    RegisteredMosSizingRoute,
    _check_input,
    _observed_dimensions,
    plan_registered_mos_sizing,
    verify_mos_sizing_save,
)
from cadence_mcp_bridge.registered_ota_mos_sizing import _project_ota_bench_order
from cadence_mcp_bridge.schematic_plan import RevisionBinding
from cadence_mcp_bridge.variable_contracts import (
    BindingName,
    Digest,
    VariableModel,
    canonical_digest,
)

Analysis = Literal["dc", "ac"]
Properties = dict[MosProperty, MosPropertyValue]
_ENTRY = b"procedure(mcpMosApplyWL(inst)\n"
_WLM_CALLBACK_SHA256 = "739fec5aeb23ff976f7a41b44d83fba30e11952f49ec634c450f6919eb68489b"


class PrelayoutNativeRegistration(VariableModel):
    """Pin all MOS observations in one source view, with a common tested bench."""

    baseline: ChangeBaseline
    source_footprint_sha256: Digest
    devices: Annotated[tuple[RegisteredMosSizingRoute, ...], Field(min_length=2, max_length=64)]
    dc_input_sha256: Digest
    ac_input_sha256: Digest
    discrete_points: dict[str, tuple[MosSizingDimensions, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def consistent_inventory(self) -> Self:
        first = self.devices[0]
        paths = {r.target.netlist_path for r in self.devices}
        prefix = first.target.netlist_path.rpartition("/")[0]
        if (
            len(paths) != len(self.devices)
            or self.dc_input_sha256 == self.ac_input_sha256
            or self.baseline.netlist_sha256 not in (self.dc_input_sha256, self.ac_input_sha256)
            or not self.discrete_points.keys() <= paths
        ):
            raise ValueError("device paths and original analysis inputs must be distinct")
        for route in self.devices:
            if (
                route.target.netlist_path.rpartition("/")[0] != prefix
                or route.baseline != self.baseline
                or (
                    route.source_library,
                    route.source_cell,
                    route.testbench_cell,
                    route.support.pdk_identity_sha256,
                    route.support.cadence_version,
                    route.support.adapter_sha256,
                    route.support.lifecycle,
                )
                != (
                    first.source_library,
                    first.source_cell,
                    first.testbench_cell,
                    first.support.pdk_identity_sha256,
                    first.support.cadence_version,
                    first.support.adapter_sha256,
                    "headless_wlm_v1",
                )
            ):
                raise ValueError("every target must use the same registered DUT, bench and runtime")
            points = self.discrete_points.get(route.target.netlist_path)
            if points is not None and (
                not 1 <= len(points) <= 256
                or len({_point(point) for point in points}) != len(points)
                or _point(_observed_dimensions(route.before, include_m=True))
                not in {_point(point) for point in points}
            ):
                raise ValueError(
                    "exact discrete points must include the retained physical baseline"
                )
        return self


def _point(dimensions: MosSizingDimensions) -> tuple[str, str, int | None]:
    return dimensions.w.in_nm().value, dimensions.l.in_nm().value, dimensions.m


def _geometry(point: Geometry) -> tuple[str, str, int]:
    if point.fingers != 1 or point.fw_nm != point.w_nm:
        raise ValueError("native W/L/m requires a single finger and equal total/finger widths")
    return str(point.w_nm), str(point.l_nm), point.m


class PrelayoutNativePlan(VariableModel):
    registration_sha256: Digest
    child: RevisionBinding
    edits: Annotated[tuple[MosSizingPlan, ...], Field(min_length=1, max_length=64)]

    @property
    def plan_sha256(self) -> str:
        return canonical_digest(self)


def plan_prelayout_native(
    registration: PrelayoutNativeRegistration,
    child: RevisionBinding,
    assignments: Mapping[str, MosSizingValues],
) -> PrelayoutNativePlan:
    """Compile one deterministic set of device changes for a single child revision."""
    if not assignments:
        raise ValueError("a candidate requires a changed registered target")
    routes = {route.target.netlist_path: route for route in registration.devices}
    if not assignments.keys() <= routes.keys():
        raise ValueError("candidate includes an unregistered MOS path")
    edits = []
    for path, values in sorted(assignments.items()):
        route = routes[path]
        points = registration.discrete_points.get(path)
        edit = plan_registered_mos_sizing(route, child, values)
        if points is not None:
            if _point(edit.expected) not in {_point(point) for point in points}:
                raise ValueError("candidate differs from the registered discrete geometry")
        else:
            for value, bounds in ((values.w, route.support.w), (values.l, route.support.l)):
                if value is not None and (
                    bounds is None
                    or bounds.minimum is None
                    or bounds.maximum is None
                    or bounds.grid_step is None
                ):
                    raise ValueError("sizing axes require a reviewed grid or exact observed points")
        edits.append(edit)
    return PrelayoutNativePlan(
        registration_sha256=canonical_digest(registration), child=child, edits=tuple(edits)
    )


def compile_search_candidate(
    registration: PrelayoutNativeRegistration,
    child: RevisionBinding,
    definition: SearchDefinition,
    proposal: SearchProposal,
) -> PrelayoutNativePlan:
    """Re-expand reviewed ratios and prove the search definition matches physical source."""
    by_name = {
        route.target.netlist_path.rsplit("/", 1)[-1]: route for route in registration.devices
    }
    if (
        definition.source_sha256 != registration.baseline.revision_sha256
        or definition.conditions_sha256 != registration.baseline.fixed_conditions_sha256
        or definition.devices.keys() != by_name.keys()
        or proposal.candidate_id != search_candidate_id(definition, proposal.values)
        or proposal.edits != _expand(definition, proposal.values)
    ):
        raise ValueError("search source or expanded proposal differs from the exact definition")
    changed = {edit.device: edit for edit in proposal.edits}
    assignments: dict[str, MosSizingValues] = {}
    for name, device in definition.devices.items():
        route = by_name[name]
        family = definition.families[device.family]
        support = route.support
        if (family.model, device.terminals, _geometry(device.before)) != (
            route.target.netlist_model,
            route.target.netlist_terminals,
            _point(_observed_dimensions(route.before, include_m=True)),
        ) or (family.lifecycle_sha256, family.constraints_sha256) != (
            support.adapter_sha256,
            support.cdf_constraints_sha256,
        ):
            raise ValueError("search model, terminals, lifecycle or source geometry differs")
        item = changed.get(name)
        if item is None:
            continue
        if family.observed and not {_geometry(point) for point in family.observed} <= {
            _point(point)
            for point in registration.discrete_points.get(route.target.netlist_path, ())
        }:
            raise ValueError("search discrete points lack the corresponding native registration")
        _geometry(item.after)
        multiplier: MosSizingCount | None = None
        if item.before.m != item.after.m:
            if item.after.m == 1:
                multiplier = 1
            elif item.after.m == 6:
                multiplier = 6
            else:
                raise ValueError("native W/L/m multiplier is outside the registered adapter")
        assignments[route.target.netlist_path] = MosSizingValues(
            w=MosSizingLength(value=str(item.after.w_nm), unit="nm")
            if item.before.w_nm != item.after.w_nm
            else None,
            l=MosSizingLength(value=str(item.after.l_nm), unit="nm")
            if item.before.l_nm != item.after.l_nm
            else None,
            m=multiplier,
        )
    return plan_prelayout_native(registration, child, assignments)


def _verified_plan(registration: PrelayoutNativeRegistration, plan: PrelayoutNativePlan) -> None:
    if len({edit.target.netlist_path for edit in plan.edits}) != len(plan.edits):
        raise ValueError("candidate contains a duplicate MOS target")
    inputs = {edit.target.netlist_path: edit.requested for edit in plan.edits}
    if plan != plan_prelayout_native(registration, plan.child, inputs):
        raise ValueError("plan differs from the exact registration and candidate")


def render_prelayout_native_edits(
    registration: PrelayoutNativeRegistration, plan: PrelayoutNativePlan
) -> bytes:
    """Return the fixed edit function for a separately guarded owned append view.

    The caller supplies the stock live-callback verifier and owns claim, source
    custody, save and detached reopen. This function never opens or saves a view.
    """
    _verified_plan(registration, plan)
    shared: bytes | None = None
    entries: list[bytes] = []
    calls = ["procedure(mcpPrelayoutApplyAll(cv)", " let((rows inst term links)"]
    for index, edit in enumerate(plan.edits):
        master: Literal["nmos1v", "pmos1v"] = (
            "nmos1v" if edit.target.netlist_model == "gpdk090_nmos1v" else "pmos1v"
        )
        adapter = render_mos_wlm_skill(
            master,
            length_nm=edit.expected.l.value if "l" in edit.changed else None,
            width_nm=edit.expected.w.value if "w" in edit.changed else None,
            multiplier=edit.expected.m if "m" in edit.changed else None,
        )
        prelude, marker, entry = adapter.partition(_ENTRY)
        if not marker or (shared is not None and shared != prelude):
            raise ValueError("unsupported W/L/m adapter program")
        shared = prelude
        name = edit.target.netlist_path.rsplit("/", 1)[-1]
        q = json.dumps
        function = f"mcpPrelayoutEdit{index}"
        entries.append(f"procedure({function}(inst)\n".encode("ascii") + entry)
        calls.extend(
            [
                f"  rows=setof(row cv~>instances row~>name=={q(name)})",
                '  unless(length(rows)==1 error("PRELAYOUT_TARGET_COUNT"))',
                "  inst=car(rows)",
                f'  unless(inst~>libName=="gpdk090" && inst~>cellName=={q(master)}'
                ' && inst~>viewName=="symbol" error("PRELAYOUT_MASTER"))',
                '  unless(length(inst~>instTerms)==4 error("PRELAYOUT_TERMINAL_COUNT"))',
            ]
        )
        for terminal, net in zip("DGSB", edit.target.netlist_terminals, strict=True):
            calls += [
                f"  links=setof(term inst~>instTerms term~>name=={q(terminal)})",
                f"  unless(length(links)==1 && car(links)~>net"
                f' && car(links)~>net~>name=={q(net)} error("PRELAYOUT_TERMINAL"))',
            ]
        calls += [
            f'  printf("PRELAYOUT_EDIT|{index}|BEGIN\\n") drain(poport)',
            f"  {function}(inst)",
            f'  printf("PRELAYOUT_EDIT|{index}|DONE\\n") drain(poport)',
        ]
    if shared is None:
        raise ValueError("missing candidate edit program")
    calls += ["  t))", ""]
    return shared + b"".join(entries) + "\n".join(calls).encode("ascii")


class PrelayoutOwnedBinding(VariableModel):
    """Identities from the admitted writer scope and separately verified copy."""

    operation_id: OperationId
    owned_copy_operation_id: OperationId
    plan_sha256: Digest
    scope_sha256: Digest
    owned_library: BindingName
    owned_cell: BindingName
    owned_view_tree_sha256: Digest
    owned_bench_tree_sha256: Digest
    source_preservation_sha256: Digest

    @model_validator(mode="after")
    def separate_operations(self) -> Self:
        if self.operation_id == self.owned_copy_operation_id:
            raise ValueError("copy and sizing edit require independent operation IDs")
        return self


class PrelayoutEditProgram(VariableModel):
    """Byte identity shared by the run-file staging and independent operator review."""

    operation_id: OperationId
    scope_sha256: Digest
    plan_sha256: Digest
    edit_source_sha256: Digest
    callback_source_sha256: Digest
    entrypoint: Literal["mcpPrelayoutApplyOwned"] = "mcpPrelayoutApplyOwned"


def prepare_prelayout_edit_program(
    registration: PrelayoutNativeRegistration,
    plan: PrelayoutNativePlan,
    binding: PrelayoutOwnedBinding,
    *,
    managed_root: str,
) -> tuple[PrelayoutEditProgram, bytes, bytes]:
    """Build source plus the fixed Python 2.6 callback verifier, with no execution.

    These bytes are fragments for an admitted worker. It must supply mosRequire,
    hold the native lock, verify this exact operation's copy/scope and own the
    separate save, reopen, diagnostics and terminal receipt.
    """
    _verified_plan(registration, plan)
    if (
        binding.plan_sha256 != plan.plan_sha256
        or binding.owned_library
        in (registration.devices[0].source_library, "gpdk090", "basic", "analogLib")
        or binding.owned_cell != registration.devices[0].source_cell
    ):
        raise ValueError("edit source is not bound to an independent owned view")
    callback = files("cadence_mcp_bridge").joinpath("_mos_wlm_callback.py").read_bytes()
    callback_sha = hashlib.sha256(callback).hexdigest()
    if callback_sha != _WLM_CALLBACK_SHA256:
        raise ValueError("the reviewed W/L/m callback asset has changed")
    op = binding.operation_id
    from cadence_mcp_bridge.operator_locations import vm_directory

    work = f"{vm_directory(managed_root)}/native-mcp-v1-jobs/{op}/{op}/work"
    programs: list[str] = []
    cases: list[str] = []
    for index, edit in enumerate(plan.edits):
        path = edit.target.netlist_path.rsplit("/", 1)[-1]
        name = f"mcpPrelayoutVerify{index}"
        substitutions = {
            "MASTER": edit.target.instance.master_cell,
            "TARGET": path,
            "AXES": " ".join(json.dumps(axis) for axis in edit.changed),
            "AXISTOKEN": "".join(edit.changed),
            "WORK": work,
        }
        source = VERIFY_WLM_CALLBACKS.replace("mcpMosVerifyCallbacks", name)
        for key, value in substitutions.items():
            source = source.replace(f"@{key}@", value)
        if re.search(r"@[A-Z]+@", source):
            raise ValueError("unexpanded native callback template field")
        programs.append(source)
        cases.append(f"  ((inst~>name=={json.dumps(path)}) {name}(inst rows))")
    dispatch = "\n".join(
        [
            "procedure(mcpMosVerifyCallbacks(inst rows) cond(",
            *cases,
            '  (t error("PRELAYOUT_UNREGISTERED_CALLBACK"))))',
            "",
        ]
    )
    call = (
        "procedure(mcpPrelayoutApplyOwned(cv)\n"
        f" unless(cv && cv~>libName=={json.dumps(binding.owned_library)}"
        f" && cv~>cellName=={json.dumps(binding.owned_cell)}"
        ' && cv~>viewName=="schematic" && cv~>mode=="a" error("PRELAYOUT_OWNED_VIEW"))\n'
        " mcpPrelayoutApplyAll(cv))\n"
    )
    edit_source = (
        ("".join(programs) + dispatch).encode("ascii")
        + render_prelayout_native_edits(registration, plan)
        + call.encode("ascii")
    )
    if len(edit_source) > 262144:
        raise ValueError("bounded multi-target edit source is too large")
    return (
        PrelayoutEditProgram(
            operation_id=op,
            scope_sha256=binding.scope_sha256,
            plan_sha256=plan.plan_sha256,
            edit_source_sha256=hashlib.sha256(edit_source).hexdigest(),
            callback_source_sha256=callback_sha,
        ),
        edit_source,
        callback,
    )


class PrelayoutObservation(VariableModel):
    operation_id: OperationId
    plan_sha256: Digest
    scope_sha256: Digest
    stage: Literal["baseline", "saved", "reopened"]
    revision_sha256: Digest
    testbench_revision_sha256: Digest
    footprint_sha256: Digest
    receipt_sha256: Digest
    source_preservation_sha256: Digest
    devices: dict[str, Properties]


def verify_prelayout_observations(
    registration: PrelayoutNativeRegistration,
    plan: PrelayoutNativePlan,
    binding: PrelayoutOwnedBinding,
    before: PrelayoutObservation,
    saved: PrelayoutObservation,
    reopened: PrelayoutObservation,
) -> None:
    """Verify exact saved/reopened snapshots from a single owned native edit."""
    verify_prelayout_save_only(registration, plan, binding, before, saved)
    if (
        reopened.stage != "reopened"
        or reopened.receipt_sha256 in (before.receipt_sha256, saved.receipt_sha256)
        or (reopened.operation_id, reopened.plan_sha256, reopened.scope_sha256)
        != (binding.operation_id, plan.plan_sha256, binding.scope_sha256)
        or reopened.source_preservation_sha256 != binding.source_preservation_sha256
        or reopened.footprint_sha256 != registration.source_footprint_sha256
        or reopened.testbench_revision_sha256 != saved.testbench_revision_sha256
        or saved.revision_sha256 != reopened.revision_sha256
        or saved.devices != reopened.devices
    ):
        raise ValueError("save/reopen identity or source custody differs from the owned candidate")


def verify_prelayout_save_only(
    registration: PrelayoutNativeRegistration,
    plan: PrelayoutNativePlan,
    binding: PrelayoutOwnedBinding,
    before: PrelayoutObservation,
    saved: PrelayoutObservation,
) -> None:
    """Reject an invalid native save before dispatching the independently owned reopen."""
    _verified_plan(registration, plan)
    common = (binding.operation_id, plan.plan_sha256, binding.scope_sha256)
    if (
        binding.plan_sha256 != plan.plan_sha256
        or binding.owned_library == registration.devices[0].source_library
        or binding.owned_cell != registration.devices[0].source_cell
        or (before.stage, saved.stage) != ("baseline", "saved")
        or before.receipt_sha256 == saved.receipt_sha256
        or any(
            (row.operation_id, row.plan_sha256, row.scope_sha256) != common
            or row.source_preservation_sha256 != binding.source_preservation_sha256
            or row.footprint_sha256 != registration.source_footprint_sha256
            for row in (before, saved)
        )
        or before.revision_sha256 != binding.owned_view_tree_sha256
        or saved.revision_sha256 in (before.revision_sha256, registration.baseline.revision_sha256)
    ):
        raise ValueError("save identity or source custody differs from the owned candidate")
    flat = registration.devices[0].testbench_cell == registration.devices[0].source_cell
    for observation in (before, saved):
        expected_bench = observation.revision_sha256 if flat else binding.owned_bench_tree_sha256
        if observation.testbench_revision_sha256 != expected_bench:
            raise ValueError("testbench changed across sizing stages")
    known = {route.target.netlist_path: route.before for route in registration.devices}
    if before.devices != known or saved.devices.keys() != known.keys():
        raise ValueError("candidate observations differ from the complete registered inventory")
    selected = {edit.target.netlist_path: edit for edit in plan.edits}
    for route in registration.devices:
        path = route.target.netlist_path
        edit = selected.get(path)
        if edit is None:
            if saved.devices[path] != route.before:
                raise ValueError(f"unselected MOS {path} changed")
            continue
        per_device_binding = RegisteredMosEditBinding(
            operation_id=binding.operation_id,
            owned_copy_operation_id=binding.owned_copy_operation_id,
            plan_sha256=edit.plan_sha256,
            route_sha256=edit.route_sha256,
            owned_library=binding.owned_library,
            owned_cell=binding.owned_cell,
            owned_before_view_tree_sha256=binding.owned_view_tree_sha256,
            owned_before_testbench_tree_sha256=binding.owned_bench_tree_sha256,
            source_preservation_sha256=binding.source_preservation_sha256,
            scope_sha256=binding.scope_sha256,
        )
        first, last = (
            MosEditSnapshot(
                stage=stage.stage,
                revision_sha256=stage.revision_sha256,
                testbench_revision_sha256=stage.testbench_revision_sha256,
                footprint_sha256=stage.footprint_sha256,
                receipt_sha256=stage.receipt_sha256,
                properties=stage.devices[path],
            )
            for stage in (before, saved)
        )
        verify_mos_sizing_save(
            edit,
            route,
            per_device_binding,
            NativeMosEditSave(
                operation_id=binding.operation_id,
                plan_sha256=edit.plan_sha256,
                scope_sha256=binding.scope_sha256,
                baseline=first,
                saved=last,
                source_preservation_sha256=binding.source_preservation_sha256,
            ),
        )


class PrelayoutNetlistReceipt(VariableModel):
    operation_id: OperationId
    plan_sha256: Digest
    scope_sha256: Digest
    analysis: Analysis
    reopened_receipt_sha256: Digest
    revision_sha256: Digest
    testbench_revision_sha256: Digest
    input_sha256: Digest
    receipt_sha256: Digest


def verify_prelayout_candidate(
    registration: PrelayoutNativeRegistration,
    plan: PrelayoutNativePlan,
    binding: PrelayoutOwnedBinding,
    before: PrelayoutObservation,
    saved: PrelayoutObservation,
    reopened: PrelayoutObservation,
    netlists: tuple[
        tuple[PrelayoutNetlistReceipt, bytes, bytes],
        tuple[PrelayoutNetlistReceipt, bytes, bytes],
    ],
) -> None:
    """Gate promotion on one saved revision, one detached reopen and both actual decks."""
    verify_prelayout_observations(registration, plan, binding, before, saved, reopened)
    if {item[0].analysis for item in netlists} != {"dc", "ac"} or len(
        {before.receipt_sha256, saved.receipt_sha256, reopened.receipt_sha256}
        | {item[0].receipt_sha256 for item in netlists}
    ) != 5:
        raise ValueError("candidate must have independent DC and AC netlist receipts")
    for receipt, original, actual in netlists:
        verify_prelayout_netlist(registration, reopened, receipt, original, actual)


def verify_prelayout_netlist(
    registration: PrelayoutNativeRegistration,
    reopened: PrelayoutObservation,
    receipt: PrelayoutNetlistReceipt,
    original: bytes,
    actual: bytes,
) -> None:
    """Validate one actual detached deck, including all device and bench statements."""
    expected_sha = (
        registration.dc_input_sha256 if receipt.analysis == "dc" else registration.ac_input_sha256
    )
    if (
        reopened.stage != "reopened"
        or (receipt.operation_id, receipt.plan_sha256, receipt.scope_sha256)
        != (reopened.operation_id, reopened.plan_sha256, reopened.scope_sha256)
        or (
            receipt.reopened_receipt_sha256,
            receipt.revision_sha256,
            receipt.testbench_revision_sha256,
        )
        != (reopened.receipt_sha256, reopened.revision_sha256, reopened.testbench_revision_sha256)
        or receipt.receipt_sha256 == reopened.receipt_sha256
        or hashlib.sha256(original).hexdigest() != expected_sha
        or hashlib.sha256(actual).hexdigest() != receipt.input_sha256
        or not 0 < len(original) <= 262144
        or not 0 < len(actual) <= 262144
        or reopened.devices.keys() != {item.target.netlist_path for item in registration.devices}
    ):
        raise ValueError("actual Netlist is not tied to the independent reopen and original input")
    fixed_original: list[str] | None = None
    fixed_actual: list[str] | None = None
    for route in registration.devices:
        path = route.target.netlist_path
        observed = reopened.devices[path]
        _observed_dimensions(observed, include_m=True)
        before_controls, before_lines, _ = _check_input(route.target, original, route.before)
        after_controls, after_lines, _ = _check_input(route.target, actual, observed)
        if (
            before_controls != after_controls
            or len(before_controls[2]) != 1
            or before_controls[2][0][0] != receipt.analysis
        ):
            raise ValueError("candidate changed the exact registered analysis or conditions")
        if fixed_original is None or fixed_actual is None:
            fixed_original, fixed_actual = before_lines, after_lines
        else:
            _mask_one_device(fixed_original, before_lines, path)
            _mask_one_device(fixed_actual, after_lines, path)
    assert fixed_original is not None and fixed_actual is not None
    if (
        registration.baseline.revision.design_id == "ota17-baseline"
        and len(registration.devices) == 17
        and registration.devices[0].source_cell == "self_cascode_ota_17mos"
        and registration.devices[0].testbench_cell == "self_cascode_ota_tb"
        and registration.devices[0].target.netlist_path.startswith("DUT/")
    ):
        fixed_original = _ota_bench_projection(fixed_original)
        fixed_actual = _ota_bench_projection(fixed_actual)
    if fixed_original != fixed_actual:
        raise ValueError("candidate changed fixed Netlist statements or hierarchy")


def _ota_bench_projection(statements: list[str]) -> list[str]:
    """Retain every statement; HNL can place the retargeted DUT last in the OTA bench."""
    end = "ends self_cascode_ota_17mos"
    if statements.count(end) != 1:
        raise ValueError("expected one registered OTA definition")
    position = statements.index(end)
    return statements[:position] + _project_ota_bench_order(statements[position:])


def _mask_one_device(projection: list[str], selected: list[str], path: str) -> None:
    """Merge the stock verifier's one-device statement normalization."""
    if len(projection) != len(selected):
        raise ValueError("Netlist statement inventory changed")
    name = path.rsplit("/", 1)[-1]
    matches = [
        index
        for index, (previous, current) in enumerate(zip(projection, selected, strict=True))
        if previous != current and re.match(r"^" + re.escape(name) + r" \(", current)
    ]
    if len(matches) != 1:
        raise ValueError("ambiguous registered Netlist device statement")
    index = matches[0]
    projection[index] = selected[index]


class PrelayoutStageEnrollment(VariableModel):
    """Local immutable index of exact requests covered by an operator scope."""

    operation_id: OperationId
    campaign_id: OperationId
    request_sha256: Digest
    phase: Stage
    scope_sha256: Digest
    runner_sha256: Digest
    plan_sha256: Digest


class PrelayoutNativeBackendIdentity(VariableModel):
    campaign_policy_sha256: Digest
    resource_domain_sha256: Digest
    operator_context_sha256: Digest


class PrelayoutNativeStageTransport(Protocol):
    """Installed provider. Apply must atomically claim once and retain outcomes."""

    def preflight(self, enrollment: PrelayoutStageEnrollment, request: StageRequest) -> bool: ...

    def lookup(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult | None:
        """Return None only on a durable, exact not-found lookup."""
        ...

    def submit_once(
        self, enrollment: PrelayoutStageEnrollment, request: StageRequest
    ) -> StageResult: ...


class PrelayoutNativeBackend:
    """Join checkpoint stage IDs to enrolled native bindings, never infer authority."""

    mode: Mode = "registered_native"

    def __init__(
        self,
        identity: PrelayoutNativeBackendIdentity,
        store: AnalysisStore,
        transport: PrelayoutNativeStageTransport,
        reviewed: Mapping[str, PrelayoutStageEnrollment] | None = None,
    ) -> None:
        self._store = store
        self._transport = transport
        self._reviewed = reviewed
        self.binding_sha256 = canonical_digest(identity)

    def enroll(self, request: StageRequest, enrollment: PrelayoutStageEnrollment) -> None:
        """Append an exact operator-provided scope outside campaign advancement."""
        self._check_enrollment(request, enrollment)
        with self._store.connection(create=True) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS prelayout_enrollments_v1 "
                "(operation_id TEXT PRIMARY KEY, backend TEXT NOT NULL, document TEXT NOT NULL)"
            )
            previous = db.execute(
                "SELECT backend, document FROM prelayout_enrollments_v1 WHERE operation_id=?",
                (enrollment.operation_id,),
            ).fetchone()
            if previous is not None:
                backend, document = previous
                if (
                    backend != self.binding_sha256
                    or PrelayoutStageEnrollment.model_validate_json(document) != enrollment
                ):
                    raise ValueError("native operation enrollment cannot be replaced")
                return
            if (
                db.execute("SELECT COUNT(*) FROM prelayout_enrollments_v1").fetchone()[0]
                >= MAX_RECORDS
            ):
                raise ConfigurationError("native stage enrollment journal is full")
            db.execute(
                "INSERT INTO prelayout_enrollments_v1 VALUES (?, ?, ?)",
                (enrollment.operation_id, self.binding_sha256, enrollment.model_dump_json()),
            )

    def _resolved(self, request: StageRequest) -> PrelayoutStageEnrollment | None:
        try:
            with self._store.connection(create=False, read_only=True) as db:
                if (
                    db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='prelayout_enrollments_v1'"
                    ).fetchone()
                    is None
                ):
                    return None
                row = db.execute(
                    "SELECT backend, document FROM prelayout_enrollments_v1 WHERE operation_id=?",
                    (request.operation_id,),
                ).fetchone()
        except InvalidInputError:
            return None
        if row is None:
            return None
        backend, document = row
        if backend != self.binding_sha256:
            raise ValueError("native operation is enrolled under a different campaign backend")
        record = PrelayoutStageEnrollment.model_validate_json(document)
        self._check_enrollment(request, record)
        return record

    @staticmethod
    def _check_enrollment(request: StageRequest, record: PrelayoutStageEnrollment) -> None:
        if (record.operation_id, record.campaign_id, record.phase, record.request_sha256) != (
            request.operation_id,
            request.campaign_id,
            request.phase,
            canonical_digest(request),
        ):
            raise ValueError("native operation ID is bound to different stage inputs")

    @staticmethod
    def _bound_result(request: StageRequest, result: StageResult) -> StageResult:
        result = StageResult.model_validate_json(result.model_dump_json())
        if (result.operation_id, result.request_sha256) != (
            request.operation_id,
            canonical_digest(request),
        ):
            raise ValueError("native response is not for the exact registered stage")
        return result

    @staticmethod
    def _unknown(request: StageRequest, reason: str) -> StageResult:
        return StageResult(
            operation_id=request.operation_id,
            request_sha256=canonical_digest(request),
            status="UNKNOWN",
            reason=reason,
        )

    def available(self, request: StageRequest) -> bool:
        enrollment = self._resolved(request)
        if self._reviewed is not None:
            record = self._reviewed.get(request.operation_id)
            if record is None:
                return False
            self._check_enrollment(request, record)
            if enrollment != record:
                self.enroll(request, record)
                enrollment = record
        return enrollment is not None and self._transport.preflight(enrollment, request)

    def lookup(self, request: StageRequest) -> StageResult:
        enrollment = self._resolved(request)
        if enrollment is None:
            return self._unknown(request, "native enrollment unavailable")
        current = self._transport.lookup(enrollment, request)
        if current is None:
            return self._unknown(request, "no durable terminal or claim for this exact operation")
        return self._bound_result(request, current)

    def submit(self, request: StageRequest) -> StageResult:
        enrollment = self._resolved(request)
        if enrollment is None:
            return self._unknown(request, "native enrollment unavailable")
        current = self._transport.lookup(enrollment, request)
        if current is not None:
            return self._bound_result(request, current)
        if not self._transport.preflight(enrollment, request):
            return self._unknown(request, "native authorization or resources unavailable")
        return self._bound_result(request, self._transport.submit_once(enrollment, request))
