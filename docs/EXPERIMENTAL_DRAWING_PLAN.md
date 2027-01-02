# Experimental drawing plans for the personal VM

An agent can submit the complete placement and routing of one registered cell
over MCP. Each accepted drawing creates a fresh copy. The agent reads the
observed geometry and verification findings to prepare the next revision.

[Personal VM mode](PERSONAL_VM.md) is disabled by default. Drawing, DRC,
LVS and reporting are experimental. The ordinary bridge has its own tool
list. Drawing inputs, preview and submission require a validated site
`drawing` and a grant with `controls` set to `none`. If the three drawing
tools are absent, stop. Inspection can still return the `place` phase.
Automatic DRC/LVS repair, wire current-capacity verification, parasitic
extraction and post-layout simulation are unsupported in 2.3.0.

For 2.4.0, first read the [default checks and site registration fields](DESIGN_DEFAULTS.md).
Review the reported omissions, supply paths and ordinary library visibility.

## Agent workflow

Use `cadence_personal_inspect` before each action. Check the cell, source digest,
phase, pending operation, remaining resources and reason. Copy the current
opaque `target` exactly. The operator chooses the destination for each revision.

| Tool | Required arguments | Effect |
| --- | --- | --- |
| `cadence_personal_inspect` | None | Read the phase, current target, pending operation and limits |
| `cadence_personal_drawing_inputs` | None | Read version, logical `spec`, and SHA-256 digests of the spec, source and rule pack |
| `cadence_personal_preview` | `target`, `plan` | Check the plan locally and return the expanded inventory, metrics and digests |
| `cadence_personal_draw` | `operation`, `target`, `plan` | Submit one complete plan for creation, save and independent reopen |
| `cadence_personal_verify` | `operation`, `target` | Run the single fixed check for the current phase |
| `cadence_personal_status` | `operation` | Poll the existing operation |
| `cadence_personal_result` | `operation` | Read the receipt, observed objects or report and the next phase |
| `cadence_personal_stop` | `operation`, `target` | End the campaign between jobs and retain its history |

Use a fresh lowercase UUIDv4 for each new operation. An identical replay returns
the existing status. A changed request with the same ID is refused. Poll a
pending operation and inspect again after its result. An intent without a
receipt after restart blocks further work until the operator reconciles it.

1. In `place`, call `cadence_personal_drawing_inputs()` and prepare the complete
   plan from the returned `spec`. Call `cadence_personal_preview(target, plan)`.
   Preview consumes no revision and starts no native job. It reports placement and symmetry
   metrics, conductor union area, wire centerline length and, where applicable,
   clock separation. Check the expanded inventory and `plan_sha256`.
2. For the first copy and every revision, call
   `cadence_personal_draw(operation, target, plan)` with the complete reviewed
   plan. Poll `cadence_personal_status(operation)`, then read
   `cadence_personal_result(operation)`. Check `observed`, `plan_sha256`,
   `revision`, `parent` and `layout_sha256` in the nested `result`. Inspect
   again and require `drc` before starting verification.
3. Call `cadence_personal_verify(operation, target)` once per check. Poll and
   inspect after each result. A clean DRC permits `lvs`. A match leads to
   `repeat-drc` and then `repeat-lvs` on the same revision. Both repeats must
   pass with no outstanding mandatory failures to reach `complete`.
4. When a check reports a violation, preserve the report and failed copy.
   Review the violation type, layer, marker location and related objects
   against the reopened inventory. For LVS, review named mismatches. A person
   or agent decides what to change. The journal phase `repair` means the
   campaign is waiting for that revised plan. Preview and submit it with the
   same drawing tools, a fresh operation ID and the latest target. Reopen
   independently and restart verification at DRC. The server rejects geometry
   that repeats any earlier drawing, even if the plan digest changes.

For a revised plan following DRC findings, the new marker set must be a
strict subset of the parent's. After an LVS mismatch, DRC must stay clean
and the new LVS findings must form a strict subset. New mandatory failures, a
regression or a changed final check stop the campaign. The campaign also
stops on a finding common to three successive reports of the same kind,
three strictly increasing totals of that kind, exhausted budgets or uncertain
execution. Keep the schematic, device parameters, deck, options and all
findings intact. Waivers are outside the interface.

## Plan data

The [version 1 schema](../src/cadence_mcp_bridge/personal_draw_data.py) requires
all eight top-level fields, including empty arrays. It rejects extra fields at
every level. The operator alone selects masters, parameter values, physical
layers, destinations and verification inputs. The plan accepts no commands,
expressions, file paths or property overrides. Use logical identifiers from `spec` matching
`[A-Za-z][A-Za-z0-9_]{0,47}`. Coordinates are signed integer database units
(DBU) bounded in magnitude by 100,000,000. Booleans and floating-point values
are invalid. Place all geometry on the registered grid inside the outline.

| Field | Meaning |
| --- | --- |
| `version` | Integer `1` |
| `devices`, `dummies`, `guards` | One `id`, `at` point and allowed `orientation` per registered instance in its exact role |
| `symmetry` | Ordered `first`, `second`, `axis` and integer `center` for each pair |
| `routes` | Registered `net`, `layer`, `width` and at least two `points` per route |
| `vias` | Registered `net`, via template key `via` and origin `at` |
| `pins` | Each registered pin `id` once, with its `net`, allowed `layer` and positive-area `box` |

A point is `[x, y]` and a box is `[xLow, yLow, xHigh, yHigh]`. Apply
`R0`, `MY`, `MX` or `R180` around the local origin before translating to
`at`. `MY` negates x, `MX` negates y and `R180` negates both.
An `x` symmetry axis means x equals `center`. A `y` axis means y equals
`center`. Include every registered pair in its declared order and satisfy its
`same` or `reflected` orientation relation. Extra pairs require the same role
and variant with identical or reflected orientations.

Place each dummy pair outside its assigned devices on the same row with
balanced gaps. The guard opening must strictly contain its registered members.
Frame contacts and blockages must stay clear of the opening. Other overlapping
instance interiors are refused. See the
[placement checks](../src/cadence_mcp_bridge/personal_draw_placement.py).

Use nonzero horizontal or vertical segments with square ends and widths
divisible by twice the grid. Each segment expands to a rectangle. Each via
expands to its registered bottom pad, top pad, cut and any fixed ground
contact enclosures. Pin boxes must be fully
covered by their net on the specified layer. The
[connectivity checks](../src/cadence_mcp_bridge/personal_draw_connectivity.py)
test opens, shorts, layer rules, blockages, cut spacing and clock isolation.
A shared corner alone cannot connect two conductors.

The encoded plan is limited to 2 MiB, 512 placements across all roles,
512 symmetry pairs, 2,048 routes, 4,096 segments in total, 1,024 vias and
256 pins. Registration supports up to 2,048 nets, 128 routing layers,
128 via templates and 8,192 access, internal terminal metal and blockage boxes combined.

## Synthetic plan

This is the complete `plan` argument for the fictional site in
[the OA fixture](../tests/unit/test_personal_draw_oa.py). The two terminals
share net `N`. The second instance is mirrored, with its contact on `High`.
The `Jump` template joins the two wires. Use the current campaign's own
identifiers, constraints and target for any actual request.

```json
{
  "version": 1,
  "devices": [
    {"id": "A", "at": [4, 4], "orientation": "R0"},
    {"id": "B", "at": [36, 4], "orientation": "MY"}
  ],
  "dummies": [],
  "guards": [],
  "symmetry": [],
  "routes": [
    {"net": "N", "layer": "Low", "width": 2, "points": [[6, 6], [20, 6]]},
    {"net": "N", "layer": "High", "width": 2, "points": [[20, 6], [34, 6]]}
  ],
  "vias": [
    {"net": "N", "via": "Jump", "at": [20, 6]}
  ],
  "pins": [
    {"id": "Start", "net": "N", "layer": "Low", "box": [4, 4, 8, 8]},
    {"id": "Stop", "net": "N", "layer": "High", "box": [32, 4, 36, 8]}
  ]
}
```

For this fixture, `compile_plan` produces two instances, two pins and five
rectangles. Removing the via leaves the net open. The example exercises the
host checks only.

## Operator registration and evidence

Follow the [personal server setup and approval process](PERSONAL_VM.md).
The user explicitly enables `experimental_personal_vm` for the approved
campaign. Agree on the source cell, copy destinations and all limits in the
registration, including revisions, plan changes, checks, time and storage.
Wall time starts at the first submission. Repeated checks use
the check budget. Restarting the server preserves prior consumption.
Keep the returned spec, native captures, registration and journals private.

* Add `drawing` to the approved site. It holds the grid, outline, net classes,
  clock separation, layer rules, via templates, instance outlines, accesses,
  blockages, guard openings and membership, pins, symmetry and dummy pairs.
  Bind the same source, cell and rule pack as the report reader.
* Register `drawing_bindings` with `source_library`, `source_path`, `cell`,
  `source_sha256`, `pack_sha256`, `spec_sha256` and exact `variants` coverage.
  Each variant binds its kind, geometry digest and complete parameter digest.
  A child also requires a fixed layout digest, no mandatory failures and
  zero-count clean DRC and matching LVS reports for that layout with the
  registered pack, deck and runset digests.
* Freeze the grant, adapter and canonical site digest before enrollment.
  The journal records the drawing checker fingerprint. A changed
  registration or checker requires review and a fresh campaign. Every custom
  operation recompiles the bound plan. The adapter must enforce actual source
  and destination separation, exclusive creation, verified backups, resource
  limits and preservation of all earlier copies.

The adapter receives structured data through its private `execute` function.
The [campaign](../src/cadence_mcp_bridge/personal_campaign.py) requires
independent `saved` and `reopened` observations, distinct session digests,
matching saved and reopened layout digests and measured master evidence.
Both inventories must match the compiled instances, rectangles and pins by
ID. Missing, extra, duplicate or changed objects stop the operation. Each
verification binds the same source, revision, layout, pack, deck and runset.
Unsupported or incomplete reports cannot qualify a revision.

### Child connections

For every child occurrence, each master terminal needs at least one routed
access window. Windows of one terminal must all name the same parent net.
Two different terminals may connect to a single net. Register the mapping
per occurrence, so repeated uses of one child may have different connections.
A reused child keeps the same local outline, contact windows, internal terminal
metal and obstructions.
The renderer validates the geometry digest during registration and again
before creating the copy. Two names for one native cell must agree on its
revision and geometry.

A qualified child may have a native outline between placement grid lines.
In that case the operator can register `measured_box` on the child entry
in `drawing_oa.variants`. Use the observed local bounds in integer database
units for both this field and the geometry digest. The device `box` must be
the smallest enclosing grid rectangle, rounding lower edges down and upper
edges up. Placement reserves that rectangle. All pin windows and terminal
metal must be on grid inside the measured outline. Both native sessions
compare the exact transformed outline. A plan cannot supply or override
these measurements.

A child wire often continues behind its pin. Marking the entire wire as a
blockage would obstruct the pin itself. The operator can supply a nonempty
`terminal_metal` list on a registered child device. Each entry has exactly
`terminal`, `layer` and a local `box`. The terminal determines the net for
each occurrence. Use measured shapes from the qualified child revision.
Every component must reach an actual access window for that terminal on
the same layer by overlap or a shared edge. Keep unrelated shapes and cuts
in `blockages`. The agent cannot supply either list in a drawing plan.

The checker includes these rectangles in short, spacing, blockage and
clock isolation checks. Separate islands on one layer must still meet
the registered gap even when a different layer connects them. Internal
metal cannot bridge a missing parent route, land a via, cover a parent
pin or satisfy the parent minimum area. The renderer creates no duplicate
metal, and the parent area metric excludes these internal rectangles.

In each observation, the adapter supplies `masters[instance].connections`
as a map from the observed child terminal name to the parent net name,
alongside `geometry_sha256`, `parameters_sha256` and `layout_sha256`.
Measure the selected master revision and its dependencies independently in
each session. Copying the registered digest into an observation would miss
a changed master with the same outline and pins.

The native renderer creates one connection per child terminal on the new
parent copy. Drawings with children use frame version 2, with one
`DOA_C|instance|terminal|parent_net` row per connection. Both programs read
the instance terminals and resolve the actual child terminal and parent net
objects. Compare the captured rows and the independent mapping in both
sessions. Reject an old frame, missing links or stale child evidence.
Flat drawings keep version 1. The client plan format stays unchanged.
The parent still needs its own physical verification and placement checks.

### Registered capacitor arrays

The operator can register `drawing.arrays` for matched groups of identical
two-terminal units. This optional constraint uses ordinary individual placements.
The client still supplies the same eight fields. It places every active unit in
`devices` and each required border unit in `dummies`. The checker chooses no
sites or nets on the client's behalf.

The [wired synthetic example](../tests/unit/test_personal_draw_array_integration.py)
has two groups of two units. Place one group on each diagonal. This fragment
belongs in the **operator's** drawing registration.

```json
{
  "arrays": {
    "Bank": {
      "rows": 2,
      "columns": 2,
      "pitch": [32, 32],
      "terminals": ["Hi", "Lo"],
      "orientation": "same",
      "unit_value": 3,
      "groups": {
        "A": {"members": ["A1", "A2"], "nets": ["NA", "G"], "total": 6},
        "B": {"members": ["B1", "B2"], "nets": ["NB", "G"], "total": 6}
      },
      "border": null
    }
  }
}
```

* Use at least two groups and one fixed primitive variant. Register identical
  local boxes, terminal windows and blockages for the units. Match each
  ordered terminal to its corresponding net. The two active nets must differ.
  Express every value in a common integer unit selected at the site.
  Each group total must equal its count times `unit_value`. Both fields are
  positive integers up to 100,000,000. The operator must independently verify
  the unit value and group totals against the source and device data.
* Rows and columns describe the filled active grid. Pitch is the distance
  between adjacent box centers in x and y, in DBU. The client may translate
  the array inside the outline. Every group must share the array center and
  occupy opposite sites in pairs. With `same`, all active orientations agree
  and an odd-by-odd grid admits one central unit. With `opposite`, each mate
  must be turned by 180 degrees and no central unit is allowed.
* Choose `border: null` explicitly only for a design approved without a ring.
  For a full one-unit ring, supply a `border` object with `members` listing
  every dummy ID including the four corners and `nets` specifying both
  terminations in plate order. All dummies use one separate fixed macro of the
  same size. The same orientation policy applies within the ring. Keep members
  distinct across arrays and row dummy pairs. Allow at most 256 sites per array
  including the ring. Keep other devices out of the array envelope. A guard
  may enclose the whole array.

Preview reports `placement.arrays` with counts and doubled DBU centers
so that half-unit offsets are exact. Each group's `registered_total` is the
registered unit value multiplied by the verified member count. It represents
the declared nominal quantity. `opposite_pairs` includes border pairs.
The maximum permitted center difference is zero. The save and independent
reopen checks compare every member's identity, pose and registered master
evidence with the compiled inventory. This establishes geometric balance using
box centers. Effective plate centers, electrical matching and parasitic balance
require separate evidence. Connectivity, DRC and LVS still run for the cell.

### Parallel capacitor comparisons

For a registered array, an operator may set `reports.parallel_area_model`
to the exact local device label in the comparison log. A synthetic label
is `DemoCap`. Omit the field when the comparator emits no area reductions.
The drawing request cannot select the model. All active array members
must use the same registered variant because the log omits group identity.
The reader caps the combined total at 256 possible merges per side.

For a parent with separate loads and a qualified array child, the operator
can register `drawing_bindings.parallel_areas` in the signed-off site.
The [synthetic parent example](../tests/unit/test_personal_draw_parallel.py)
shows the fields. Bind the original schematic digest, the device model,
and the two electrode names in schematic order. Record each source unit
once with its physical member, parent occurrence (null for a direct load),
ordered parent nets and parameter digest. Each array occurrence must also
provide its original site, the site digest, the qualified layout digest and
the current matching LVS report digest. Check these against the actual
retained child and the same decks and options before signing the parent site.

The reader accounts separately for each owner, native geometry and ordered
pair of nets. It requires complete coverage of direct units of that model
and the registered child banks. Only a single array level with distinct,
externally accessible electrode nets and no dummy border is supported here.
The model label must match the native cell name. This mode cannot be mixed
with an array defined directly in the parent. The drawing request cannot
supply this inventory or select a merge count. A log with no instance names
cannot identify which member participated in a particular merge.

The reader accepts an area reduction only inside the top-cell comparison
when the log and both native files agree on a match. Each group needs two
positive input areas and a result equal to their exact sum with multiplicity
one. For a group of N members, at most N − 1 merges per side contribute to
the limit. Unknown models, rounded sums that cannot be verified, misplaced
records and incomplete groups stop acceptance. A verified area sum gives
no measurement of effective capacitance or coupling.

### Optional ground contact enclosures

The operator may add `enclosures` to a registered `drawing.vias` template.
Omit the field for a conventional three-rectangle via. For example, the
[synthetic enclosure fixture](../tests/unit/test_personal_draw_enclosures.py)
sets the role of `N` to `ground` and adds this field to `Jump`.

```json
{
  "enclosures": [
    {"layer": "DemoFoil", "box": [-3, -3, 3, 3], "space": 2, "net": "N"},
    {"layer": "Border", "box": [-4, -4, 4, 4], "space": 3, "net": "N"}
  ]
}
```

Register one or two masks on distinct layers. Each local grid-aligned
rectangle must contain the entire bottom pad. All entries in one template
must name the same registered ground net. Keep the mask layers out of
`drawing.layers` and all `cut_layer` fields. Map each mask to a dedicated
physical layer in `drawing_oa.layers` when using the OA renderer.

The client still submits only `net`, `via` and `at`. At the selected origin
the compiler emits `V0_enclosure0` and, when present, `V0_enclosure1` after
the first via's cut. Each carries the ground net for identification.
Masks contribute no conductor area, electrical connections or additional
cuts. Both landings still require real conductor contact. The larger of the
two positive integer `space` values determines minimum same-layer spacing,
even on the same net. Each mask also needs its own spacing from registered
instance blockages on that layer.

The physical identity includes each mask footprint. Save and independent
reopen must match the exact tagged rectangles. Register report rules for
these layers as needed. Local geometry checks cover the declared boxes and
clearances only. Process qualification still requires independent DRC and LVS.

### Dedicated substrate contact

For a ground port whose only physical endpoint is a substrate contact, the
operator can add this field to `drawing`. The
[synthetic fixture](../tests/unit/test_personal_draw_substrate.py) shows
the complete registration and plan.

```json
{
  "substrate_contact": {"pin": "Ref", "via": "Body"}
}
```

Register one `inputOutput` pin named after its `ground` net. Its only allowed
layer is the upper layer of the selected via. No instance terminal or other
pin may share this net. The via needs one or two enclosures bound to the
same net. Refresh the drawing specification digest after registration changes.
The client plan keeps its eight fields.

Place exactly one via on this net using the registered template name.
Its expanded geometry must identify that template uniquely. A second
template with the same pads, cut and mask footprints on the same layers
remains ambiguous even if it lists the two enclosures in reverse order.
The selected template still fixes the order and IDs of the expanded masks.
Use one lower wire that covers the entire bottom pad and fits inside every enclosure.
At least one upper wire must cover the entire top pad. All conductors on
the net must connect, and metal must fully cover the pin.

Only this qualified stack supplies a second endpoint for the ground port.
The instance terminal count stays unchanged. Omitting the declaration
preserves the ordinary endpoint checks. Both the saved inventory and the
independent reopen must match the plan. These checks establish the declared
geometry and connectivity. Substrate behavior still requires process-specific
verification.

### Optional OA renderer

An operator can use
[`personal_draw_oa.render(site, plan, rev)`](../src/cadence_mcp_bridge/personal_draw_oa.py)
inside the reviewed adapter. Register `drawing_oa` locally with a prebound
`technology`, a `libraries` map for source, technology and masters, a
one-to-one `layers` map including cuts and enclosures, and `variants`.
Each variant specifies
`library`, `cell`, terminal `purpose` and `parameters`. Fixed PCells require
the complete typed list. Plain children and guard or dummy macros use an
empty list. Children also bind `layout_sha256`.

Use `personal_registration.sha` over the name-sorted list of typed parameter
records for `parameters_sha256`. For `geometry_sha256`, hash the object with
`library`, `cell`, `kind`, `scale`, local `box` and `terminals`. Sort the
terminal rows lexicographically as
`[terminal, physicalLayer, purpose, xLow, yLow, xHigh, yHigh]`.

Some PCells store both effective master parameters and a subset as typed
properties on each instance. Measure both inventories in an isolated view.
For these primitives, the operator may register `instance_properties` as the
exact list of parameter names also stored on the instance. Compute
`parameters_sha256` over an object with `parameters` (the complete name-sorted
list) and `instance_properties` (sorted names). Only this explicit profile
allows an empty string default. Both inventories must agree on name, type
and value. The renderer checks every master parameter and every instance
property before saving and again after reopening. Without this field the
original digest applies and the instance must have no separate properties.

For a measured float that the usual scaled integer cannot preserve, retain
the native 17-significant-digit observation (`%.17g`) in the parameter
record. The operator must confirm the value and type independently. The
renderer accepts a canonical round-trip spelling within its numeric and
literal bounds. It emits a plain decimal float literal and checks the value
on the master and each applicable instance property. In the saved and
reopened records, a leading `g` identifies the round-trip text. Ordinary
scaled integers keep their existing representation. Reject missing rows,
changed digits, or a different type in either session.

If an existing terminal has additional rectangular faces on physical
layers outside the registered routing, cut and enclosure layers, the operator can
register them under the primitive's `nonrouting_pins`. Each entry has a
`terminal`, a physical `layer` and a local `box` inside the master bounds.
Include these faces in the sorted terminal rows for `geometry_sha256`.
They contribute to the observed geometry only. Keep every routable contact
in `access`. Neither field is accepted in a submitted plan.

The renderer returns a create program, a read-only reopen program and expected
inventory rows. Hold the exclusive reservation across the absence check and
creation. Run the programs in separate sessions. Compare the captured frames
with `check_frames(expected, saved, reopened)`. Both frames require
`complete` set to true, an empty `errors` list and the actual `lines` from
the corresponding session. Retain the independent file and session evidence.
The renderer supports rectangular contacts, explicit via rectangles, real
pins and labels with integer centers. Each program is limited to 1 MiB and
the inventory to 16,384 rows.

The [synthetic campaign](../tests/unit/test_personal_draw_campaign.py) uses
a simulated driver and report parser. The OA tests inspect generated programs
on the host. Native execution, process-specific rules, file identity and
physical verification require independent site qualification. The
`UNVERIFIED` current-capacity field records the lack of a capacity check.
