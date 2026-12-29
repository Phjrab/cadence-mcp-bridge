# Development layout interface

This guide covers the development interface. Experimental drawing, DRC, LVS
and violation reporting in the separate [personal profile](PERSONAL_VM.md)
are off by default. Automatic DRC/LVS repair, wire current-capacity
verification, parasitic extraction and post-layout simulation are unsupported
in 2.3.0.

The existing `serve-operator` launch advertises six additional tools:
`cadence_layout_inspect`, `cadence_layout_fork`, `cadence_layout_plan`,
`cadence_layout_apply`, `cadence_layout_diff`, and `cadence_layout_select`.
Each accepts one `request` object. Discovery works without native layout setup;
execution requires an explicitly configured development context and C1's registered provider.
The legacy launch cannot enable layout writes.

The [v1 snapshot](contracts/MCP_LAYOUT_EDIT_V1_SNAPSHOT.json) remains the
default layout contract. The dedicated development launch
`serve-operator --layout-v2` adds [six v2 declarations](contracts/MCP_LAYOUT_EDIT_V2_SNAPSHOT.json)
for `place_instance`, `add_path` and `add_via`. Use the suffix `_v2` in MCP
and `-v2` in the CLI. Choose one registered version for the context before
starting. See [v2 geometry and prerequisites](LAYOUT_EDIT_V2.md).
All three new edits remain **VM unverified**.

### Write prerequisites

Before fork, plan, apply or select, check the private operator pack and active
registration. This also covers v1 requests. Inspect and diff are read-only and
can still use a valid read context without a rule pack. Tool discovery does
not establish readiness.

| Rejection | What to report and do next |
| --- | --- |
| `layout_rule_pack_registration_required` | Stop. Ask the operator to supply `layout_rule_pack_path`, `layout_rule_pack_sha256` and a matching provider `rule_scope`. |
| `layout_rule_pack_hash_mismatch` | Stop. Compare the exact reviewed bytes with both pins. Never refresh a digest automatically. |
| `layout_rule_pack_synthetic_forbidden` | Request a reviewed private transcription. Keep placeholder packs offline. |
| `layout_rule_pack_invalid_or_unreadable` | Check the private file, schema and access locally. Omit paths and values from shared reports. |
| Missing technology, layer, PCell, via or minimum width | Report the missing registration or observation. Never infer a value or change operator policy. |

Follow the [operator guide](LAYOUT_RULE_PACK.md) for private transcription,
review and registration. Inspecting a real provider requires separate authority.

## Registered CLI operations

The installed CLI supports the same six v1 operations.

```powershell
cadence-mcp-bridge layout schema
cadence-mcp-bridge layout schema --action plan
cadence-mcp-bridge layout inspect --settings settings.json --context development --request inspect.json
cadence-mcp-bridge layout fork --settings settings.json --context development --request fork.json
cadence-mcp-bridge layout plan --settings settings.json --context development --request edits.json
cadence-mcp-bridge layout apply --settings settings.json --context development --request approved-plan.json
cadence-mcp-bridge layout diff --settings settings.json --context development --request diff.json
cadence-mcp-bridge layout select --settings settings.json --context development --request previous.json
```

Names above are operator-supplied local files/context, not a measured VM example.
Use the registered logical binding returned by inspection. Files hold the typed
request itself; MCP wraps that same content in `{"request": ...}`. Local file paths
are never remote execution inputs. Environment settings may supply the existing
`CADENCE_MCP_RUNTIME_SETTINGS_PATH` and `CADENCE_MCP_RUNTIME_CONTEXT_ID` instead.

After floorplan approval, fork a new owned revision before planning edits. Plan accepts bounded `move`,
`add_rect`, and `add_pin` operations, with decimal text in micrometres. Observed
DBU/grid/layer-purpose determine validity; unsupported or off-grid edits reject.
Pin creation supports no optional text label yet: omit `label` or set it to `null`.
Apply takes `{"plan": <the complete returned plan>, "expected_plan_sha256": <its hash>}`.
Retain the same operation ID and exact content for retries. An uncertain write
requires read-back/reconciliation through the provider; changing the ID is not recovery.
Repeat the same `apply` request to retrieve its retained receipt. `replayed: true`
means `executed: false`; `OUTCOME_UNKNOWN` remains unresolved and never triggers
an automatic new write. Use inspect/diff for read-back and preserve the original request.
An apply seals that working revision after its first edit. Fork another revision
from the preserved result for the next edit; a different operation ID cannot re-edit a sealed target.
Diff retrieves changes/evidence. Select chooses a preserved revision without deleting history.

Inspect returns observed layout data. Results retain `executed`, `new_revision`,
`diff`, `saved`, `reopened`, `source_unchanged`, `replayed`, and separate
`physical_verification` states. `EDIT_VERIFIED` requires native reopen evidence;
DRC/LVS/PEX `NOT_RUN` or `UNAVAILABLE` is not physical or circuit qualification.
Fixture tests establish adapter behavior only. Actual VM verification is performed
by C1 and recorded separately in the integration acceptance evidence.

## Agent workflow

Example request — “Inspect the registered source. Show the matched pair,
both rails, pins and routing layers as a table. Wait for my approval before
forking and show the placement diff before routing.”

1. **Inspect.** Identify the source revision, schematic and baseline. Check
   the registered technology, units, grid, layer-purpose policy, rules and
   any required schematic CDF observations. Stop on missing prerequisites.
2. **Present the floorplan.** Validate the [v1 document](schemas/layout-floorplan-v1.schema.json)
   and show its [review table](examples/layout/synthetic-floorplan-review.md).
   Obtain explicit user approval for that digest before requesting a fork.
   Keep the decision and source hashes privately. Any change to the reviewed
   floorplan or its pins requires fresh review. This is a human checkpoint.
   A successful local check cannot grant provider permissions.
3. **Fork.** Preserve the source and create an owned revision at a registered,
   absent destination. Check the reopened child and retain the fork receipt.
4. **Plan and apply.** Work in bounded batches. Present the predicted changes
   and exact plan digest. Compare the intended geometry with the approved
   floorplan. Apply the approved plan once. Require save, close, reopen,
   unchanged source and an observed diff matching the preview. Use a new
   fork for each subsequent edit. Reconcile an uncertain outcome by its
   original ID before doing anything else.
5. **DRC.** Require a completed run on that exact revision and review the
   violation types, counts and marker locations. A person or agent decides
   how to revise the plan. Draw on a fresh fork and repeat verification.
   Stop on a repeated unsuccessful correction.
6. **LVS.** Only after clean DRC, compare against the pinned schematic. Review
   mismatched nets and devices. Any redraw changes the revision and requires
   another DRC check. Halt on repeated failure or missing evidence.
7. **Report.** Include revision and plan identifiers, observed area and units
   if available, source preservation, deck and option digests, engine versions,
   DRC counts, LVS outcome and open problems. Limit any claim to the
   verified revision and exact checks. Never claim manufacturing signoff.

Steps 5 and 6 currently have [offline parsers and fixed interfaces](LAYOUT_VERIFICATION.md)
only. Stop at DRC and report unavailable checks as unexecuted. Parsing a file
cannot change the physical status of a revision. PEX remains unavailable.

### Reproduce a review offline

Run these commands from the checkout with the CLI installed. They use only
the supplied synthetic files and do not require runtime settings or access
to an operator environment.

```text
cadence-mcp-bridge layout schema --action floorplan
cadence-mcp-bridge layout validate-rules --file docs/examples/layout/synthetic-rule-pack-v1.json
cadence-mcp-bridge layout validate-floorplan --file docs/examples/layout/synthetic-floorplan-v1.json --rule-pack docs/examples/layout/synthetic-rule-pack-v1.json
cadence-mcp-bridge layout validate-floorplan --file docs/examples/layout/synthetic-floorplan-v1.json --rule-pack docs/examples/layout/synthetic-rule-pack-v1.json --format markdown
cadence-mcp-bridge layout parse-report --context-file docs/examples/layout/reports/synthetic-assura-drc.json --file docs/examples/layout/reports/synthetic-assura-drc.txt
```

The [example floorplan](examples/layout/synthetic-floorplan-v1.json) uses integer
DBU for the outline, block rectangles, oriented rails and boundary pins. It
declares all metals and matching groups. Supply and ground are both required.
The offline check verifies references, bounds, grid, block separation, rail
direction and width, pin edges, and pack identity. A matching strategy records
intent. The user still needs to review symmetry and routability. The summary
contains `READY_FOR_REVIEW`, `execution_authorized: false` and a digest of the
typed floorplan. Keep that digest separate from the raw rule pack file hash
and the later edit plan hash. Neither the summary nor the table invokes a tool
on a registered revision.

## Qualified instance-terminal connections

The existing `layout plan` command and `cadence_layout_plan` tool accept
`connect_terminal` edits for an operator-qualified owned child. The edit fields
are `kind`, `object_id` (existing instance), `expected_master_id`, `terminal`
(case-sensitive master terminal), and `pin_object_id` (existing top-level pin
whose net anchors the association). Submit the qualified eight-edit batch by
itself. Qualification is configured by the operator; unqualified requests are
rejected with `layout_instance_terminal_qualification_required`.

The installed build `d4b0136ec9ff83bd32783d6f924aca16074290c1` verified this
sequence for one operator-registered child. C1 supplies the exact registration
and runs the native stages.

1. Run `layout fork` with the registered child binding and preserved parent's
   baseline hash. Keep the first `FORK_VERIFIED` result and its reopened child
   `snapshot`. In `snapshot.instance_terminals`, require the eight qualified
   rows with `present: false`. An omitted field or missing row leaves that
   terminal unobserved. An existing instTerm, including an unbound one,
   prevents the create-only edit.
2. Use the reopened child's `semantic_sha256` as the plan request's
   `expected_baseline_sha256`, with its exact binding, the eight registered
   edits and a distinct apply operation ID. C1 compiled the plan locally from
   that snapshot. Save the complete plan as `plan` and its `plan_sha256` as
   `expected_plan_sha256` in the apply request file.
3. On the registered `serve-operator` stdio session, call
   `cadence_layout_apply` once with the apply file's JSON object as `request`.
   Check the structured result for `EDIT_VERIFIED`, `executed=true`,
   `replayed=false`, `saved=true`, `reopened=true` and `source_unchanged=true`.
   The reopened snapshot has eight present rows, and
   `diff.instance_terminal_changes` has eight absent-to-present changes to the
   expected existing pin/net anchors. `diff.changes` is empty.
4. After that verified result, use the same apply request file, plan hash and
   operation ID for CLI replay. Run this CLI entry point through C1's
   lookup-only host, which restricts the invocation to one receipt lookup.

   ```powershell
   cadence-mcp-bridge layout apply --settings $settings --context $context --request $applyRequest
   ```

   The replay returned the same receipt with `executed=false` and
   `replayed=true`. The protected state and job count were identical before
   and after replay. On a timeout or `OUTCOME_UNKNOWN`, retain the original
   request and have C1 reconcile that operation ID.

The verified result establishes eight OpenAccess associations on the saved
and reopened child. Physical body contacts, extracted connectivity and
post-layout behavior require separate evidence. DRC/LVS/PEX were `NOT_RUN`.

CLI success prints one JSON document and exits 0. Invalid requests/configuration
return the existing sanitized error envelope and exit 1. MCP stdout carries only
the protocol; server diagnostics use stderr. No arbitrary shell, SKILL, scripts,
provider modules, remote paths, or original-layout overwrite is exposed.

## Registered CMOS delay result

`cadence_cmos_delay_result` accepts one `request` with `operation_id`,
`expected_plan_sha256`, `definition` (the explicit `DelayDefinition` windows,
rails and sampling conditions), and `supply_signal` (a separate registered node).
Inspect the exact query schema with `cadence-mcp-bridge cmos-delay schema`, then
use the same JSON via `cadence-mcp-bridge cmos-delay result --request query.json
--settings runtime.json --context registered-context`.

The operator registration must contain an already succeeded TRAN with bounded
Vin/Vout/supply samples. Both entry points use the production registered native
result service; they accept no waveform, provider, script or remote path and start
no simulation, extraction or reservation. Missing/changed identities or supply
evidence reject. The separate source checks do not turn the local sampled delay
estimate into native logic/physical qualification: `NOT_ATTESTED`,
`vm_logic_physical_qualification=NOT_ASSESSED`; transient power is unsupported.
The supply node is caller-designated and voltage-checked, not topology-attested.
Actual VM use of this new adapter remains untested.
