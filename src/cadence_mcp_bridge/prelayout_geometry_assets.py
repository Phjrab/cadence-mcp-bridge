"""Build fixed operator-reviewed OCEAN shells for the registered geometry endpoint."""

from __future__ import annotations

import json
import re
from hashlib import sha256
from typing import Annotated

from pydantic import Field

from cadence_mcp_bridge.prelayout_geometry_executor import MultiGeometryScope
from cadence_mcp_bridge.prelayout_native import (
    PrelayoutNativePlan,
    PrelayoutNativeRegistration,
    PrelayoutOwnedBinding,
    _verified_plan,
)
from cadence_mcp_bridge.variable_contracts import BindingName, Digest, VariableModel

_COMMON = r"""
procedure(mosRequire(ok) unless(ok error("PRELAYOUT_GEOMETRY_CERTIFICATION")) ok)
procedure(mgByName(a b) alphalessp(car(a) car(b)))
procedure(mgInstance(cv name)
 let((rows)
  rows=setof(obj cv~>instances obj~>name==name)
  mosRequire(length(rows)==1) car(rows)))
procedure(mgOpen(lib cell view mode)
 let((cv)
  cv=dbOpenCellViewByType(lib cell view "" mode)
  mosRequire(and(cv cv~>mode==mode cv~>libName==lib cv~>cellName==cell cv~>viewName==view)) cv))
procedure(mgNet(obj) if(obj~>net then obj~>net~>name else nil))
procedure(mgProps(obj omitted)
 mosRequire(length(obj~>prop)<=128)
 sort(foreach(mapcar row setof(prop obj~>prop !member(prop~>name omitted))
   list(row~>name row~>valueType row~>value)) 'mgByName))
procedure(mgLinks(inst)
 sort(foreach(mapcar term inst~>instTerms list(term~>name mgNet(term))) 'mgByName))
procedure(mgShape(fig)
 list(fig~>objType fig~>layerName fig~>purpose fig~>bBox
      if(member(fig~>objType '("line" "path" "polygon")) then fig~>points else nil)
      if(fig~>objType=="label" then
       list(fig~>theLabel fig~>justify fig~>orient fig~>height) else nil)
      mgNet(fig) mgProps(fig nil)))
procedure(mgShapeKey(fig)
 sprintf(nil "%L" if(fig~>objType=="inst" then
   list(fig~>name fig~>xy fig~>orient) else mgShape(fig))))
procedure(mgFoot(cv masks)
 let((instances terminals figures nets)
  mosRequire(length(cv~>instances)<=128 && length(cv~>shapes)<=1024 && length(cv~>nets)<=512)
  instances=sort(foreach(mapcar inst cv~>instances
   list(inst~>name inst~>libName inst~>cellName inst~>viewName inst~>orient inst~>xy
        mgLinks(inst) mgProps(inst cadr(assoc(inst~>name masks))))) 'mgByName)
  terminals=sort(foreach(mapcar term cv~>terminals
   list(term~>name term~>direction mgNet(term) mgProps(term nil)
     sort(foreach(mapcar pin term~>pins
       sprintf(nil "%L" list(mgProps(pin nil)
          sort(foreach(mapcar fig pin~>figs mgShapeKey(fig)) 'alphalessp))))
       'alphalessp))) 'mgByName)
  figures=sort(foreach(mapcar fig cv~>shapes mgShapeKey(fig)) 'alphalessp)
  nets=sort(foreach(mapcar net cv~>nets list(net~>name mgProps(net nil))) 'mgByName)
  sprintf(nil "%L" list(instances terminals figures nets
    mgProps(cv '("connectivityLastUpdated" "lastSchematicExtraction" "schGeometryLastUpdated"))))))
procedure(mgMetadata(cv)
 let((conn stamp geom live)
  conn=dbFindProp(cv "connectivityLastUpdated")
  stamp=dbFindProp(cv "lastSchematicExtraction")
  geom=dbFindProp(cv "schGeometryLastUpdated")
  live=dbGetCellViewCounter(cv)
  mosRequire(and(dbIsConnCurrent(cv) conn stamp geom fixp(live)
    conn~>valueType=="int" conn~>value==live stamp~>valueType=="time"
    stringp(stamp~>value) geom~>valueType=="int" fixp(geom~>value) geom~>value<=live))
  list(live stamp~>value geom~>value)))
procedure(mgCapture(cv stage inventory masks)
 let((row inst existing cdf prop param p f footprint)
  mosRequire(length(setof(obj cv~>instances obj~>libName=="gpdk090"))==length(inventory))
  p=outfile(strcat("@GEOMETRY_PHASE@/" stage ".properties"))
  mosRequire(p)
  foreach(row inventory
   inst=mgInstance(cv cadr(row))
   mosRequire(and(inst~>libName=="gpdk090" inst~>cellName==nth(2 row)
     inst~>viewName=="symbol" equal(mgLinks(inst) nth(3 row))))
   cdf=cdfGetInstCDF(inst)
   mosRequire(cdf)
   foreach(key '("w" "fw" "l" "m" "fingers" "as" "ad" "ps" "pd" "nf" "model" "dfm")
    prop=dbFindProp(inst key)
    param=cdfFindParamByName(cdf key)
    fprintf(p "%s|%s|%L|%L|%L|%L|%L\n" car(row) key
      if(prop then prop~>valueType else nil) if(prop then prop~>value else nil)
      if(param then param~>type else nil) if(param then param~>units else nil)
      if(param then param~>value else nil))))
  fprintf(p "COMPLETE\n")
  mosRequire(close(p))
  footprint=mgFoot(cv masks)
  f=outfile(strcat("@GEOMETRY_PHASE@/" stage ".footprint"))
  mosRequire(f)
  fprintf(f "%s\n" footprint)
  mosRequire(close(f))
  footprint))
procedure(mgCheckBench(lib cell bench instance)
 let((tb symbol master)
  tb=mgOpen(lib bench "schematic" "r")
  symbol=mgOpen(lib cell "symbol" "r")
  master=mgInstance(tb instance)~>master
  mosRequire(and(eq(master symbol) dbIsConnCurrent(tb)))
  mosRequire(dbClose(tb))
  mosRequire(dbClose(symbol))))
"""

_EDIT = r"""
@GEOMETRY_EDIT_SOURCE@
procedure(mgEdit()
 let((cv pre post mark start)
  mgCheckBench(@LIB@ @CELL@ @BENCH@ @DUT@)
  cv=mgOpen(@LIB@ @CELL@ "schematic" "a")
  unwindProtect(
   progn(
    pre=mgMetadata(cv)
    mark=mgCapture(cv "baseline" @INVENTORY@ @MASKS@)
    start=getCurrentTime()
    mosRequire(mcpPrelayoutApplyOwned(cv))
    mosRequire(equal(schCheck(cv) list(0 0)))
    post=mgMetadata(cv)
    mosRequire(and(car(post)>=car(pre) compareTime(cadr(post) cadr(pre))>=0
      compareTime(cadr(post) start)>=0 compareTime(getCurrentTime() cadr(post))>=0))
    mosRequire(equal(mark mgFoot(cv @MASKS@)))
    mosRequire(dbSave(cv))
    mgMetadata(cv)
    mosRequire(equal(mark mgCapture(cv "saved" @INVENTORY@ @MASKS@)))
    mosRequire(dbClose(cv)) cv=nil
   )
   when(cv dbPurge(cv)))
  printf("PRELAYOUT_GEOMETRY|edit|@GEOMETRY_SCOPE@\n") drain(poport) t))
let((good)
 good=errset(mgEdit() t)
 if(and(good car(good)) then exit(0) else exit(2)))
"""

_REOPEN = r"""
procedure(mgReadOnly()
 let((cv)
  mgCheckBench(@LIB@ @CELL@ @BENCH@ @DUT@)
  cv=mgOpen(@LIB@ @CELL@ "schematic" "r")
  unwindProtect(
   progn(mgMetadata(cv) mgCapture(cv "reopened" @INVENTORY@ @MASKS@))
   dbClose(cv))
  printf("PRELAYOUT_GEOMETRY|reopen|@GEOMETRY_SCOPE@\n") drain(poport) t))
let((good)
 good=errset(mgReadOnly() t)
 unless(and(good car(good)) exit(2)))
@GEOMETRY_FIXED_HNL@
"""


def _token(value: str) -> str:
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,79}", value) is None:
        raise ValueError("invalid registered geometry cell or library name")
    return json.dumps(value)


def _list(items: list[str]) -> str:
    return f"list({' '.join(items)})" if items else "nil"


def geometry_phase_assets(
    registration: PrelayoutNativeRegistration,
    plan: PrelayoutNativePlan,
    binding: PrelayoutOwnedBinding,
    owned_bench_cell: str,
) -> dict[str, bytes]:
    """Return exact LF template assets. This performs no installation or execution."""
    _verified_plan(registration, plan)
    prefix = registration.devices[0].target.netlist_path.rpartition("/")[0]
    if (
        not prefix
        or owned_bench_cell == binding.owned_cell
        or binding.plan_sha256 != plan.plan_sha256
        or binding.owned_library == registration.devices[0].source_library
        or binding.owned_cell != registration.devices[0].source_cell
    ):
        raise ValueError("geometry v1 requires an independently owned separate DUT and bench")
    inventory = []
    for route in registration.devices:
        path = route.target.netlist_path
        name = path.rsplit("/", 1)[1]
        links = _list(
            [
                _list([json.dumps(terminal), json.dumps(net)])
                for terminal, net in sorted(
                    zip("DGSB", route.target.netlist_terminals, strict=True)
                )
            ]
        )
        inventory.append(
            _list(
                [json.dumps(path), _token(name), _token(route.target.instance.master_cell), links]
            )
        )
    masks = [
        _list(
            [
                _token(edit.target.netlist_path.rsplit("/", 1)[1]),
                _list(
                    [
                        json.dumps(key)
                        for key in sorted(set(edit.changed) | set(edit.allowed_derived))
                    ]
                ),
            ]
        )
        for edit in plan.edits
    ]
    substitutions = {
        "LIB": _token(binding.owned_library),
        "CELL": _token(binding.owned_cell),
        "BENCH": _token(owned_bench_cell),
        "DUT": _token(prefix),
        "INVENTORY": _list(inventory),
        "MASKS": _list(masks),
    }
    result = {}
    for name, body in (("edit.il", _EDIT), ("reopen.il", _REOPEN)):
        for key, value in substitutions.items():
            body = body.replace("@" + key + "@", value)
        result[name] = (_COMMON + body).encode("ascii")
    return result


class GeometryAdmissionProfile(VariableModel):
    """Exact, independently reviewed native custody for a new multi-target stage."""

    context_sha256: Digest
    resource_domain_sha256: Digest
    identity_manifest_sha256: Digest
    ledger_ref: str
    valid_until_unix: Annotated[int, Field(gt=0)]
    owned_library_path: str
    owned_bench_cell: BindingName
    owned_ade_path: str
    owned_symbol_sha256: Digest
    owned_ade_sha256: Digest
    copy_complete_sha256: Digest
    source_trees: Annotated[dict[str, Digest], Field(min_length=1, max_length=32)]
    source_dc_analysis_id: BindingName
    source_ac_analysis_id: BindingName
    retained_policy_sha256: Digest


def _wire(data: object) -> bytes:
    return json.dumps(
        data, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("ascii")


def prepare_geometry_approval_assets(
    scope: MultiGeometryScope,
    registration: PrelayoutNativeRegistration,
    plan: PrelayoutNativePlan,
    physical: GeometryAdmissionProfile,
) -> tuple[MultiGeometryScope, dict[str, bytes]]:
    """Render a local approval package for the independent OS operator to review.

    Content preparation does not install authority, attest an owned copy or start
    a process. The named copy receipt and completion must already originate from
    a separate approved native operation.
    """
    templates = geometry_phase_assets(registration, plan, scope.binding, physical.owned_bench_cell)
    data = scope.model_dump(mode="json", exclude={"approval_sha256"})
    paths = [physical.owned_library_path, physical.owned_ade_path, *physical.source_trees]
    if any(
        not re.fullmatch(r"/[A-Za-z0-9_./-]{1,479}", path)
        or any(component in ("", ".", "..") for component in path[1:].split("/"))
        for path in paths
    ):
        raise ValueError("approval requires canonical absolute physical paths")
    if (
        physical.owned_library_path.rsplit("/", 1)[-1] != scope.binding.owned_library
        or physical.source_dc_analysis_id == physical.source_ac_analysis_id
        or scope.registration_sha256
        != sha256(_wire(registration.model_dump(mode="json"))).hexdigest()
        or scope.binding.plan_sha256 != plan.plan_sha256
    ):
        raise ValueError("approval does not match the exact owned registration and analyses")
    grant = _wire(
        {
            **physical.model_dump(mode="json"),
            "schema_version": 1,
            "purpose": "PRELAYOUT_GEOMETRY_NEW_CANDIDATE_V1",
            "scope_basis_sha256": sha256(_wire(data)).hexdigest(),
            "devices": [item.target.netlist_path for item in registration.devices],
            "edit_template_sha256": sha256(templates["edit.il"]).hexdigest(),
            "reopen_template_sha256": sha256(templates["reopen.il"]).hexdigest(),
        }
    )
    return scope.model_copy(update={"approval_sha256": sha256(grant).hexdigest()}), {
        "approval.json": grant,
        **templates,
    }
