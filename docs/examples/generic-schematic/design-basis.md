# Initial GPDK090 cases

These three circuits are original bench designs for nominal NN, 27 °C and a 1 V supply. Their functional limits are engineering acceptance criteria fixed before simulation. The installed process supplies all transistor models. MOS geometry uses previously measured NMOS 1.5 µm and PMOS 3 µm total widths at L = 0.25 µm with one multiplier and one finger. Each manifest identifies the geometry-specific OA/CDF and model observations.

| Case | Experiment and rationale | Prespecified functional checks |
| --- | --- | --- |
| Resistively loaded common-source amplifier | One grounded-source NMOS, 10 kΩ load to 1 V, 100 fF at the drain. The 0.4 V bias is a starting value for this topology. A prior instance of the same geometry exhibited positive transconductance at VGS ≈ 0.448 V. | Drain between 0.10 and 0.98 V at DC, positive drain current. At 1 kHz the real part of output/input gain must be at most −1 V/V. The AC source has unit magnitude and zero phase. |
| Matched NMOS mirror | An independent 10 µA current source feeds the diode-connected reference. Two simultaneous matched output branches are held at 0.45 and 0.75 V. Their grounded bodies and common gate are explicit. The different drain voltages test finite output conductance. | Reference current between 9.5 and 10.5 µA. Each output/reference current ratio between 0.7 and 1.4. Both currents are signed drain-to-source MOS operating-point quantities. |
| CMOS transmission-gate sample and hold | Complementary clocks have 100 ns periods, 1 ns transitions and a 40 ns track plateau. The input changes from 0.2 to 0.8 V while the transmission gate is open. The held capacitor is 1 pF. | Track error ≤25 mV in the first and second track windows. Input ≥0.79 V during the intervening hold, sampled held voltage between 0.14 and 0.26 V and hold-window variation ≤30 mV. The permitted sampling gap is 1 ns. |

The two mirror loads share a single DC operating point. No continuous DC sweep is implied. The three designs require two DC analyses, one AC analysis and one transient analysis. A fourth independent hierarchy will be authored after freezing the common implementation.
