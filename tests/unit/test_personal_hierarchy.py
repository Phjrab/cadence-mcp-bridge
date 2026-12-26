"""Synthetic fixtures for the local hierarchy contract."""

import hashlib
import unittest
from typing import TypedDict, Unpack

from pydantic import ValidationError

from cadence_mcp_bridge.layout_models import (
    LayerPurpose,
    LayoutBBox,
    LayoutPoint,
    LayoutTechnology,
    Orientation,
)
from cadence_mcp_bridge.layout_verification import (
    CheckKind,
    DrcMarker,
    DrcResult,
    DrcRuleResult,
    FixedCheckProfile,
    LayoutCheckRequest,
    LayoutReportContext,
    LvsResult,
    SchematicReference,
)
from cadence_mcp_bridge.personal_hierarchy import (
    MAX_DEPTH,
    CellDefinition,
    CellRef,
    CellRevision,
    ChildApproval,
    ChildPlacement,
    HierarchyImage,
    HierarchyPlan,
    HierarchyRejected,
    HierarchyTrust,
    Occurrence,
    Port,
    ReopenRecord,
    RequiredCheck,
    assemble_hierarchy,
    compare_reopened,
    verification_fingerprint,
)
from cadence_mcp_bridge.schematic_plan import RevisionBinding, TerminalConnection

type Catalog = tuple[CellRevision, ...]
type Approvals = tuple[ChildApproval, ...]


class AssemblyChanges(TypedDict, total=False):
    root: CellDefinition
    cells: Catalog
    approvals: Approvals
    trust: HierarchyTrust


class PlacementChanges(TypedDict, total=False):
    child: CellRef
    orientation: Orientation
    origin_dbu: LayoutPoint
    connections: tuple[TerminalConnection, ...]


class CheckChanges(TypedDict, total=False):
    drc_count: int
    lvs_match: bool
    required_count: int


def pin(label: str) -> str:
    return hashlib.sha256(label.encode("ascii")).hexdigest()


def phase(number: int) -> str:
    return f"00000000-0000-4000-8000-{number:012x}"


def box(x0: int, y0: int, x1: int, y1: int) -> LayoutBBox:
    return LayoutBBox(lower_left=LayoutPoint(x=x0, y=y0), upper_right=LayoutPoint(x=x1, y=y1))


def port(name: str, net: str, bounds: LayoutBBox) -> Port:
    return Port(port_id=name, net_id=net, bbox_dbu=bounds, layer="DemoMetal", purpose="pin")


def definition(
    name: str,
    bounds: LayoutBBox,
    ports: tuple[Port, ...],
    instances: tuple[ChildPlacement, ...] = (),
) -> CellDefinition:
    return CellDefinition(
        binding=RevisionBinding(
            workspace_id="synthetic-workspace",
            design_id=name,
            revision_id=f"{name}-revision",
            parent_revision_id=f"{name}-source",
            parent_revision_sha256=pin(f"{name}-parent"),
            source_baseline_sha256=pin(f"{name}-baseline"),
        ),
        layout_top=name,
        schematic=SchematicReference(
            revision_id=f"{name}-schematic",
            semantic_sha256=pin(f"{name}-schematic"),
            top=name,
        ),
        boundary=bounds,
        nets=tuple(sorted({item.net_id for item in ports})),
        ports=ports,
        instances=instances,
    )


def revision(cell: CellDefinition) -> CellRevision:
    ref = CellRef(binding=cell.binding, layout_sha256=pin(cell.layout_top + "-layout"))
    return CellRevision(reference=ref, definition=cell)


def place(
    name: str,
    reference: CellRef,
    x: int,
    y: int,
    orientation: Orientation,
    links: tuple[tuple[str, str], ...],
) -> ChildPlacement:
    return ChildPlacement(
        instance_id=name,
        child=reference,
        origin_dbu=LayoutPoint(x=x, y=y),
        orientation=orientation,
        connections=tuple(TerminalConnection(terminal_id=key, net_id=net) for key, net in links),
    )


def reopen_record(ref: CellRef, projection: str, number: int) -> ReopenRecord:
    return ReopenRecord(
        saved=ref,
        reopened=ref,
        save_operation_id=phase(number),
        reopen_operation_id=phase(number + 1),
        save_receipt_sha256=pin(f"save-{number}"),
        reopen_receipt_sha256=pin(f"reopen-{number}"),
        reopen_previous_receipt_sha256=pin(f"save-{number}"),
        projection_sha256=projection,
    )


def approval(
    row: CellRevision,
    number: int,
    *,
    projection: str | None = None,
    drc_count: int = 0,
    lvs_match: bool = True,
    required_count: int = 0,
    drc_options: str = "standard",
) -> ChildApproval:
    ref, cell = row.reference, row.definition

    def context(kind: CheckKind, operation_id: int) -> LayoutReportContext:
        options = drc_options if kind == "drc" else "standard"
        profile = FixedCheckProfile(
            kind=kind,
            engine="assura",
            tool_version="1.0",
            deck_id=f"synthetic-{kind}",
            deck_version="1.0",
            deck_sha256=pin(f"{kind}-deck"),
            options_id=options,
            options_sha256=pin(f"{kind}-{options}"),
            rule_pack_sha256=pin("synthetic-rules"),
            layout_top=cell.layout_top,
            dbu_per_um=10,
            schematic=cell.schematic if kind == "lvs" else None,
        )
        return LayoutReportContext(
            request=LayoutCheckRequest(
                operation_id=phase(operation_id),
                kind=kind,
                binding=ref.binding,
                expected_layout_sha256=ref.layout_sha256,
                expected_profile_sha256=profile.sha256,
            ),
            profile=profile,
            report_sha256=pin(f"report-{operation_id}"),
        )

    violations = tuple(
        DrcMarker(layer="DemoMetal", kind="point", coordinates_dbu=(LayoutPoint(x=0, y=0),))
        for _ in range(drc_count)
    )
    return ChildApproval(
        readback=reopen_record(ref, cell.sha256 if projection is None else projection, number),
        drc=DrcResult(
            context=context("drc", number + 2),
            total_violations=drc_count,
            rules=(
                DrcRuleResult(
                    rule_id="synthetic-rule", violation_count=drc_count, violations=violations
                ),
            ),
        ),
        lvs=LvsResult(
            context=context("lvs", number + 3),
            matches=lvs_match,
            mismatched_nets=() if lvs_match else ("DemoMismatch",),
            mismatched_devices=(),
        ),
        required=RequiredCheck(
            reference=ref,
            report_sha256=pin(f"required-{number}"),
            check_profile_sha256=pin("required-profile"),
            violations=required_count,
        ),
    )


def trusted(
    technology: LayoutTechnology, policy_approval: ChildApproval, approvals: Approvals
) -> HierarchyTrust:
    fingerprint = verification_fingerprint(
        technology,
        policy_approval.drc.context.profile,
        policy_approval.lvs.context.profile,
        policy_approval.required.check_profile_sha256,
    )
    return HierarchyTrust(
        technology=technology,
        verification_fingerprint_sha256=fingerprint,
        approved_child_sha256s=tuple(row.sha256 for row in approvals),
    )


def fixture() -> tuple[CellDefinition, Catalog, Approvals, LayoutTechnology]:
    leaf = revision(
        definition(
            "leaf",
            box(0, 0, 12, 8),
            (
                port("p", "leaf-p", box(0, 0, 2, 2)),
                port("n", "leaf-n", box(10, 6, 12, 8)),
            ),
        )
    )
    inner = place("leaf-use", leaf.reference, 16, 6, "MY", (("p", "module-p"), ("n", "module-n")))
    module = revision(
        definition(
            "module",
            box(0, 0, 24, 20),
            (
                port("out", "module-p", box(2, 0, 4, 2)),
                port("ret", "module-n", box(20, 18, 22, 20)),
            ),
            (inner,),
        )
    )
    module_use = place(
        "module-use", module.reference, 70, 20, "R90", (("out", "top-p"), ("ret", "top-n"))
    )
    direct = place("direct", leaf.reference, 12, 12, "R0", (("p", "top-p"), ("n", "top-n")))
    root = definition(
        "top",
        box(0, 0, 120, 100),
        (
            port("in", "top-p", box(0, 0, 4, 4)),
            port("ref", "top-n", box(116, 96, 120, 100)),
        ),
        (module_use, direct),
    )
    technology = LayoutTechnology(
        dbu_per_um=10,
        manufacturing_grid_dbu=2,
        allowed_layer_purposes=(LayerPurpose(layer="DemoMetal", purpose="pin"),),
        supported_orientations=("R0", "R90", "MY"),
        provenance="synthetic_fixture",
    )
    cells = (leaf, module)
    image = observed_module(cells, technology)
    approvals = (approval(leaf, 100), approval(module, 200, projection=image.sha256))
    return root, cells, approvals, technology


def observed_module(cells: Catalog, technology: LayoutTechnology) -> HierarchyImage:
    # The module was saved in its own coordinate system, before parent placement.
    leaf, module = cells
    row = Occurrence(
        path=("leaf-use",),
        placement=module.definition.instances[0],
        definition_sha256=leaf.definition.sha256,
        world_origin_dbu=LayoutPoint(x=16, y=6),
        world_orientation="MY",
        world_boundary=box(4, 6, 16, 14),
        world_ports=(
            port("p", "leaf-p", box(14, 6, 16, 8)),
            port("n", "leaf-n", box(4, 12, 6, 14)),
        ),
    )
    return HierarchyImage(
        root=module.definition,
        technology_sha256=technology.semantic_sha256,
        occurrences=(row,),
    )


def independently_observed(
    root: CellDefinition, cells: Catalog, technology: LayoutTechnology
) -> HierarchyImage:
    # A separate fixture enumerates the readback coordinates by hand.
    leaf, module = cells
    direct, module_use = root.instances
    inner = module.definition.instances[0]
    rows = (
        Occurrence(
            path=("module-use", "leaf-use"),
            placement=inner,
            definition_sha256=leaf.definition.sha256,
            world_origin_dbu=LayoutPoint(x=64, y=36),
            world_orientation="MYR90",
            world_boundary=box(56, 24, 64, 36),
            world_ports=(
                port("p", "leaf-p", box(62, 34, 64, 36)),
                port("n", "leaf-n", box(56, 24, 58, 26)),
            ),
        ),
        Occurrence(
            path=("direct",),
            placement=direct,
            definition_sha256=leaf.definition.sha256,
            world_origin_dbu=LayoutPoint(x=12, y=12),
            world_orientation="R0",
            world_boundary=box(12, 12, 24, 20),
            world_ports=(
                port("p", "leaf-p", box(12, 12, 14, 14)),
                port("n", "leaf-n", box(22, 18, 24, 20)),
            ),
        ),
        Occurrence(
            path=("module-use",),
            placement=module_use,
            definition_sha256=module.definition.sha256,
            world_origin_dbu=LayoutPoint(x=70, y=20),
            world_orientation="R90",
            world_boundary=box(50, 20, 70, 44),
            world_ports=(
                port("out", "module-p", box(68, 22, 70, 24)),
                port("ret", "module-n", box(50, 40, 52, 42)),
            ),
        ),
    )
    return HierarchyImage(root=root, technology_sha256=technology.semantic_sha256, occurrences=rows)


class PersonalHierarchyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root, self.cells, self.approvals, self.technology = fixture()
        self.trust = trusted(self.technology, self.approvals[0], self.approvals)

    def assemble(
        self,
        *,
        root: CellDefinition | None = None,
        cells: Catalog | None = None,
        approvals: Approvals | None = None,
        trust: HierarchyTrust | None = None,
    ) -> HierarchyPlan:
        return assemble_hierarchy(
            self.root if root is None else root,
            self.cells if cells is None else cells,
            self.approvals if approvals is None else approvals,
            trust=self.trust if trust is None else trust,
        )

    def assert_rejected(self, reason: str, **kwargs: Unpack[AssemblyChanges]) -> None:
        with self.assertRaises(HierarchyRejected) as caught:
            self.assemble(**kwargs)
        self.assertEqual(caught.exception.reason, reason)

    def modify_root(self, index: int, **updates: Unpack[PlacementChanges]) -> CellDefinition:
        rows = list(self.root.instances)
        rows[index] = rows[index].model_copy(update=updates)
        return self.root.model_copy(update={"instances": tuple(rows)})

    def test_independent_world_projection_and_exact_reopen(self) -> None:
        plan = self.assemble()
        observed = independently_observed(self.root, self.cells, self.technology)
        self.assertEqual(plan.image, observed)
        self.assertEqual(
            plan.child_approval_sha256s, tuple(sorted(row.sha256 for row in self.approvals))
        )
        self.assertEqual(
            plan.sha256,
            self.assemble(cells=self.cells[::-1], approvals=self.approvals[::-1]).sha256,
        )
        self.assertEqual(
            plan.verification_fingerprint_sha256, self.trust.verification_fingerprint_sha256
        )
        record = reopen_record(revision(observed.root).reference, observed.sha256, 300)
        result = compare_reopened(
            plan,
            observed,
            record,
            trusted_plan_sha256=plan.sha256,
            trusted_readback_sha256=record.sha256,
        )
        self.assertEqual(result.revision, record.reopened)
        self.assertEqual(result.plan_sha256, plan.sha256)
        self.assertEqual(result.image_sha256, observed.sha256)

    def test_reopened_module_becomes_approved_child_without_rewriting_the_receipt(self) -> None:
        leaf, module = self.cells
        observed = observed_module(self.cells, self.technology)
        plan = self.assemble(root=module.definition, cells=(leaf,), approvals=self.approvals[:1])
        record = self.approvals[1].readback
        result = compare_reopened(
            plan,
            observed,
            record,
            trusted_plan_sha256=plan.sha256,
            trusted_readback_sha256=record.sha256,
        )
        self.assertEqual(result.revision, module.reference)
        self.assertEqual(result.readback_record_sha256, record.sha256)
        top = self.assemble()
        self.assertIn(self.approvals[1].sha256, top.child_approval_sha256s)
        self.assertEqual(top.image, independently_observed(self.root, self.cells, self.technology))

    def test_module_projection_binds_technology_and_every_local_occurrence(self) -> None:
        leaf, module = self.approvals
        image = observed_module(self.cells, self.technology)
        row = image.occurrences[0]
        moved = row.model_copy(update={"world_origin_dbu": LayoutPoint(x=14, y=6)})
        for projection in (
            image.root.sha256,
            image.model_copy(update={"technology_sha256": pin("wrong-technology")}).sha256,
            image.model_copy(update={"occurrences": ()}).sha256,
            image.model_copy(update={"occurrences": (moved,)}).sha256,
            independently_observed(self.root, self.cells, self.technology).sha256,
        ):
            with self.subTest(projection=projection):
                stale = module.readback.model_copy(update={"projection_sha256": projection})
                rows = (leaf, module.model_copy(update={"readback": stale}))
                self.assert_rejected(
                    "child_readback_mismatch",
                    approvals=rows,
                    trust=trusted(self.technology, leaf, rows),
                )

    def test_reapproved_descendant_cannot_change_an_existing_module_projection(self) -> None:
        leaf, module = self.cells
        moved = leaf.definition.ports[0].model_copy(update={"bbox_dbu": box(8, 6, 10, 8)})
        changed = leaf.definition.model_copy(update={"ports": (moved, leaf.definition.ports[1])})
        updated = leaf.model_copy(update={"definition": changed})
        rows = (approval(updated, 400), self.approvals[1])
        self.assert_rejected(
            "child_readback_mismatch",
            cells=(updated, module),
            approvals=rows,
            trust=trusted(self.technology, rows[0], rows),
        )

    def test_promoted_tree_requires_grandchildren_and_unique_layout_identity(self) -> None:
        top = revision(self.root)
        observed = independently_observed(self.root, self.cells, self.technology)
        missing = observed.model_copy(update={"occurrences": observed.occurrences[:-1]})
        alias = top.reference.model_copy(
            update={"layout_sha256": self.cells[0].reference.layout_sha256}
        )
        for row, image, valid in (
            (top, observed, True),
            (top, missing, False),
            (top.model_copy(update={"reference": alias}), observed, False),
        ):
            with self.subTest(reference=row.reference, projection=image.sha256):
                use = place(
                    "outer", row.reference, 120, 0, "MY", (("in", "top-p"), ("ref", "top-n"))
                )
                panel = definition("panel", self.root.boundary, self.root.ports, (use,))
                rows = (*self.approvals, approval(row, 300, projection=image.sha256))
                inputs = AssemblyChanges(
                    root=panel,
                    cells=(*self.cells, row),
                    approvals=rows,
                    trust=trusted(self.technology, rows[0], rows),
                )
                if valid:
                    self.assertEqual(len(self.assemble(**inputs).image.occurrences), 4)
                else:
                    self.assert_rejected("child_readback_mismatch", **inputs)

    def test_missing_and_untrusted_and_duplicate_child_approvals_fail_closed(self) -> None:
        self.assert_rejected("missing_child_approval", approvals=self.approvals[:1])
        untrusted = self.trust.model_copy(update={"approved_child_sha256s": ()})
        self.assert_rejected("untrusted_child_approval", trust=untrusted)
        self.assert_rejected(
            "duplicate_child_approval", approvals=(*self.approvals, self.approvals[0])
        )
        extra = approval(revision(definition("extra", box(0, 0, 8, 8), ())), 500)
        self.assert_rejected("unreferenced_child_approval", approvals=(*self.approvals, extra))

    def test_bad_child_readback_rejected_even_if_record_trust_is_present(self) -> None:
        original = self.approvals[0]
        wrong = original.model_copy(
            update={
                "readback": original.readback.model_copy(
                    update={
                        "projection_sha256": pin("stale-definition"),
                    }
                )
            }
        )
        rows = (wrong, self.approvals[1])
        self.assert_rejected(
            "child_readback_mismatch",
            approvals=rows,
            trust=trusted(self.technology, original, rows),
        )
        same_receipt = original.readback.model_copy(
            update={
                "reopen_receipt_sha256": original.readback.save_receipt_sha256,
            }
        )
        with self.assertRaisesRegex(ValidationError, "distinct save and reopen receipts"):
            self.assemble(
                approvals=(
                    original.model_copy(update={"readback": same_receipt}),
                    self.approvals[1],
                )
            )
        wrong_edge = original.readback.model_copy(
            update={"reopen_previous_receipt_sha256": pin("other-save")}
        )
        with self.assertRaisesRegex(ValidationError, "reopen predecessor"):
            self.assemble(
                approvals=(original.model_copy(update={"readback": wrong_edge}), self.approvals[1])
            )

    def test_independent_reopen_can_share_operation_id_with_save(self) -> None:
        plan = self.assemble()
        observed = independently_observed(self.root, self.cells, self.technology)
        record = reopen_record(revision(observed.root).reference, observed.sha256, 300)
        record = record.model_copy(update={"reopen_operation_id": record.save_operation_id})
        result = compare_reopened(
            plan,
            observed,
            record,
            trusted_plan_sha256=plan.sha256,
            trusted_readback_sha256=record.sha256,
        )
        self.assertEqual(result.revision, record.reopened)

    def test_clean_drc_matching_lvs_and_required_checks_are_all_required(self) -> None:
        bad: tuple[CheckChanges, ...] = (
            {"drc_count": 1},
            {"lvs_match": False},
            {"required_count": 1},
        )
        for index, child in enumerate(self.cells):
            for update in bad:
                with self.subTest(index=index, update=update):
                    approvals = list(self.approvals)
                    approvals[index] = approval(
                        child, 400, projection=approvals[index].readback.projection_sha256, **update
                    )
                    rows = tuple(approvals)
                    self.assert_rejected(
                        "child_verification_failed",
                        approvals=rows,
                        trust=trusted(self.technology, self.approvals[0], rows),
                    )

    def test_revalidation_detects_forged_zero_and_mismatch_summaries(self) -> None:
        failed = approval(self.cells[0], 400, drc_count=1, lvs_match=False)
        original, module = self.approvals
        for obj in (
            original.model_copy(
                update={"drc": failed.drc.model_copy(update={"total_violations": 0})}
            ),
            original.model_copy(update={"lvs": failed.lvs.model_copy(update={"matches": True})}),
            original.model_copy(
                update={"required": original.required.model_copy(update={"violations": False})}
            ),
        ):
            with self.subTest(obj=obj), self.assertRaises(ValidationError):
                self.assemble(approvals=(obj, module))

    def test_unrecognized_nested_evidence_cannot_be_dropped_by_serialization(self) -> None:
        leaf, module = self.approvals
        changed = leaf.drc.model_copy(update={"waivers": ("extra",)})
        tampered = leaf.model_copy(update={"drc": changed})
        with self.assertRaisesRegex(ValidationError, "waivers"):
            self.assemble(approvals=(tampered, module))
        for version in (True, 1.0):
            with (
                self.subTest(version=version),
                self.assertRaisesRegex(ValueError, "schema version"),
            ):
                self.assemble(root=self.root.model_copy(update={"schema_version": version}))

    def test_cross_revision_check_identity_is_not_repaired_by_trusting_a_digest(self) -> None:
        leaf, module = self.approvals
        context = module.lvs.context
        donor = leaf.required.reference
        for changes in (
            {"binding": donor.binding},
            {"expected_layout_sha256": donor.layout_sha256},
        ):
            with self.subTest(changes=changes):
                altered = context.model_copy(
                    update={"request": context.request.model_copy(update=changes)}
                )
                wrong = module.model_copy(
                    update={"lvs": module.lvs.model_copy(update={"context": altered})}
                )
                rows = (leaf, wrong)
                self.assert_rejected(
                    "child_report_revision_mismatch",
                    approvals=rows,
                    trust=trusted(self.technology, leaf, rows),
                )
        rows = (leaf, module.model_copy(update={"required": leaf.required}))
        self.assert_rejected(
            "child_report_revision_mismatch",
            approvals=rows,
            trust=trusted(self.technology, leaf, rows),
        )

    def test_child_profile_must_match_the_original_policy_in_full(self) -> None:
        leaf, module = self.approvals
        context = module.lvs.context
        for field, value in (
            ("deck_sha256", pin("substituted-deck")),
            ("options_sha256", pin("substituted-options")),
            ("rule_pack_sha256", pin("substituted-pack")),
            ("dbu_per_um", self.technology.dbu_per_um + 1),
            ("tool_version", "2.0"),
        ):
            with self.subTest(field=field):
                profile = context.profile.model_copy(update={field: value})
                request = context.request.model_copy(
                    update={"expected_profile_sha256": profile.sha256}
                )
                altered = context.model_copy(update={"request": request, "profile": profile})
                lvs = module.lvs.model_copy(update={"context": altered})
                rows = (leaf, module.model_copy(update={"lvs": lvs}))
                self.assert_rejected(
                    "child_verification_fingerprint_mismatch",
                    approvals=rows,
                    trust=trusted(self.technology, leaf, rows),
                )
        required = module.required.model_copy(update={"check_profile_sha256": pin("other-profile")})
        rows = (leaf, module.model_copy(update={"required": required}))
        self.assert_rejected(
            "child_verification_fingerprint_mismatch",
            approvals=rows,
            trust=trusted(self.technology, leaf, rows),
        )

    def test_execution_ids_receipts_and_reports_are_exclusive_per_revision_and_stage(self) -> None:
        leaf, module = self.approvals
        context = module.drc.context
        for value in (
            leaf.drc.context.request.operation_id,
            module.readback.save_operation_id,
            leaf.readback.reopen_operation_id,
        ):
            with self.subTest(operation=value):
                request = context.request.model_copy(update={"operation_id": value})
                wrong = module.drc.model_copy(
                    update={"context": context.model_copy(update={"request": request})}
                )
                rows = (leaf, module.model_copy(update={"drc": wrong}))
                self.assert_rejected(
                    "child_checks_not_independent",
                    approvals=rows,
                    trust=trusted(self.technology, leaf, rows),
                )
        for value in (
            module.lvs.context.report_sha256,
            leaf.drc.context.report_sha256,
            module.readback.reopen_receipt_sha256,
            leaf.required.report_sha256,
        ):
            with self.subTest(report=value):
                required = module.required.model_copy(update={"report_sha256": value})
                rows = (leaf, module.model_copy(update={"required": required}))
                self.assert_rejected(
                    "child_checks_not_independent",
                    approvals=rows,
                    trust=trusted(self.technology, leaf, rows),
                )
        readback = module.readback.model_copy(
            update={"reopen_receipt_sha256": leaf.readback.reopen_receipt_sha256}
        )
        rows = (leaf, module.model_copy(update={"readback": readback}))
        self.assert_rejected(
            "child_checks_not_independent",
            approvals=rows,
            trust=trusted(self.technology, leaf, rows),
        )

    def test_fingerprint_is_shared_but_lvs_schematic_and_report_revision_are_exact(self) -> None:
        wrong = approval(
            self.cells[1],
            400,
            drc_options="different",
            projection=self.approvals[1].readback.projection_sha256,
        )
        rows = (self.approvals[0], wrong)
        self.assert_rejected(
            "child_verification_fingerprint_mismatch",
            approvals=rows,
            trust=trusted(self.technology, self.approvals[0], rows),
        )
        original = self.approvals[0]
        wrong_context = original.drc.context.model_copy(
            update={
                "request": original.drc.context.request.model_copy(
                    update={"expected_layout_sha256": pin("different-layout")},
                )
            }
        )
        wrong = original.model_copy(
            update={"drc": original.drc.model_copy(update={"context": wrong_context})}
        )
        rows = (wrong, self.approvals[1])
        self.assert_rejected(
            "child_report_revision_mismatch",
            approvals=rows,
            trust=trusted(self.technology, original, rows),
        )
        old_context = original.lvs.context
        profile = old_context.profile.model_copy(
            update={"schematic": self.cells[1].definition.schematic}
        )
        wrong_context = old_context.model_copy(
            update={
                "profile": profile,
                "request": old_context.request.model_copy(
                    update={"expected_profile_sha256": profile.sha256}
                ),
            }
        )
        wrong = original.model_copy(
            update={"lvs": original.lvs.model_copy(update={"context": wrong_context})}
        )
        rows = (wrong, self.approvals[1])
        self.assert_rejected(
            "child_report_revision_mismatch",
            approvals=rows,
            trust=trusted(self.technology, original, rows),
        )

    def test_drc_and_lvs_must_be_independent(self) -> None:
        original = self.approvals[0]
        context = original.lvs.context
        same_id = context.request.model_copy(
            update={"operation_id": original.drc.context.request.operation_id}
        )
        same_context = context.model_copy(update={"request": same_id})
        wrong = original.model_copy(
            update={"lvs": original.lvs.model_copy(update={"context": same_context})}
        )
        rows = (wrong, self.approvals[1])
        self.assert_rejected(
            "child_checks_not_independent",
            approvals=rows,
            trust=trusted(self.technology, original, rows),
        )

    def test_missing_duplicate_cycle_and_lookalike_child_reference(self) -> None:
        self.assert_rejected("missing_child_revision", cells=self.cells[:1])
        self.assert_rejected("duplicate_revision", cells=(*self.cells, self.cells[0]))
        changed = self.cells[0].reference.model_copy(update={"layout_sha256": pin("lookalike")})
        self.assert_rejected("child_reference_mismatch", root=self.modify_root(0, child=changed))
        module = self.cells[1]
        inner = module.definition.instances[0].model_copy(update={"child": module.reference})
        loop = module.definition.model_copy(update={"instances": (inner,)})
        self.assert_rejected(
            "cyclic_reference",
            cells=(self.cells[0], module.model_copy(update={"definition": loop})),
        )
        extra = revision(definition("extra", box(0, 0, 8, 8), ()))
        self.assert_rejected("unreferenced_child_revision", cells=(*self.cells, extra))

    def test_duplicate_instance_and_port_names_fail_strict_validation(self) -> None:
        with self.assertRaisesRegex(ValidationError, "duplicate instance"):
            self.assemble(
                root=self.root.model_copy(
                    update={"instances": (*self.root.instances, self.root.instances[0])}
                )
            )
        with self.assertRaisesRegex(ValidationError, "duplicate port"):
            self.assemble(
                root=self.root.model_copy(update={"ports": (*self.root.ports, self.root.ports[0])})
            )
        with self.assertRaises(ValidationError):
            CellDefinition.model_validate({**self.root.model_dump(), "command": "exec"})

    def test_exact_connection_coverage_and_declared_parent_net(self) -> None:
        links = self.root.instances[0].connections
        self.assert_rejected(
            "parent_connection_mismatch", root=self.modify_root(0, connections=links[:1])
        )
        wrong = links[0].model_copy(update={"net_id": "undeclared"})
        self.assert_rejected(
            "parent_connection_mismatch", root=self.modify_root(0, connections=(wrong, links[1]))
        )
        with self.assertRaisesRegex(ValidationError, "duplicate instance terminal"):
            self.assemble(root=self.modify_root(0, connections=(*links, links[0])))
        unused = self.root.model_copy(update={"nets": (*self.root.nets, "unused")})
        self.assert_rejected("unconnected_parent_net", root=unused)

    def test_two_names_on_one_child_net_cannot_split_upstairs(self) -> None:
        leaf, module = self.cells
        merged_n = leaf.definition.ports[0].model_copy(update={"net_id": "leaf-p"})
        cell = leaf.definition.model_copy(
            update={"ports": (merged_n, leaf.definition.ports[1]), "nets": ("leaf-p",)}
        )
        updated = leaf.model_copy(update={"definition": cell})
        rows = (approval(updated, 400), self.approvals[1])
        self.assert_rejected(
            "child_net_split",
            cells=(updated, module),
            approvals=rows,
            trust=trusted(self.technology, rows[0], rows),
        )

    def test_ports_geometry_sibling_overlap_and_grid(self) -> None:
        overlapping = self.modify_root(0, origin_dbu=LayoutPoint(x=50, y=20))
        self.assert_rejected("sibling_overlap", root=overlapping)
        touching = self.modify_root(0, origin_dbu=LayoutPoint(x=38, y=20))
        self.assertEqual(len(self.assemble(root=touching).image.occurrences), 3)
        outside = self.modify_root(0, origin_dbu=LayoutPoint(x=118, y=20))
        self.assert_rejected("child_outside_parent", root=outside)
        self.assert_rejected(
            "off_grid", root=self.modify_root(0, origin_dbu=LayoutPoint(x=13, y=20))
        )
        self.assert_rejected(
            "unsupported_orientation", root=self.modify_root(0, orientation="R180")
        )
        second = self.root.ports[1].model_copy(update={"bbox_dbu": box(2, 2, 6, 6)})
        self.assert_rejected(
            "port_overlap",
            root=self.root.model_copy(update={"ports": (self.root.ports[0], second)}),
        )
        second = second.model_copy(update={"bbox_dbu": box(120, 0, 124, 4)})
        self.assert_rejected(
            "invalid_port_geometry",
            root=self.root.model_copy(update={"ports": (self.root.ports[0], second)}),
        )

    def test_local_and_ancestor_contacts_include_edges_and_corners(self) -> None:
        first, second = self.root.ports
        for footprint in (
            box(2, 2, 6, 6),
            box(4, 0, 6, 2),
            box(4, 4, 6, 6),
            box(10, 12, 12, 14),
            box(10, 10, 12, 12),
            box(60, 34, 62, 36),
            box(60, 32, 62, 34),
        ):
            with self.subTest(footprint=footprint):
                moved = second.model_copy(update={"bbox_dbu": footprint})
                root = self.root.model_copy(update={"ports": (first, moved)})
                self.assert_rejected("port_overlap", root=root)
                tied = moved.model_copy(update={"net_id": first.net_id})
                self.assemble(root=self.root.model_copy(update={"ports": (first, tied)}))

    def test_sibling_contacts_use_resolved_nets_and_allow_abutting_cells(self) -> None:
        def neighbor(y: int, net: str) -> CellDefinition:
            row = place("next", self.cells[0].reference, 24, y, "R0", (("p", net), ("n", "top-n")))
            return self.root.model_copy(update={"instances": (*self.root.instances, row)})

        for y in (18, 20):
            with self.subTest(y=y):
                self.assert_rejected("port_overlap", root=neighbor(y, "top-p"))
                self.assemble(root=neighbor(y, "top-n"))
        self.assemble(root=neighbor(14, "top-p"))

    def test_adjacent_subtrees_do_not_share_unexposed_nets_by_name(self) -> None:
        bounds = box(0, 0, 4, 4)
        tile = revision(definition("tile", bounds, (port("pad", "inner", box(0, 0, 2, 2)),)))
        use = place("use", tile.reference, 0, 0, "R0", (("pad", "hidden"),))
        shell = revision(
            definition("shell", bounds, (), (use,)).model_copy(update={"nets": ("hidden",)})
        )
        left = place("left", shell.reference, 4, 0, "MY", ())
        right = place("right", shell.reference, 4, 0, "R0", ())
        root = definition("panel", box(0, 0, 8, 4), (), (left, right))
        tile_row = approval(tile, 600)
        image = HierarchyImage(
            root=shell.definition,
            technology_sha256=self.technology.semantic_sha256,
            occurrences=(
                Occurrence(
                    path=("use",),
                    placement=use,
                    definition_sha256=tile.definition.sha256,
                    world_origin_dbu=use.origin_dbu,
                    world_orientation="R0",
                    world_boundary=bounds,
                    world_ports=tile.definition.ports,
                ),
            ),
        )
        rows = (tile_row, approval(shell, 610, projection=image.sha256))
        self.assert_rejected(
            "port_overlap",
            root=root,
            cells=(tile, shell),
            approvals=rows,
            trust=trusted(self.technology, tile_row, rows),
        )

    def test_contacts_on_separate_layers_are_allowed(self) -> None:
        first, second = self.root.ports
        separate = LayerPurpose(layer="OtherFoil", purpose="pin")
        tech = self.technology.model_copy(
            update={"allowed_layer_purposes": (*self.technology.allowed_layer_purposes, separate)}
        )
        image = observed_module(self.cells, tech)
        rows = (self.approvals[0], approval(self.cells[1], 200, projection=image.sha256))
        for footprint in (first.bbox_dbu, box(12, 12, 14, 14), box(10, 12, 12, 14)):
            with self.subTest(footprint=footprint):
                moved = second.model_copy(update={"layer": separate.layer, "bbox_dbu": footprint})
                self.assemble(
                    root=self.root.model_copy(update={"ports": (first, moved)}),
                    approvals=rows,
                    trust=trusted(tech, rows[0], rows),
                )

    def test_nested_overlays_resolve_exposed_nets_through_rotated_and_mirrored_cells(self) -> None:
        direct, other = self.root.ports
        for footprint in (box(12, 12, 14, 14), box(62, 34, 64, 36)):
            with self.subTest(footprint=footprint):
                good = direct.model_copy(update={"bbox_dbu": footprint})
                root = self.root.model_copy(update={"ports": (good, other)})
                self.assertEqual(len(self.assemble(root=root).image.occurrences), 3)
                bad = good.model_copy(update={"net_id": other.net_id})
                self.assert_rejected(
                    "port_overlap", root=self.root.model_copy(update={"ports": (bad, other)})
                )

    def test_extra_purpose_does_not_hide_coincident_ports_on_one_layer(self) -> None:
        first, second = self.root.ports
        drawing = LayerPurpose(layer=first.layer, purpose="drawing")
        tech = self.technology.model_copy(
            update={
                "allowed_layer_purposes": (*self.technology.allowed_layer_purposes, drawing),
            }
        )
        changed = second.model_copy(update={"bbox_dbu": first.bbox_dbu, "purpose": drawing.purpose})
        image = observed_module(self.cells, tech)
        rows = (self.approvals[0], approval(self.cells[1], 200, projection=image.sha256))
        self.assert_rejected(
            "port_overlap",
            root=self.root.model_copy(update={"ports": (first, changed)}),
            approvals=rows,
            trust=trusted(tech, rows[0], rows),
        )

    def test_catalog_workspace_and_cycle_back_to_root(self) -> None:
        changed = self.root.binding.model_copy(update={"workspace_id": "another-workspace"})
        self.assert_rejected(
            "workspace_mismatch", root=self.root.model_copy(update={"binding": changed})
        )
        leaf, module = self.cells
        back = self.root.instances[0].model_copy(update={"child": revision(self.root).reference})
        loop = leaf.definition.model_copy(update={"instances": (back,)})
        self.assert_rejected(
            "cyclic_reference", cells=(leaf.model_copy(update={"definition": loop}), module)
        )

    def test_nested_coordinates_must_be_strict_in_grid_and_in_range(self) -> None:
        first, second = self.root.ports
        for changes, reason in (
            ({"bbox_dbu": box(1, 2, 4, 6)}, "off_grid"),
            ({"layer": "Undeclared"}, "invalid_port_geometry"),
            ({"net_id": "unbound"}, "undeclared_port_net"),
        ):
            altered = first.model_copy(update=changes)
            self.assert_rejected(
                reason, root=self.root.model_copy(update={"ports": (altered, second)})
            )
        self.assert_rejected(
            "coordinate_out_of_range",
            root=self.modify_root(0, origin_dbu=LayoutPoint(x=2**31 - 2, y=0)),
        )
        point = self.root.instances[0].origin_dbu.model_copy(update={"y": True})
        with self.assertRaises(ValidationError):
            self.assemble(root=self.modify_root(0, origin_dbu=point))

    def test_nested_depth_is_bounded(self) -> None:
        rows: list[CellRevision] = []
        records: list[ChildApproval] = []
        ports = (port("p", "net", box(0, 0, 2, 2)),)
        for index in range(MAX_DEPTH + 1):
            children = (
                ()
                if not rows
                else (place("inner", rows[-1].reference, 0, 0, "R0", (("p", "net"),)),)
            )
            rows.append(revision(definition(f"depth-{index}", box(0, 0, 8, 8), ports, children)))
            if not index:
                records.append(approval(rows[0], 500))
                continue
            image = HierarchyImage(
                root=rows[-1].definition,
                technology_sha256=self.technology.semantic_sha256,
                occurrences=tuple(
                    Occurrence(
                        path=("inner",) * (index - i),
                        placement=rows[i + 1].definition.instances[0],
                        definition_sha256=child.definition.sha256,
                        world_origin_dbu=LayoutPoint(x=0, y=0),
                        world_orientation="R0",
                        world_boundary=child.definition.boundary,
                        world_ports=ports,
                    )
                    for i, child in enumerate(rows[:-1])
                ),
            )
            records.append(approval(rows[-1], 500 + 4 * index, projection=image.sha256))
        root = definition(
            "depth-top",
            box(0, 0, 8, 8),
            ports,
            (place("inner", rows[-1].reference, 0, 0, "R0", (("p", "net"),)),),
        )
        approvals = tuple(records)
        # The deepest approved module by itself is still within the limit.
        self.assemble(
            root=rows[-1].definition,
            cells=tuple(rows[:-1]),
            approvals=approvals[:-1],
            trust=trusted(self.technology, approvals[0], approvals),
        )
        self.assert_rejected(
            "hierarchy_limit",
            root=root,
            cells=tuple(rows),
            approvals=approvals,
            trust=trusted(self.technology, approvals[0], approvals),
        )

    def test_many_uses_of_two_approved_revisions_still_count_towards_occurrence_limit(self) -> None:
        ports = (port("p", "rail", box(0, 0, 2, 2)),)
        links = (("p", "rail"),)
        leaf = revision(definition("tile", box(0, 0, 4, 4), ports))
        copies = tuple(place(f"tile-{n}", leaf.reference, 4 * n, 0, "R0", links) for n in range(32))
        strip = revision(definition("strip", box(0, 0, 128, 4), ports, copies))
        strips = tuple(
            place(f"strip-{n}", strip.reference, 0, 4 * n, "R0", links) for n in range(16)
        )
        root = definition("panel", box(0, 0, 128, 64), ports, strips)
        image = HierarchyImage(
            root=strip.definition,
            technology_sha256=self.technology.semantic_sha256,
            occurrences=tuple(
                Occurrence(
                    path=(copy.instance_id,),
                    placement=copy,
                    definition_sha256=leaf.definition.sha256,
                    world_origin_dbu=copy.origin_dbu,
                    world_orientation="R0",
                    world_boundary=box(4 * n, 0, 4 * n + 4, 4),
                    world_ports=(port("p", "rail", box(4 * n, 0, 4 * n + 2, 2)),),
                )
                for n, copy in enumerate(copies)
            ),
        )
        approvals = (approval(leaf, 900), approval(strip, 910, projection=image.sha256))
        within = root.model_copy(update={"instances": strips[:-1]})
        self.assemble(
            root=within,
            cells=(leaf, strip),
            approvals=approvals,
            trust=trusted(self.technology, approvals[0], approvals),
        )
        self.assert_rejected(
            "hierarchy_limit",
            root=root,
            cells=(leaf, strip),
            approvals=approvals,
            trust=trusted(self.technology, approvals[0], approvals),
        )

    def test_parent_reopen_unauthenticated_stale_and_wrong_revision(self) -> None:
        plan = self.assemble()
        observed = independently_observed(self.root, self.cells, self.technology)
        ref = revision(observed.root).reference
        record = reopen_record(ref, observed.sha256, 300)
        with self.assertRaisesRegex(HierarchyRejected, "untrusted_parent_readback"):
            compare_reopened(
                plan,
                observed,
                record,
                trusted_plan_sha256=plan.sha256,
                trusted_readback_sha256=pin("untrusted"),
            )
        stale = record.model_copy(update={"projection_sha256": pin("stale")})
        with self.assertRaisesRegex(HierarchyRejected, "parent_readback_mismatch"):
            compare_reopened(
                plan,
                observed,
                stale,
                trusted_plan_sha256=plan.sha256,
                trusted_readback_sha256=stale.sha256,
            )
        with self.assertRaisesRegex(ValidationError, "saved and reopened layout identities differ"):
            compare_reopened(
                plan,
                observed,
                record.model_copy(update={"reopened": self.cells[0].reference}),
                trusted_plan_sha256=plan.sha256,
                trusted_readback_sha256=record.sha256,
            )

    def test_plan_pin_survives_reload_and_detects_policy_and_approval_substitution(self) -> None:
        plan = self.assemble()
        retained_pin = plan.sha256
        observed = independently_observed(self.root, self.cells, self.technology)
        record = reopen_record(revision(observed.root).reference, observed.sha256, 300)
        loaded = HierarchyPlan.model_validate_json(plan.model_dump_json())
        result = compare_reopened(
            loaded,
            observed,
            record,
            trusted_plan_sha256=retained_pin,
            trusted_readback_sha256=record.sha256,
        )
        self.assertEqual(result.plan_sha256, retained_pin)
        for changes in (
            {"verification_fingerprint_sha256": pin("replacement-policy")},
            {
                "child_approval_sha256s": (
                    pin("replacement-approval"),
                    *plan.child_approval_sha256s[1:],
                )
            },
            {"child_evidence_sha256s": (pin("other-proof"), *plan.child_evidence_sha256s[1:])},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(HierarchyRejected, "untrusted_parent_plan"),
            ):
                compare_reopened(
                    loaded.model_copy(update=changes),
                    observed,
                    record,
                    trusted_plan_sha256=retained_pin,
                    trusted_readback_sha256=record.sha256,
                )

    def test_parent_cannot_reuse_child_check_or_readback_evidence(self) -> None:
        plan = self.assemble()
        observed = independently_observed(self.root, self.cells, self.technology)
        record = reopen_record(revision(observed.root).reference, observed.sha256, 300)
        child = self.approvals[0]
        reused_ref = record.saved.model_copy(
            update={"layout_sha256": child.readback.saved.layout_sha256}
        )
        alias = record.model_copy(update={"saved": reused_ref, "reopened": reused_ref})
        with self.assertRaisesRegex(HierarchyRejected, "parent_readback_mismatch"):
            compare_reopened(
                plan,
                observed,
                alias,
                trusted_plan_sha256=plan.sha256,
                trusted_readback_sha256=alias.sha256,
            )
        for changes in (
            {"save_operation_id": child.lvs.context.request.operation_id},
            {"reopen_operation_id": child.readback.reopen_operation_id},
            {"reopen_receipt_sha256": child.readback.reopen_receipt_sha256},
            {"reopen_receipt_sha256": child.required.report_sha256},
        ):
            reused = record.model_copy(update=changes)
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(HierarchyRejected, "parent_readback_not_independent"),
            ):
                compare_reopened(
                    plan,
                    observed,
                    reused,
                    trusted_plan_sha256=plan.sha256,
                    trusted_readback_sha256=reused.sha256,
                )

    def test_reopen_rejects_duplicate_paths_and_changed_root_identity(self) -> None:
        plan = self.assemble()
        original = independently_observed(self.root, self.cells, self.technology)
        record = reopen_record(revision(original.root).reference, original.sha256, 300)
        duplicate = original.model_copy(
            update={
                "occurrences": (*original.occurrences, original.occurrences[0]),
            }
        )
        with self.assertRaisesRegex(ValidationError, "duplicate occurrence path"):
            compare_reopened(
                plan,
                duplicate,
                record,
                trusted_plan_sha256=plan.sha256,
                trusted_readback_sha256=record.sha256,
            )
        for changes in (
            {"technology_sha256": pin("other-process")},
            {
                "root": self.root.model_copy(
                    update={"schematic": self.cells[0].definition.schematic}
                )
            },
        ):
            changed = original.model_copy(update=changes)
            proof = record.model_copy(update={"projection_sha256": changed.sha256})
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(HierarchyRejected, "reopened_root_mismatch"),
            ):
                compare_reopened(
                    plan,
                    changed,
                    proof,
                    trusted_plan_sha256=plan.sha256,
                    trusted_readback_sha256=proof.sha256,
                )

    def test_authenticated_but_different_reopen_pins_geometry_topology_and_completeness_fail(
        self,
    ) -> None:
        plan = self.assemble()
        original = independently_observed(self.root, self.cells, self.technology)
        first, *other = original.occurrences
        modified_net = first.placement.connections[0].model_copy(update={"net_id": "top-p"})
        wrong_placement = first.placement.model_copy(
            update={"connections": (modified_net, first.placement.connections[1])}
        )
        wrong_port = first.world_ports[0].model_copy(update={"bbox_dbu": box(22, 16, 24, 18)})
        cases = (
            tuple(other),
            (first.model_copy(update={"world_orientation": "R90"}), *other),
            (first.model_copy(update={"world_origin_dbu": LayoutPoint(x=10, y=14)}), *other),
            (first.model_copy(update={"definition_sha256": pin("wrong-child")}), *other),
            (first.model_copy(update={"world_boundary": box(12, 12, 26, 20)}), *other),
            (first.model_copy(update={"placement": wrong_placement}), *other),
            (first.model_copy(update={"world_ports": (wrong_port, first.world_ports[1])}), *other),
        )
        for occurrences in cases:
            with (
                self.subTest(occurrences=occurrences),
                self.assertRaisesRegex(
                    HierarchyRejected,
                    "reopened_occurrences_mismatch",
                ),
            ):
                observed = original.model_copy(update={"occurrences": occurrences})
                record = reopen_record(revision(observed.root).reference, observed.sha256, 300)
                compare_reopened(
                    plan,
                    observed,
                    record,
                    trusted_plan_sha256=plan.sha256,
                    trusted_readback_sha256=record.sha256,
                )


if __name__ == "__main__":
    unittest.main()
