# Routed analog schematics

A research `Circuit` may carry a versioned `readability` profile. The ordinary generation path for owned MOS blocks and their benches uses this profile to draw real Virtuoso wires. Existing registrations retain their original definition and program identities. For new plans, [provide measured frames or choose label-only explicitly](DESIGN_DEFAULTS.md). Use a fresh owned revision for a new display plan.

New automatic plans use [adaptive placement](DESIGN_DEFAULTS.md#review-new-placement).
See the [equal-viewport examples](examples/placement/README.md) and
[route measurements](examples/placement/routing/README.md). The v6 planner
tries direct bulk ties and wider gaps before rerouting around device labels.
Headings only appear next to a member with enough room. Existing
readability versions retain their coordinates and display identities.

## Compile and review

From a checkout with the bridge installed, this synthetic inverter example creates a new full research definition, a machine-readable drawing and optional scaled previews. Use fresh output names.

```powershell
python -m cadence_mcp_bridge.schematic_readability docs/examples/research/inverter.synthetic.json docs/examples/research/inverter-readability.synthetic.json --cell Dut --output inverter-readable.json --drawing inverter-drawing.json --preview-dir inverter-preview
```

The profile groups instances by stage and assigns relative rows and columns. Origins and port positions then follow the observed R0 symbol bounds, contact centers, port sides and clearance. The synthetic geometry example is for host inspection. Native generation requires geometry evidence and checks actual bBoxes and pin centers against the plan before drawing and on reopen. For real OTA inputs, run the following after capturing the C1 reconciled geometry in its documented row format.

`definition.json` can be supplied to the normal research plan preparation with the original required evidence and bindings. `*.drawing.json` records R0 origins, ports, conductor centerlines, named islands, junctions, nonconnecting crossings, semantic digest and viewport extents. The overview and detailed SVGs use the same centerlines as the native writer. Rectangles in these host previews show symbol bounds. Native display uses the actual library symbols.

## Documentation preview

Geometry remains the default. Select `--preview-style documentation` to redraw
one sheet for a report. This host command reads the definition and profile and
writes only to a fresh preview directory. It needs no session, simulation or
netlist. The same option accepts v6 slots and earlier profiles.

```powershell
python -m cadence_mcp_bridge.schematic_readability docs/examples/research/inverter.synthetic.json docs/examples/research/inverter-readability.synthetic.json --cell Dut --preview-style documentation --preview-dir inverter-doc
```

The SVG header carries the input file’s SHA-256. Check `unverified` in `documentation.drawing.json` for omitted connections and `values.json` for exact values and sources. The renderer checks label bounds, 15-unit wire clearance and orthogonal segments. It writes a PNG when CairoSVG and Cairo are available and reports a skip otherwise.

Assign one branch per column and like roles to the same row. Use the slot groups `Tail` for a centered tail source, `Feedback` for the lower return and `Compensation` for accented passives. For a case with an embedded profile, omit the profile path to redraw its DUT. Input and bias tags share the accent. Add `--reference` with an earlier definition to highlight new instances and changes to parameters or terminal nets.

Read the source arrow outward at the bottom for NMOS and inward at the top for PMOS with a gate bubble. W/L uses two decimals in µm. An optional `branch_current_a` decimal string belongs to redraw input only. Redraws state body ties once in the caption and tag distant gates. Native plans retain measured contacts, explicit body wiring, device values and connected local trees. Only declared `label_nets` may use native islands.

Compare the [inverter geometry and four documentation examples](examples/documentation/README.md).
Inspect body ties, equal-name tags, terminal polarity and any unresolved
connections before using a figure. Only the ordinary geometry preview
represents planned native coordinates.

## What the checks observe

### Compact OTA and other analog cells

Overview estimates use the canvas size, actual D/S contact span, and instance-note height. The host SVG uses measured contact locations for its simplified MOS outlines. Its stage detail crops include the corresponding annotation lanes. Capture the reopened editor for actual color, text size and pixel visibility. Compare a differential-group detail and a whole-circuit overview at equal viewport sizes before and after editing. Keep separate records for saved OA checks, independently generated netlist equivalence and screen observations.

The planner treats symbols and conservative label extents as obstacles, reserves contact escapes, and routes local signals as connected Manhattan trees. Power, common bias and distant nets may have named islands. Every island must include a declared terminal and live label. A separate host graph check rejects orphan conductors, unnamed islands, shorts, ambiguous T contacts and positive-length overlaps. Crossings across different nets are legal only in the interiors of two perpendicular conductors.

The native writer creates the planned segments using `schCreateWire` and attaches their names with `schCreateWireLabel`. After `schCheck`, every terminal net must match the definition. The reader opens the saved view read-only, compares observed per-net horizontal and vertical coverage, physical labels, screen-independent symbol positions and pin centers. Collinear OA line splits and merges with identical electrical names preserve the coverage. Shorts, gaps, off-grid conductors and extra wire length fail. Existing effective Spectre-input comparison is a further independent check.

The viewport defaults to 1280×800 when screen dimensions are unavailable. The fit reserves a margin, caps small-design magnification by text size and emits group/device detail views for dense schematics. Large symbols can occupy multiple detail tiles at the legible scale. The extents and scaling live in the drawing artifact. A visible-session fit API and Cadence rendering require separate observation before a native screen presentation can be claimed.
