# Edits on new, owned revisions

This is an opt-in Python planning and native program generation component.
Existing [v2](LAYOUT_EDIT_V2.md) requests, permissions and worker assets retain
their current meanings. Synthetic tests exercise the planner, emitted programs
and independent readback frames. Native API qualification is pending.

## Edit contract

The service starts with an empty inventory and retains each complete inventory
it produced. It calls `apply_edits(before, edits, catalog, repair=...)` from
`cadence_mcp_bridge.layout_owned`. Each batch contains 1–64 operations and the
result has at most 512 objects. All lengths are integer database units (DBU).
Use the registered grid. Object IDs are logical identifiers scoped to the
owned history. Keep the catalog, previous inventory, repair mode and destination
under server control.

| Operation | Fields and checks |
| --- | --- |
| `add` | Supply a new `item` with a unique `object_id` and the fields below. |
| `move` | Supply an existing `object_id` and a relative `delta` of two integers. |
| `resize` | Replace a rectangle's `box`, a path's `width` and/or `points`, or the registered `variant` of a via or device. |
| `delete` | Remove this `object_id` from the proposed inventory. Its earlier revision is retained. |

| Item kind | Fields |
| --- | --- |
| `rect` | `layer` and `box` ordered as lower x, lower y, upper x, upper y. |
| `path` | `layer`, `width` and 2–64 Manhattan `points` with alternating axes. Ends are flush. The half-width must be on grid. |
| `via` | `at` and the `variant` of an observed default via. Resize can select another registered default connecting the same ordered layer pair. |
| `device` | `at` and `variant` for a specific registered schematic instance. Place at most one variant per instance. |
| `label` | An approved pin `name`, `layer` and `at` on a rectangle or path. The label purpose is fixed per layer. Pin names are unique. |

A rectangle and its pin label may move together. The service checks the final
inventory for unbound labels. Labels place text for extraction and do not
create OA net or terminal records. The verification profile must recognize
the selected layer and label purpose. Vias, PCells and labels use R0.

During initial planning, a device may switch among registered variants
for the same schematic instance. The native renderer requires the selected
master, footprint and numeric parameters, and checks the live effective
schematic CDF before writing. A different electrical size cannot override
that CDF. After verification starts, repair allows device translation only.
It rejects placement, deletion and variant changes, including a delete and
replacement in one batch.

The following fictional batch assumes an observed drawing layer and label
purpose, an approved pin, and geometry meeting the catalog width and grid.

```json
[
  {"kind":"add","item":{"kind":"rect","object_id":"landing","layer":"Toy","box":[0,0,12,8]}},
  {"kind":"add","item":{"kind":"label","object_id":"mark","layer":"Toy","name":"IN","at":[6,4]}},
  {"kind":"move","object_id":"landing","delta":[4,0]},
  {"kind":"move","object_id":"mark","delta":[4,0]}
]
```

## Operator integration

1. Check the protected source, schematic, dependency trees, target bindings,
   materialization budget and [private rule pack](LAYOUT_RULE_PACK.md).
   Use `Catalog.check_pack(pack)` with the pinned pack. Bind the complete
   catalog, including pins, variant footprints and schematic CDFs, in the
   independently approved registration. Synthetic devices without CDFs
   cannot be materialized.
2. Reserve a fresh destination under the exclusive worker lock. Each revision
   occupies a separate owned library. Keep protected and earlier libraries
   inaccessible for writing. Keep the ordinary session library map in sync
   for retained views. Hold the lock across both launches.
3. Generate the closed program with `layout_owned_native.render_owned`. Run it
   once through the approved worker and check successful exit and
   `validate_saved`. It requires an absent target, creates the full inventory,
   tags logical IDs, saves and closes. An uncertain write consumes that slot.
4. In a second process use `render_owned(..., read_only=True)` and require
   successful exit plus `validate_reopen`. It checks the target, catalog and
   plan digest, exact geometry, label text, via definition, instance master,
   orientation, origin, footprint and typed submaster values. Unexpected
   objects, duplicate rows and incomplete frames fail. Recheck the protected
   trees before recording a verified revision. Keep all failed revisions.
5. Treat the frame as sensitive local data. A frame from a caller cannot
   establish custody. Run the registered verification checks separately.

Reproduce the synthetic planner and frame checks with
`python -m pytest tests/unit/test_layout_owned.py`. No test here launches a
Cadence process, writes a design, or establishes DRC or LVS evidence.
