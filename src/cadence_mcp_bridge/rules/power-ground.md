# Supply and ground rules

Classify each supply and ground net explicitly. Register analog and digital loads
and the feed pin. Review return paths, narrow sections, vias, shared metal and
clock-related interference before accepting a drawing. Preserve the physical units.

For each rail report submitted Manhattan centerline length, minimum wire width
in DBU and via count. Inspect layer totals and shared segments. The geometric
trace follows single-feed trees through registered via centers and load access
centers. Missing domain data, off-center taps, multiple feeds or meshes can leave
sharing not_evaluated. Review those paths separately. Never infer isolation from
missing information.

Use only registered positive sheet resistance in ohms per square. A wire contributes
Rsheet × length / width. The segment sum counts submitted segments, including
overlaps. It excludes contact and via resistance, branch reduction, spreading,
temperature and current distribution. With partial layer data report only known
layer estimates. Do not claim an end-to-end resistance, IR drop, electromigration
limit or current capacity from these geometry measurements.
