# Device labels before and after

The left panel uses the previous [review build](https://github.com/Phjrab/cadence-mcp-bridge/commit/e21a37323eed27fd554dc1dd0346b270f0dd8784) (v4). The right panel uses the new grouped labels (v5). See also the [original spacing comparison](../README.md).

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
| [common-source](common-source.svg) | 6.8 → 13.7 | below |
| [common-source-r2](common-source-r2.svg) | 6.8 → 13.7 | below |
| [common-source-r3](common-source-r3.svg) | 7.1 → 14.2 | below |
| [current-mirror](current-mirror.svg) | 5.5 → 10.6 | below |
| [track-hold](track-hold.svg) | 7.0 → 14.0 | above, below |
| [track-hold-r2](track-hold-r2.svg) | 7.0 → 14.0 | above, below |

| Public sheet | Max pitch | MOS frame (px) | D–S (px) | R frame (px) | C frame (px) | Drawing | Canvas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [common-source](common-source.svg) | 1.38× → 1.38× | 136.6×75.1 → 136.6×75.1 | 41.0 → 41.0 | 157.1×54.6 → 157.1×54.6 | 157.1×54.6 → 157.1×54.6 | 7.26% → 6.97% | 4.89% → 4.89% |
| [common-source-r2](common-source-r2.svg) | 1.38× → 1.38× | 136.6×75.1 → 136.6×75.1 | 41.0 → 41.0 | 157.1×54.6 → 157.1×54.6 | 157.1×54.6 → 157.1×54.6 | 7.26% → 6.97% | 4.89% → 4.89% |
| [common-source-r3](common-source-r3.svg) | 1.25× → 1.25× | 141.7×77.9 → 141.7×77.9 | 42.5 → 42.5 | 162.9×56.7 → 162.9×56.7 | 162.9×56.7 → 162.9×56.7 | 7.53% → 7.23% | 5.26% → 5.26% |
| [current-mirror](current-mirror.svg) | 1.25× → 1.40× | 110.7×60.9 → 106.0×58.3 | 33.2 → 31.8 | — | — | 9.45% → 8.88% | 3.60% → 3.31% |
| [track-hold](track-hold.svg) | 1.23× → 1.23× | 140.4×77.2 → 140.4×77.2 | 42.1 → 42.1 | — | 161.4×56.1 → 161.4×56.1 | 7.60% → 7.60% | 5.48% → 5.48% |
| [track-hold-r2](track-hold-r2.svg) | 1.23× → 1.23× | 140.4×77.2 → 140.4×77.2 | 42.1 → 42.1 | — | 161.4×56.1 → 161.4×56.1 | 7.60% → 7.60% | 5.48% → 5.48% |
| [repeated-bridge](repeated-bridge.svg) | 1.09× → 1.09× | — | — | 161.4×56.1 → 161.4×56.1 | — | 9.47% → 8.81% | 4.85% → 4.85% |
| [repeated-bridge / array](repeated-bridge-array.svg) | 1.46× → 1.46× | — | — | 145.5×50.6 → 144.2×50.2 | — | 1.37% → 1.36% | 1.31% → 1.29% |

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
