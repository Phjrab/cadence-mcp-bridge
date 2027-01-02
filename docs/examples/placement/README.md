# Schematic placement comparison

Compare the original v3 geometry with the current v5 placement. For the change from v4, see [name and W/L placement](labels/README.md).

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
| [common-source](common-source.svg) | 4.1 → 13.7 | below |
| [common-source-r2](common-source-r2.svg) | 4.1 → 13.7 | below |
| [common-source-r3](common-source-r3.svg) | 4.2 → 14.2 | below |
| [current-mirror](current-mirror.svg) | 3.0 → 10.6 | below |
| [track-hold](track-hold.svg) | 4.1 → 14.0 | above, below |
| [track-hold-r2](track-hold-r2.svg) | 4.1 → 14.0 | above, below |

| Public sheet | Max pitch | MOS frame (px) | D–S (px) | R frame (px) | C frame (px) | Drawing | Canvas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [common-source](common-source.svg) | 3.23× → 1.38× | 81.5×44.8 → 136.6×75.1 | 24.5 → 41.0 | 93.7×32.6 → 157.1×54.6 | 93.7×32.6 → 157.1×54.6 | 3.55% → 6.97% | 1.74% → 4.89% |
| [common-source-r2](common-source-r2.svg) | 3.23× → 1.38× | 81.5×44.8 → 136.6×75.1 | 24.5 → 41.0 | 93.7×32.6 → 157.1×54.6 | 93.7×32.6 → 157.1×54.6 | 3.55% → 6.97% | 1.74% → 4.89% |
| [common-source-r3](common-source-r3.svg) | 3.10× → 1.25× | 83.3×45.8 → 141.7×77.9 | 25.0 → 42.5 | 95.8×33.3 → 162.9×56.7 | 95.8×33.3 → 162.9×56.7 | 3.63% → 7.23% | 1.82% → 5.26% |
| [current-mirror](current-mirror.svg) | 3.00× → 1.40× | 59.5×32.7 → 106.0×58.3 | 17.8 → 31.8 | — | — | 5.28% → 8.88% | 1.04% → 3.31% |
| [track-hold](track-hold.svg) | 3.08× → 1.23× | 82.4×45.3 → 140.4×77.2 | 24.7 → 42.1 | — | 94.8×33.0 → 161.4×56.1 | 3.85% → 7.60% | 1.89% → 5.48% |
| [track-hold-r2](track-hold-r2.svg) | 3.08× → 1.23× | 82.4×45.3 → 140.4×77.2 | 24.7 → 42.1 | — | 94.8×33.0 → 161.4×56.1 | 3.85% → 7.60% | 1.89% → 5.48% |
| [repeated-bridge](repeated-bridge.svg) | 2.48× → 1.09× | — | — | 96.9×33.7 → 161.4×56.1 | — | 4.14% → 8.81% | 1.75% → 4.85% |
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
