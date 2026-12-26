# Offline analog layout assembly

These Python modules plan geometry and compare independently observed records.
The caller supplies the design, approvals and measurements. The modules add
no MCP tools or CLI commands and perform no VM operations.

Existing personal VM protections remain in force for any separately authorized
work. They include explicit opt-in, approved targets, iteration, time and
storage limits, verified backups and preservation of originals and prior
revisions. Keep verification inputs fixed and use no waivers. A local result
grants no permission to write a layout or start a check.

## Register the inputs

Freeze the source revision, instance parameters, terminal connections, outline
and applicable technology. Use integer database units on the registered grids.
Supply the reviewed pin boxes, access points, layers, obstacle geometry, net
roles and routing rules. Ask for any missing inputs before planning.

Keep the approved registration and plan digests outside the records under
review. After a save, collect a separate reopen record for the same revision
and layout digest. Retrieve expected digests from the trusted journal.
Recomputing a hash from the submitted record alone cannot establish its origin.

## Choose a planning path

Each path uses the [channel router](../tests/unit/test_personal_channels.py).
The links lead to synthetic examples and failure cases. Register each net as
`signal`, `sensitive`, `clock` or `control`. The device, array, plate escape
and block integrations require a positive integer `sensitive_clock_spacing`
whenever a sensitive net shares the registration with a clock or control net.
The router applies clock clearance to both switching roles.

Check each channel wire against its layer's horizontal or vertical direction.
When comparing device, array or approved block routes, a reversed pair of wire
endpoints describes the same segment. Enumeration order may also change.
Splitting or merging segments, adding a duplicate or changing a via landing
changes the conductor inventory.

### Placed devices

1. Use [`personal_analog.plan_analog`](../tests/unit/test_personal_analog.py)
   with registered variants, anchors, mirror pairs, dummy connections and any
   guard opening. Require `report.passed`. Run `check_analog` on measured
   placements to check source identity, pin geometry, symmetry and enclosure.
2. For each transistor, supply the registered dimensions, multiplier, individual
   fingers and access bindings to
   [`personal_fingers.plan_fingers`](../tests/unit/test_personal_fingers.py).
   Require `check_fingers(...).readback_verified` for the reopened footprint.
3. For a rectangular guard, check the fixed placement and tap coverage as
   described below before routing. Retain the result for that revision only.
4. In [`personal_analog_routes`](../tests/unit/test_personal_analog_routes.py),
   bind a `RoutingSite` to a `FixedReadback` and independent `Trust` records
   covering the site, capture and individual devices. Call `plan_analog_routes`
   and retain `route_sha256(plan.route)` if a route exists. Require
   `check_analog_routes(...).ok` on a distinct routed revision linked to the
   fixed reopen receipt. This rechecks devices, physical contacts and route identity.

### Guard and tap coverage

In [`personal_guard`](../tests/unit/test_personal_guard.py), bind
`GuardRegistration` to the analog request, guard instance and saved revision.
Specify the region, net, potential and polarity. Register the active, implant
and metal bands, contact geometry, layer and object identities, protected areas
and separate distance limits.

Supply `GuardReadback` with linked save and reopen receipts, measured placements,
terminal layer, areas and **all** shapes in the region, including foreign
material. Call `check_guard` with independent `trusted_spec_sha256` and
`trusted_readback_sha256` digests. Require `GuardReport.passed`. The check
covers band continuity, corners, enclosure, terminal coverage and cut spacing.
It reports exact squared distances for cut spacing and for the farthest point
from a valid same-domain cut center across each protected area and the active
band. Distance at each point uses the nearest such center. An `unverified`
distance blocks acceptance. Geometry alone cannot establish resistance.

### Unit arrays

[`personal_array.plan_array`](../tests/unit/test_personal_array.py) pairs units
about a common center and fills the dummy border. Register the effective center,
unit value, plate connections and dummy terminations. Inspect the observed
group counts and weighted centroids from `check_reopened`. An unavailable
centroid difference means the measurement is incomplete.

[`personal_array_routes.plan_array_routes`](../tests/unit/test_personal_array_routes.py)
takes a pinned registration with explicit polarity, a contact for every terminal
including dummies, and external ports for every net. Its `check_reopened`
requires trusted plan, saved layout and readback digests. Require `Review.ok`
so both geometry checks, the binding comparison and the route inventory agree.

### Upper plate access

Use [`personal_port_escape`](../tests/unit/test_personal_port_escape.py) before
channel planning when a passive plate sits immediately above the upper channel
layer. Bind `Registration` to the revision, rule pack, grids, layers and via
rules. Pin **every** net and role in `Registration.nets`, including nets that
only use the channel. The `Inventory` must include all relevant obstacles.
Each `Escape` supplies a plate, a straight stub from plate access to pad access,
a cut layer, all cuts and the channel pad. This path checks explicit drops.
It provides no upper-layer router or automatic connection to a unit array.

1. Call `plan_escape` with `trusted_registration_sha256`. It checks access,
   stub direction, enclosure and width-dependent cut count and spacing. Use the
   returned `Contacts` as `contacts` below. Supply only the additional channel
   ports and obstacles. The bound calls retain the pads, projected cut
   keepouts and barriers beneath plates.
2. Call `check_reopened` with the same registration pin, a measured `Inventory`,
   a `ReopenRecord` binding its projection to the registered revision and
   `trusted_readback_sha256`. Use its returned `Contacts` as `measured`.
   Supply the full set of independently measured channel ports, including
   every escape pad, when checking the observed route.

```python
def plan_drop(contacts, other_ports, other_obstacles):
    plan = contacts.plan_channels(other_ports, obstacles=other_obstacles)
    if plan.route is None:
        raise ValueError(plan.reason)
    return plan.route


def review_drop(
    measured, observed_route, other_ports, all_measured_ports, other_obstacles
):
    review = measured.check_channels(
        observed_route,
        other_ports,
        observed_ports=all_measured_ports,
        obstacles=other_obstacles,
    )
    if not review.ok:
        raise ValueError(review.findings)
    return review
```

Both calls check sensitive-net isolation against the upper plates and stubs,
including channel wires, ports and via landings on either layer. A conflict
can reject the entire candidate. Direct `Contacts.ports` access is available
only when every escape pad is an ordinary `signal`. Use the bound calls to
preserve upper-metal checks. `check_channels` reviews geometry and connectivity
without establishing equality to a previously approved route.

### Approved blocks

1. In [`personal_hierarchy`](../tests/unit/test_personal_hierarchy.py), provide
   the root, exact child revisions and a `ChildApproval` for each referenced
   revision. Pin approved record digests and the verification policy in
   `HierarchyTrust`. The `verification_fingerprint` binds the technology, shared
   DRC and LVS profiles and required-check policy. Admission separately checks
   the revision binding, layout digest, top and schematic identity. Each child
   needs independent reopen evidence, clean DRC, matching LVS and no required
   violations. Reusing a report across revisions or stages fails admission.
   A leaf's `readback.projection_sha256` must equal its `CellDefinition.sha256`.
   An assembled child's receipt must pin its complete `HierarchyImage.sha256`
   in **that child's own coordinates**, including technology and descendants.
   Reuse the original receipt verified by `compare_reopened`. Admission rebuilds
   that local image before accepting the child.
2. Call `assemble_hierarchy`, retain the plan digest and use `compare_reopened`
   with the observed hierarchy image and trusted parent receipt. The comparison
   covers nested occurrences, transforms, boundaries and ports. Assembly
   rejects same-layer contact between different resolved nets, including edge
   and corner contact across sibling subtrees. Cell boundaries may abut.
3. Supply [`personal_block_routes.BlockRoutes`](../tests/unit/test_personal_block_routes.py)
   with the verified inputs and an independently pinned `BlockRegistration`
   for the same plan and technology. Register local access, layer, purpose and
   local-to-root net bindings for top and direct child ports. Routing uses world
   coordinates and blocks child interiors except for reviewed edge openings.
4. For a feasibility check use `plan_channels()`. For a candidate to approve,
   reserve a fresh revision ID and call `approval_plan(revision_id=...)`.
   Retain the approved `BlockRoutingPlan.sha256` independently before writing.
   The target is a child of the verified fixed layout.
5. Capture a `BlockRoutingImage` containing the routing plan digest, remeasured
   hierarchy, all exposed channel ports and actual route. The hierarchy must
   match the fixed image except for the root revision binding. Record its
   hierarchy projection in a fresh `ReopenRecord`. The outer
   `BlockRoutingReadback` carries that record, the digest of the full routing
   image and the fixed reopen receipt digest as the routed save's predecessor.
6. Call `check_approved` with independent routing plan, image and readback pins.
   It checks both planned and measured routes for connectivity and geometry,
   then compares conductors without replanning. A mismatch raises `ValueError`.
   Success returns `VerifiedBlockRouting`.

`BlockRoutes.check_reopened` alone checks observed electrical geometry, ports,
registered access and the physical grid. A connected route with merged
segments can pass it and still fail `check_approved`.

## Synthetic example

With the checkout's `src` and `tests/unit` on the Python import path and test
dependencies available, use the block test's fixture helpers. These synthetic
sources stand in for the independent approval, measurement and receipt records.
For external inputs, fetch the three trusted digests separately.

```python
from test_personal_block_routes import _fixture, _measured, _receipt

blocks = _fixture()
plan = blocks.approval_plan(revision_id="wired")
plan_pin = plan.sha256
image = _measured(plan_pin)
image_pin = image.sha256
receipt = _receipt(image)
receipt_pin = receipt.sha256

verified = blocks.check_approved(
    plan,
    image,
    receipt,
    trusted_routing_plan_sha256=plan_pin,
    trusted_routing_image_sha256=image_pin,
    trusted_routing_readback_sha256=receipt_pin,
)
assert verified.revision == receipt.hierarchy_readback.reopened
```

## Interpret results

`personal_channels.plan_channels` searches a pair of orthogonal layers in
fixed order under a state limit. A blocked search or an exhausted budget
yields no partial route. Preserve the reason and findings. Stop on a rejected
registration or stale receipt.

The synthetic tests exercise supplied projections. The caller must establish
that the observation covers the full region and all relevant layers. Matching
digests cannot reveal material omitted from both registration and observation.

Channel review checks connectivity, metal, via landings, spacing and obstacles.
It reports centerline lengths and via counts. A successful local review cannot
establish current capacity, approve a new revision or establish parent DRC or
LVS status.
