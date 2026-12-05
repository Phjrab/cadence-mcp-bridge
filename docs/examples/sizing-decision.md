# A synthetic decision record

This example uses invented numbers. Store real evidence in the experiment journal.

## Before the edit

Under ID H2, pin the parent operation and the digests of its effective input,
conditions and waveform. In this example a 2 pF load driven through 2 kΩ
reaches only 86.5% after 8 ns. The estimate follows 1 − exp(−t/RC).
The driver is the only adjustable stage. To reach 95% requires R ≤ 1.335 kΩ.
Of the supported 1, 2 and 4 kΩ values only 1 kΩ qualifies. Keep the load,
1 V step, initial 0 V, observation grid and solver unchanged. Increasing
the deadline would change the specification. Peak current could double.

Allow one 30 s run with 1 MiB of result space. Require at least 0.95 V at
8 ns and peak source current at most 1.1 mA. Reject missing observations.
The predicted 0.982 V is an estimate. No measured result is available.

## After the edit

Write a separate outcome keyed by H2. Attach saved and reopened values,
the generated deck, actual run input and original result ID. Record each
criterion with units and the accept, reject or unresolved decision. If a
criterion fails, use its measured margin to choose the next stage.
