# Documentation figures

These public synthetic examples use the same source files as the geometry
planner. The optional redraw arranges source and drain for reading, shows
body ties in the caption and marks distant gates with the corresponding
net name. Dots identify electrical junctions. The colors identify input
and bias labels, compensation devices or changes against a reference.

| Input | Devices | Device terminals including body | Ports | Unresolved | Inspection |
| --- | ---: | ---: | ---: | ---: | --- |
| [Inverter](../research/inverter.synthetic.json) | 2 | 8 | 4 | 0 | Upper PMOS bubble and inward arrow, lower NMOS outward arrow |
| [Common source](../generic-schematic/common-source.json) | 3 | 8 | 4 | 0 | Drain node reaches the load resistor and capacitor |
| [Current mirror](../generic-schematic/current-mirror.json) | 3 | 12 | 4 | 0 | First two gates face each other, third carries the reference tag |
| [Track and hold](../generic-schematic/track-hold.json) | 3 | 10 | 6 | 0 | Complementary gates and upper body tie, shared hold node |

## Inverter

[Default geometry](inverter-geometry.svg) follows the supplied master coordinates.
The diagram below follows the terminal names.

![Inverter polarity and body ties](inverter.svg)

## Common source

![Drain branch to resistor and capacitor](common-source.svg)

## Current mirror

![Three branches and reference gate tag](current-mirror.svg)

## Track and hold

![Complementary branches and hold capacitor](track-hold.svg)

## Reproduce a figure

Use the [inverter command](../../SCHEMATIC_READABILITY.md#documentation-preview).
For the other examples the input already includes its profile.

```powershell
python -m cadence_mcp_bridge.schematic_readability docs/examples/generic-schematic/common-source.json --preview-style documentation --preview-dir common-source-doc
```

The input digest covers the exact bytes, including line endings. These examples
use the repository's LF bytes. Check `documentation.drawing.json` for unresolved
connections and `values.json` for exact decimal values and input positions.
The SVG uses rounded display values. The tests compare these four files with
the renderer and check terminal nets, body ties, component directions, labels,
clearances and source values. A host figure supplies no native verification.
