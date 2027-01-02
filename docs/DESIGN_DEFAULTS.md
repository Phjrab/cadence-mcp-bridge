# New design plans in 2.4.0

Read the installed [schematic and library](../src/cadence_mcp_bridge/rules/schematic.md),
[analog layout](../src/cadence_mcp_bridge/rules/layout.md) and
[supply and ground](../src/cadence_mcp_bridge/rules/power-ground.md) rules first.
The same files are available through `cadence://rules/schematic`,
`cadence://rules/layout` and `cadence://rules/power-ground` over MCP, even before
the ordinary server has an operator context. Reading them is local and grants no
permission to write, simulate or edit a library map.

## Prepare a fresh schematic

Use a new owned revision and operation ID. Keep existing cases, journals, pins
and definitions untouched. The new options belong to the planning request.
Validation still computes the digest of the original definition as supplied.

* For `cadence_plan_research_mos_block` and the matching local CLI, set
  `measured_symbols` to an array of [SymbolFrame](../src/cadence_mcp_bridge/schematic_readability.py)
  records. Use the actual R0 bounds, master, contact centers, terminal names,
  escape directions and evidence SHA-256. Include the measured centered
  `basic/iopin/symbol` for sheets with ports and the child frames under
  `@owned/<cell>/symbol`. Coordinates use the default display grid. Each master
  appears once. Existing readability profiles take priority.
* The default `wiring_mode` is `routed`. The planner derives slots and port sides,
  checks pin coverage and routes conductors. A missing frame or unroutable
  sheet stops planning with a reason. Review the drawing and supply an explicit
  profile if it needs adjustment. Use `"wiring_mode": "label_only"` explicitly
  for an unprofiled research definition that should retain named stubs.
* A DUT-only preview excludes the testbench. For a generation review, set
  `include_bench` to true and use the same source options and measured symbols
  for `operator-research-generation prepare`. Preparation always includes the
  bench. An approved DUT-only digest cannot authorize a changed full definition.
  The result lists the mode per cell, input definition digest, planned definition
  digest and plan digest. Review the exported definition and programs before
  registering them. The renderer checks measured contacts and wire coverage
  again on reopen.
* For a generic case missing profiles, use the offline command below before
  configuring its catalog. Supply exact native bounds as well as grid bounds.
  Use the new file for registration. This writer supports routed sheets only.

```text
cadence-mcp-bridge schematic plan --case input.json --symbols frames.json --output planned.json
```

## Review new placement

See [same-size synthetic comparisons](examples/placement/README.md) for the
measured device sizes, frame coverage, before/after diagrams and block zooms.

New automatic profiles use readability v6. Keep v1–v5 profiles for reproducible
replay. When authoring a **new** v6 sheet, retain the stage slots, mirrors,
port anchors, terminal evidence and electrical definition. Review it under a
new revision. No existing sheet is rewritten.

* The planner starts at symbol clearance and pin escapes. It reserves one
  rectangle for the instance name and value beside, above or below the
  symbol. W/L uses the same text height as R and C values. Devices of the
  same kind in a row share an attachment side and name alignment. Routing
  keeps the rectangle and the strip to its owner clear. The independent
  drawing check verifies the final wires, text and symbol bounds.
* Fit captions around direct routes first. Try wider gaps before letting
  labels divert wires. Symmetric banks widen together. Extra ticks cannot
  push a column beyond two symbol widths. If needed the planner retries up
  to 32 local increments and reports the obstruction if no option fits.
  A group name is optional and must fit immediately beside a member.
  See the [label comparisons](examples/placement/labels/README.md).
* Keep body ties local to the source or the corresponding supply rail.
  Align ports with terminal escapes and remove unnecessary elbows.
  Each new v6 cell in `placement` reports `routing.crossings`, `routing.bends`
  and `routing.length_ticks`. The bounded search scores each checked drawing
  by adding 72 ticks per crossing and 16 per right-angle bend to wire length.
  Straight splits and T junctions do not count as bends. Review the
  [routing comparisons](examples/placement/routing/README.md).
* `measured_text_widths` on the MCP request supplies native font measurements
  for new automatic profiles. A v4 or later profile stores these as `text_widths`.
  Keys combine the text height in grid ticks, a colon and the exact string.
  For example, `{"3:MAMP": 13}` reserves a measured 13 ticks at height 3.
  Without a measurement the host uses proportional glyph advances and enforces
  the resulting width in the SVG. Native stick-font metrics can differ.
  Dimension notes use the exact planned W/L, multiplier and finger string.
* Inspect `placement` by cell in the planning result. Each `column_spacing`
  entry reports center pitch, reference width, ratio, parallel track count,
  extra ticks and the reason for any ratio above 2. The reference is the
  narrowest measured symbol in the two columns. A single column has no ratio.
* If the overview would make symbols, MOS contact spans or labels too small,
  `svg` contains an overview and block details. A large stage splits into
  smaller groups of complete devices. All views use the same validated wires.
  An empty SVG map means the overview already fits. The placement report and
  images are separate from the plan digest.

## Review an experimental drawing

The optional personal drawing server checks new plans at preview and submission.
Inspect `design_review` in the preview and in the nested draw and verification
results. Only the operator can set the optional site-level `design_review` fields
below. They are covered by the site digest. They cannot override the drawing
constraints. Example values are fictional.

```json
{
  "design_review": {
    "mos_kinds": {"Left": "nmos", "Right": "nmos"},
    "domains": {"Left": "analog", "Right": "analog", "Switch": "digital"},
    "sheet_ohms": {"Ink": "0.25"},
    "omissions": {"clock": "The block has no clock input or internal clock."}
  }
}
```

Candidate detection reads D, G, S and available B connections from the registered
schematic devices or the instance access windows. Register MOS kind by instance
when different variants have the same polarity. With no kind the comparison is
limited to identical variants. A common tail with distinct inputs and drains
suggests a differential pair. A common gate, shared source and one diode-connected
branch suggest a current mirror. Check each candidate manually. At most 512 pairs
are listed. The total and a warning identify a truncated list.

Check registered symmetry, dummy coverage, guard membership, sensitive nets and
clock nets. A rule with no comparisons is unevaluated. Missing constraints warn
even if another pair is covered. Record intentional exclusions under `omissions`
with a nonblank reason for each of `symmetry`, `dummies`, `guard_ring`,
`sensitive` or `clock` that is intentionally absent. Omission reasons appear
in results and must be safe to display. They never suppress a failed check.

For each supply or ground, `rails` reports DBU length and minimum width, via
count, layer summaries and optional segment resistance sums. A partial sheet
resistance table leaves the combined estimate null. Each pin on a rail is treated
as a feed. Classify load instances in `domains`. Shared analog/digital centerline
segments are traced on bounded, single-feed trees using via and access centers.
Check ambiguous paths and overlapping geometry separately. See the power rules
for limits. Physical verification still requires separate authorized evidence.

A 2.3.0 drawing campaign remains available for receipt lookup and identical-ID
replay. Its checker fingerprint stays pinned. Continue new drawing work in a
fresh campaign. Never rewrite a historical enrollment to update its fingerprint.

## Confirm ordinary library visibility

Check `library_visibility` independently of save or verification success. The
stock schematic receiver compares the ordinary resolved mapping to the persistent
directory under the existing lock. It retains a path-free association with the
reopened views. Missing or conflicting mappings stop a new creation.

For registered research generation, the operator can attach `ordinary_inventory`
to the pinned host registration after handoff and read status again without
resubmitting. Use the handoff digest as `revision_sha256`. A personal layout
adapter can supply the same field in the guest observation after independent
reopen, using the observed layout digest. Capture the following fields from the
ordinary Virtuoso session. Keep this evidence private.

| Field | Required observation |
| --- | --- |
| session | `ordinary` |
| library | The retained OA library name |
| revision_sha256 | Digest of the exact revision inspected |
| resolved_paths | Array of absolute directories for this library after resolving includes, empty if absent |
| views | Array of present `cell/view` names, including each schematic, testbench and applicable symbol or layout |

Unrelated, missing or stale evidence leaves visibility unverified. An empty
mapping, wrong directory or missing views returns specific guidance. Check the
active cds.lib and Library Manager with the user. Obtain approval before any
edit. The bridge never edits the user's map in this workflow.
