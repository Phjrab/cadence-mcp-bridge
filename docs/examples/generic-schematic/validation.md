# Generic schematic validation

Use the declared stimulus, saved signals and bounds to check each case. The common-source circuit checks drain bias and signed AC gain. The mirror checks all branch currents and their ratios. The transmission gate checks tracking and hold. For repeated subcircuits, qualify the full instance path for each internal voltage so identically named local nodes remain distinct.

After save, independently reopen the cell and compare the generated netlist to the declared circuit. Bind reader results to the original simulation input and PSF. Keep an extraction failure with the original operation when recovering an already captured waveform.

Exercise same-ID lookup through the CLI and isolated MCP server. Confirm that a change of metric over a retained acquisition does not submit another solve, and reject a substituted input or PSF.
