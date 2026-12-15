# Bounded layout geometry v2 (LY-06)

**Offline qualification only.** The native asset, PCell callbacks, via APIs,
path style and actual save/reopen behavior are VM unverified. There is no
layout generator, router or physical verification engine behind discovery.

## Interface

The ordinary server keeps the [six v1 declarations](contracts/MCP_LAYOUT_EDIT_V1_SNAPSHOT.json).
`serve-operator --layout-v2` is a dedicated development launch with those same
six declarations and [six additions](contracts/MCP_LAYOUT_EDIT_V2_SNAPSHOT.json).
Select an explicit operator context for one version. A v1 registration rejects
v2 operations and a v2 registration rejects v1 operations. There is no automatic
upgrade or alternate transport. The MCP envelope has only the `request` field.
The CLI takes that field's value as a local JSON document.

| Dedicated MCP name | CLI under `layout` | Use |
| --- | --- | --- |
| `cadence_layout_inspect_v2` | `inspect-v2` | Read the revision and extended inventory |
| `cadence_layout_fork_v2` | `fork-v2` | Copy into the registered, absent owned destination |
| `cadence_layout_plan_v2` | `plan-v2` | Preview a batch and its digest |
| `cadence_layout_apply_v2` | `apply-v2` | Apply the exact approved batch once |
| `cadence_layout_diff_v2` | `diff-v2` | Compare registered revisions in the same source and catalog |
| `cadence_layout_select_v2` | `select-v2` | Verify a selection without overwriting any revision |

Local schema inspection uses no context or remote connection.

```text
cadence-mcp-bridge layout schema --action geometry-catalog
cadence-mcp-bridge layout schema --action plan-v2
cadence-mcp-bridge layout schema --action apply-v2
```

For a registered operation use the same `--settings`, `--context`, `--request`
arguments as [layout v1](LAYOUT_MCP_CLI.md). An inspect or plan against a real
context requires authorized access. The schema commands above are offline.

## Reproduce the geometry preview without a provider

The [catalog schema](schemas/layout-geometry-catalog-v2.schema.json) describes
operator input. The [catalog](examples/layout/synthetic-geometry-catalog-v2.json),
[empty owned snapshot](examples/layout/synthetic-geometry-baseline-v2.json)
and [plan request](examples/layout/synthetic-geometry-request-v2.json) below
are a separate fictional example. All numbers and names are placeholders.
The source, destination, operation ID and digests carry no operator authority.
Use the package installed from the same source revision as these files.

From the checkout root, the following Python example uses only local files.
It does not call the registered `plan-v2` command, contact a provider, or
create a receipt.

```python
from pathlib import Path

from cadence_mcp_bridge.layout_rules import read_rule_pack
from cadence_mcp_bridge.layout_v2_engine import forecast_v2
from cadence_mcp_bridge.layout_v2_models import (
    GeometryCatalog, LayoutPlanRequestV2, LayoutSnapshotV2,
)

examples = Path("docs/examples/layout")
catalog = GeometryCatalog.model_validate_json(
    (examples / "synthetic-geometry-catalog-v2.json").read_bytes()
)
before = LayoutSnapshotV2.model_validate_json(
    (examples / "synthetic-geometry-baseline-v2.json").read_bytes()
)
request = LayoutPlanRequestV2.model_validate_json(
    (examples / "synthetic-geometry-request-v2.json").read_bytes()
)
pack, digest = read_rule_pack(
    examples / "synthetic-rule-pack-v1.json", catalog.rule_pack_sha256
)
catalog.check(pack, digest, request.binding)
plan, predicted = forecast_v2(before, request, pack, catalog)
print(predicted.provenance, plan.preview.created, plan.plan_sha256)
```

Expect `plan_prediction` and three proposed objects. The predicted diff
contains the via `joint`, instance `placed` and path `track`. The plan digest
covers the operation ID as well as the proposed edits. Keep synthetic requests
away from registered endpoints. For a real review, start at the
[agent workflow](LAYOUT_MCP_CLI.md#agent-workflow) with an authorized inspection.

## Operator prerequisites

1. Pin an [operator-transcribed pack](LAYOUT_RULE_PACK.md), protected technology
   library and the same ordered layer-purpose policy on both routes. Bind one
   design, workspace and source baseline. Keep all private documents outside
   this repository.
2. Register `geometry_catalog` in the typed layout registration. Bind the exact
   protected schematic view tree and dependencies. Record the schematic name
   and logical ID per placement, observed PCell master and numeric parameter
   names/types, sorted effective CDF in SI, and its observed local R0 footprint
   in integer DBU. List only permitted default via definitions and path widths.
   Each minimum width is the pack threshold rounded **up** to integer DBU.
   The request cannot provide a replacement catalog, library, callback or path.
3. Build a fresh hash-pinned layout bundle and provider through the existing
   operator procedure. The optional geometry worker, registered data, pack
   digest, native identity, protection and fixed approval must agree. Existing
   qualifications for terminal edits, orientation edits and seed operations
   cannot be combined with this profile. Discovery grants no write authority.

## Geometry and evidence

The plan and result have version 2. The snapshot retains the v1 base fields
and adds mandatory `geometry` version 2, containing the catalog and rule-pack
digests, PCell placements and vias. Paths occupy the existing shape inventory.
Base capability flags describe v1 operations only. A registered v2 profile
permits these **create-only** edits in batches of 1–64.

| Kind | Required checks |
| --- | --- |
| `place_instance` | One placement per registered schematic instance. Exact master and complete typed effective CDF map. Decimal text for SI floats and integers only. The fixed program checks live CDF before writing and submaster values, orientation, origin and transformed footprint after reopening. |
| `add_path` | On-policy layer and purpose, registered minimum width, 2–64 Manhattan points, alternating axes and flush ends. Width and half-width must be on grid. Reopened vertices, width and bounds must agree. |
| `add_via` | Registered default definition, both permitted layers, R0 and grid-aligned origin plus translated bounds. No overrides or arrays. |

User coordinates and widths are exact decimal micrometres. Geometry is never
rounded onto the grid. Existing extended objects must be tagged and representable
in the protected catalog. Unsupported objects or ambiguous identities block
the operation. Unknown widths or definitions cannot be inferred.

Confirm the floorplan before forking. Review the plan digest and predicted
diff before applying. The worker requires a completed matching fork receipt,
locks the existing journal, rechecks the baseline and reconstructs the geometry.
A revision is sealed by its first apply intent, including an uncertain write.
Only an identical operation ID and request can recover an existing receipt.
Use a new reviewed fork for the next batch. Never retry an uncertain mutation
with a fresh ID.

`EDIT_VERIFIED` checks the source, save/reopen and geometry of this operation.
Paths and vias do not prove net connectivity. Spacing, enclosure, extension,
area and density require independent physical verification. DRC and LVS stay
`NOT_RUN` here. Synthetic tests use generated numbers and in-memory frames,
without any native execution or qualification of a real rule.
