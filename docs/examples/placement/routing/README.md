# Routing before and after

Open a sheet for equal 758 × 740 px views. The arrows compare
[the grouped labels build (v5)](https://github.com/Phjrab/cadence-mcp-bridge/commit/387115fab76fe8a77c4c2b883223b852c09a047b)
with the new routing (v6). The first count uses
[the build before the label change (v4)](https://github.com/Phjrab/cadence-mcp-bridge/commit/e21a37323eed27fd554dc1dd0346b270f0dd8784).
All three runs use identical public synthetic connections, symbols and stage slots.

| Public sheet | Crossings before labels (v4) | Crossings | Bends | Length (ticks) | Max pitch |
| --- | ---: | ---: | ---: | ---: | ---: |
| [common-source](common-source.svg) | 0 | 0 → 0 | 18 → 4 | 231 → 187 | 1.25× |
| [common-source / bench](common-source-bench.svg) | 0 | 0 → 0 | 3 → 3 | 38 → 38 | 1.41× |
| [common-source-r2](common-source-r2.svg) | 0 | 0 → 0 | 18 → 4 | 231 → 187 | 1.25× |
| [common-source-r2 / bench](common-source-r2-bench.svg) | 0 | 0 → 0 | 17 → 11 | 256 → 243 | 1.67× |
| [common-source-r3](common-source-r3.svg) | 0 | 0 → 0 | 7 → 4 | 192 → 187 | 1.25× |
| [common-source-r3 / bench](common-source-r3-bench.svg) | 0 | 0 → 0 | 17 → 11 | 256 → 243 | 1.67× |
| [current-mirror](current-mirror.svg) | 1 | 5 → 1 | 29 → 14 | 535 → 438 | 1.65× |
| [current-mirror / bench](current-mirror-bench.svg) | 0 | 0 → 0 | 7 → 7 | 139 → 139 | 1.43× |
| [track-hold](track-hold.svg) | 0 | 0 → 0 | 31 → 7 | 465 → 344 | 1.23× |
| [track-hold / bench](track-hold-bench.svg) | 0 | 0 → 0 | 11 → 11 | 254 → 254 | 1.41× |
| [track-hold-r2](track-hold-r2.svg) | 0 | 0 → 0 | 31 → 7 | 465 → 344 | 1.23× |
| [track-hold-r2 / bench](track-hold-r2-bench.svg) | 2 | 3 → 2 | 29 → 24 | 673 → 696 | 1.41× |
| [repeated-bridge](repeated-bridge.svg) | 0 | 0 → 0 | 15 → 5 | 198 → 131 | 1.61× |
| [repeated-bridge / array](repeated-bridge-array.svg) | 1 | 1 → 1 | 10 → 8 | 254 → 244 | 1.46× |
| [repeated-bridge / bench](repeated-bridge-bench.svg) | 0 | 0 → 0 | 8 → 6 | 91 → 91 | 1.70× |
| **All sheets** | 4 | **9 → 4** | **251 → 126** | **4278 → 3766** | 1.70× |

## How to read the results

A crossing is an intersection of independent nets. A bend is a two-edge
right angle on one net. Straight splits and three-way taps add no bends.
Length counts the horizontal and vertical grid ticks of each wire once,
including pin leads. Pitch uses the narrowest symbol of two neighboring
columns. See the [device sizes and coverage](../README.md).

The planner tries roomier columns before routing around captions. It compares
legal candidates by adding 72 ticks per crossing and 16 per bend to wire length.
A longer route can win when it removes enough crossings or turns. Only clear
headings next to a group member are shown. Omitting a heading leaves group
membership and block views intact.

## Current mirror

![Current mirror routing with the same name and value sizes](current-mirror.svg)

## Track and hold

![Track and hold with direct supply drops](track-hold.svg)

Reproduce with `python scripts/compare-schematic-placement.py` from the checkout.
