# Schematic placement comparison

Compare the original v3 geometry with the current v6 placement. For the change from v4, see [name and W/L placement](labels/README.md). Review [all routed sheets](routing/README.md) for the change from v5.

Each panel uses a 758 × 740 pixel canvas. Open a comparison for full size.
The two host sketches use identical outlines, glyphs, note strings and scaling
rules. Only the placement profile changes. Blue shading marks
the measured grid bounds. The headers sit outside the canvas.

Values read **before → after**. Pitch is the largest gap between adjacent
column centers divided by the narrowest symbol width in those columns.
Device area sums MOS, resistor and capacitor frame areas. Drawing uses the
overview bounds including margins. Canvas uses the entire fixed viewport,
including letterboxing. D–S measures the distance between MOS contacts.
Only sheets containing these components appear in the table.

The new W/L text uses the same height as a resistor or capacitor value.
Each device name and its value share one clear rectangle beside, above
or below the symbol. The first table reports the smallest W/L height
in the overview. Smaller text can also be read in the block views.

| Sheet | W/L height (px) | Name and W/L location |
| --- | ---: | --- |
| [common-source](common-source.svg) | 4.1 → 14.2 | below |
| [common-source-r2](common-source-r2.svg) | 4.1 → 14.2 | below |
| [common-source-r3](common-source-r3.svg) | 4.2 → 14.2 | below |
| [current-mirror](current-mirror.svg) | 3.0 → 10.0 | below |
| [track-hold](track-hold.svg) | 4.1 → 14.2 | above, right |
| [track-hold-r2](track-hold-r2.svg) | 4.1 → 14.2 | above, right |

| Public sheet | Max pitch | MOS frame (px) | D–S (px) | R frame (px) | C frame (px) | Drawing | Canvas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [common-source](common-source.svg) | 3.23× → 1.25× | 81.5×44.8 → 141.7×77.9 | 24.5 → 42.5 | 93.7×32.6 → 162.9×56.7 | 93.7×32.6 → 162.9×56.7 | 3.55% → 7.23% | 1.74% → 5.26% |
| [common-source-r2](common-source-r2.svg) | 3.23× → 1.25× | 81.5×44.8 → 141.7×77.9 | 24.5 → 42.5 | 93.7×32.6 → 162.9×56.7 | 93.7×32.6 → 162.9×56.7 | 3.55% → 7.23% | 1.74% → 5.26% |
| [common-source-r3](common-source-r3.svg) | 3.10× → 1.25× | 83.3×45.8 → 141.7×77.9 | 25.0 → 42.5 | 95.8×33.3 → 162.9×56.7 | 95.8×33.3 → 162.9×56.7 | 3.63% → 7.23% | 1.82% → 5.26% |
| [current-mirror](current-mirror.svg) | 3.00× → 1.65× | 59.5×32.7 → 99.7×54.9 | 17.8 → 29.9 | — | — | 5.28% → 7.00% | 1.04% → 2.93% |
| [track-hold](track-hold.svg) | 3.08× → 1.23× | 82.4×45.3 → 141.7×77.9 | 24.7 → 42.5 | — | 94.8×33.0 → 162.9×56.7 | 3.85% → 7.29% | 1.89% → 5.58% |
| [track-hold-r2](track-hold-r2.svg) | 3.08× → 1.23× | 82.4×45.3 → 141.7×77.9 | 24.7 → 42.5 | — | 94.8×33.0 → 162.9×56.7 | 3.85% → 7.29% | 1.89% → 5.58% |
| [repeated-bridge](repeated-bridge.svg) | 2.48× → 1.61× | — | — | 96.9×33.7 → 145.3×50.5 | — | 4.14% → 8.07% | 1.75% → 3.93% |
| [repeated-bridge / array](repeated-bridge-array.svg) | 3.24× → 1.46× | — | — | 88.1×30.6 → 144.2×50.2 | — | 0.62% → 1.36% | 0.48% → 1.29% |

## Common source

![common-source comparison](common-source.svg)

## Current mirror

![current-mirror comparison](current-mirror.svg)

[Zoom into Branches](current-mirror-block-Branches.svg)

[Zoom into Reference](current-mirror-block-Reference.svg)

## Track hold

![track-hold comparison](track-hold.svg)

## Repeated bridge

![repeated-bridge comparison](repeated-bridge.svg)

Reproduce with `python scripts/compare-schematic-placement.py` from the checkout.
