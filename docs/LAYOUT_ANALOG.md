# Analog placement and routing review

Keep this review with the floorplan and repeat it on every predicted and reopened revision. Use the [analog-layout skill](../.agents/skills/analog-layout/SKILL.md) together with the [owned editor](LAYOUT_OWNED_EDITS.md). An audit measures design intent independently of DRC and LVS.

## Inputs before placement

Use the existing [floorplan](schemas/layout-floorplan-v1.schema.json) for the source, outline, geometry scale and rails. Attach an `AnalogFloorplan` as a separate record in the approved placement bundle. The v1 document and its hash remain intact. Use the same object IDs across revisions. Record every matching group, sensitive net, clock net, port and body connection. An empty collection is an explicit design decision. Ask for missing groups, net classifications, worst-case currents or design constraints before planning.

Assign a route to each conductor, with its net and absolute design current in integer nA. Split branches at current changes and identify a transition by its registered via variant and the IDs of the vias sharing its load. List a transition even if every via is currently missing. Use null only when there is no transition. Keep PCell, tap, well and guard identifiers traceable to the reviewed geometry. Electrical device changes are outside the correction loop.

Load physical limits from the operator's private [rule pack](LAYOUT_RULE_PACK.md). The companion `Limits` file contains the pack digest, directions, current capacities, thresholds and guard policy. Use `read_limits` with the separately approved file digest and pack hash. Verify units and operating conditions against the original sources, including temperature, duty cycle and via sharing. A conditional rule that has no supported projection blocks the affected route. The synthetic examples exercise arbitrary coordinates and capacities.

## Explicitly limited inverter exercise

The standard policy is `required`. A separately scoped inverter exercise with no sensitive or clock nets can select `inverter_geometry_only` before enrollment. Keep every unmeasured current and unused capacity as `UNVERIFIED`. This mode never certifies current capacity. The analog result reports `current_capacity=UNVERIFIED` even on a clean final pair. Minimum conductor width and the explicitly reviewed minimum number of vias at each transition still apply. Require a reviewed variant with the correct cut geometry, spacing and enclosure, and independently check the applicable deck. A conditional multi-cut requirement that cannot be resolved blocks placement. No MCP edit can change policies. Other block types require explicit current data.

## What is measured

| Scope | Required | Advisory |
| --- | --- | --- |
| All blocks | Horizontal supply and return above and below devices. Check registered well coverage, body reference, tap distance, pin names, positions and conductor attachment. Require a closed rectangular guard when the private policy calls for one. | Signal flow from input to output, metal direction preferences and optional guards. |
| Conductors | For each current, take the greater of the minimum width and the capacity-based width rounded up. Divide current by per-via capacity and round up. Require a usable via on both declared layers for a transition even at zero design current. | Count segments routed against each layer's preferred direction. |
| Sensitive signals | Limit total Manhattan length including branch and landing geometry. Check minimum projected edge distance to each clock over all occupied segments. | Review shielding, common return and coupling in context. |
| Inverter and transmission gate | Apply the basic rows above. | No matching group required. |
| Comparator and OTA | Add equal footprints, measured orientation, mirrored centers and explicit dummy inventory. Require shared centroids when declared. | Show the center difference even for a simple mirror pair. |
| Capacitor array | Add a complete, evenly pitched lattice of equal unit footprints and a shared centroid. Preserve the order of mirror pairs and peripheral dummies. | Inspect perimeter effects and identical contact environments. |

For corresponding centers, mirror error is the largest Euclidean distance between a reflected center and its partner. Centroid distance uses the arithmetic means of the two sets of equal units. A rectangular route contributes its long dimension to the length. Distance is edge to edge in the layout plane. All coordinates and lengths use DBU. Width and via capacities use integer ceiling division. Report individual measurements, their comparison operators, applicable limits and both failure lists.

The [checker](../src/cadence_mcp_bridge/layout_analog.py) uses the inventory and declared net associations. Confirm real terminal identity, substrate contact, via enclosure, continuity and guard effectiveness with independent inspection and the approved verification flow. It does not infer electromigration limits, parasitic coupling or electrical equivalence. The native editor currently supports R0. The offline audit also accepts explicit observed orientations for imported examples.

## Synthetic review

![Synthetic before and after audit with geometry, measured values and limits](examples/layout/synthetic-analog-review.svg)

The [faulty array](examples/layout/synthetic-analog-bad.json) displaces a unit, reverses its recorded orientation, omits a dummy, narrows and lengthens a signal, omits a via and moves a clock closer. The displaced unit affects mirror error, centroid and lattice. The [corrected array](examples/layout/synthetic-analog-fixed.json) uses the same intent and limits. These are two independent input examples. A repair run cannot change device identity to insert a dummy.

Reproduce the figure with `python tests/unit/analog_layout_example.py` in the development environment. Run `python -m pytest tests/unit/test_layout_analog.py` to compare measured values, the generated figure, the reviewed examples and rejection of unknown inputs.
