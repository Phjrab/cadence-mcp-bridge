# Two-arm resistor bridge with hierarchical observations

The common implementation was frozen at 2026-12-02 11:56:11 UTC. The freeze record SHA-256 is `56f91484509ff309695f920feb08dad14106482f0f1aa58af1edf40af0b53a7e`. This fourth case was defined afterwards. It reuses an identical three-resistor child twice and measures a node that is internal to each copy.

Each child consists of 2 kΩ from the input to the hidden tap, 1 kΩ from that tap to its output and 2 kΩ from its output to the common return. A 10 kΩ resistor joins the two outputs. DC sources drive the arms with 1.00 V and 0.25 V relative to the common return at 27 °C.

With output voltages (a,b) in volts and resistances expressed in kΩ, nodal balance gives ((a-1)/3+a/2+(a-b)/10=0) and ((b-0.25)/3+b/2+(b-a)/10=0). The predicted outputs are 0.370968 V and 0.129032 V. The predicted internal taps are 0.580645 V and 0.169355 V respectively. Each of the four DC measurements must fall within 1 mV of its predicted value. The tolerances and signs were chosen before measurement. Distinct stimuli make exchanging the identically named internal taps detectable.
