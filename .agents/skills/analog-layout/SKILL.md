---
name: analog-layout
description: Plan and audit analog IC layout geometry, matching, routing and pins before placement and after each correction. Use for physical inverter, transmission gate, comparator, OTA and capacitor array work.
---

Read the approved schematic and the registered floorplan. Use the [analog layout guide](../../../docs/LAYOUT_ANALOG.md) and the operator's local rule pack. Keep foundry material, real measurements and settings private.

1. Map each intended conductor to a stable object ID, protected net, worst-case current in nA and each required transition with its via IDs. List sensitive nets, clock nets and matching groups explicitly. Confirm polarity, pin access, layer directions, wells, body ties and isolation. Resolve facts from authorized observations. Ask for missing design choices and current bounds together. Blank data cannot be replaced by zero or by a process guess. Only use the explicitly enrolled geometry-only inverter scope when the user has excluded current checks. Report unverified capacity and enforce every geometric minimum.
2. Place power above devices and return below. Preserve signal flow and external pin locations. Keep clock wires away from the entire sensitive route, including landings. Check the capacity of each branch and transition independently. Group the return path with its signal and check that the body tap or ring actually reaches the intended supply.
3. Use the basic checks for inverters and transmission gates. For comparators and OTAs also pair matched units in mirror order, record the intended orientation and list real dummy sites. For capacitor arrays use equal units, a complete regular lattice and a shared centroid. Include dummies explicitly. Never add a device absent from the approved source.
4. Inspect the required and advisory metrics from `cadence_repair_plan`. Try a different geometry for any required failure. If no compatible solution exists, use `cadence_repair_stop` with `analog_conflict` and report the conflicting measurements. Check the independent reopen and both final reports on the same revision. Report actual values, limits, units and advisory findings separately from DRC and LVS. A clean electrical comparison cannot clear a required placement failure.

Never edit a rule, device size, schematic, run option, deck, waiver or approval to resolve a check. Synthetic examples are offline exercises. A skill supplies no execution authority.
