# Electrical evidence and supported experiments

| Input | Electrical evidence required |
| --- | --- |
| GPDK090 NMOS and PMOS | The declared model, D/G/S/B terminal order, effective finger width and length, independently recorded junction areas and perimeters, multiplier and finger expressions. The supplied examples use nominal 1 V devices at 27 °C in section NN. |
| Resistor, capacitor and DC current source | An allowed analogLib master, a primitive CDF observation, named PLUS/MINUS nets and an SI value. The netlist comparison accepts equivalent decimal and engineering notation, including the native resistor spelling `10k`. |
| Voltage source | A fixed DC value, optional AC magnitude and phase, or a fixed pulse with explicit initial/final values, delay, period, width and both transition times. |
| Child instance | A declared child symbol and exact formal-to-actual net mapping, including its placement in the hierarchy. Native HNL may reorder named formals and their matching call arguments together. |
| DC operating point | One signed voltage per node or signed drain current per declared MOS, with its full instance path. The mirror has two simultaneously loaded output branches. DC sweeps require a different acquisition contract. |
| AC transfer | Complex output and reference voltages at an actual shared sweep frequency. The signed real ratio checks inversion. Magnitude ratios use the full complex quotient. |
| Transient | Complete original time coordinates shared across all selected signals. Window checks use every interior sample and linearly interpolate boundary values only within the declared maximum sampling gap. |
| Native result provenance | A site-authorized simulator receipt, used input, PSF tree identity and complete result-reader frame. A missing signal, absent solver result or unauthorized operation yields no physical measurement. |

The generic result reader supports voltage nodes throughout the declared hierarchy and `:id` on a DC MOS operating point. The local source declares a single model include, model section and at most one analysis of each supported kind. Alternate models, design-variable sweeps, different simulator control dialects, current probes on arbitrary branches, device noise and physical layout need additional implementations.

## Cases

Use `common-source-r2.json`, `current-mirror.json` and `track-hold-r2.json` for the initial three examples. The r2 benches have explicit unloaded measurement terminals on the observed output. The original common-source A1 retained the successful DUT save and the bench connectivity-check failure on a sense net with only one terminal. The earlier track-hold declaration has the same single-terminal structure. Original files and operation identities remain available for reproducing the host validation.

`repeated-bridge.json` is the independent fourth case. Its dimensions, the common-code freeze digest and four predeclared hierarchical DC windows are in `bridge-design-basis.md`. The two arms have the same internal net name and different drive voltages.

## Measurement and cost

The acquisition identity binds the circuit, saved signals and simulated conditions. Adjusting a metric interval or acceptance bounds over already acquired signals can reuse the original waveform. Keep the original acceptance report along with the revised result.

The operator records site calls and wall time for each completed stage. A stage wall time includes local verification and transport. An individual Spectre processing time requires its original simulator log. Provider-reported model, token and billing data may be recorded when available. A waveform byte count or an SSH call count measures a different resource.
