# Declared GPDK090 schematic experiments

The circuit, testbench, sources, units, hierarchy and geometry use the existing `ResearchCircuit` definition. Each case adds one experiment ID, the testbench ground, process corner and typed measurement rules. A case contains data only. An operator catalog binds a case alias and the site profile to local files by SHA-256. The site profile supplies the installed execution path, model and evidence directory. Adding a circuit within the supported scope requires a new declaration and catalog entry.

## Planning a new case

For missing display profiles, [route from measured symbols](DESIGN_DEFAULTS.md)
with `schematic plan` before registering the resulting case. Keep existing case
files and operation IDs unchanged.

## Running and resuming

Use the Python environment in which this revision of the bridge is installed. Paths in the operator catalog are absolute.

```powershell
python -m cadence_mcp_bridge schematic configure --site site.json --journal schematic.sqlite --output operator-catalog.json --case docs/examples/generic-schematic/common-source-r2.json
python -m cadence_mcp_bridge schematic run --catalog operator-catalog.json --case common-source-r2
python -m cadence_mcp_bridge schematic lookup --catalog operator-catalog.json --case common-source-r2
```

`--stop-after netlist` ends after validating the actual candidate decks. The same run command resumes from that stage. `--wait-seconds` controls how long the command waits for an existing running stage. A blocked or unknown operation returns its original ID for reconciliation. Lookup never submits. The host checks completed stage files locally, including the original raw waveform evidence, before re-evaluating any changed measurement thresholds or windows. An exact change in saved signals, circuit, site, model, stimulus or initial conditions requires a distinct acquisition. Changing a drawing produces a new OA revision; electrical equivalence can be checked against previously measured decks.

An isolated stdio MCP client can launch `python -m cadence_mcp_bridge schematic serve --catalog operator-catalog.json`. Both `cadence_schematic_run` and `cadence_schematic_lookup` accept only a registered alias and call the same implementation as the CLI. Catalogs, executables and evidence paths are operator-controlled. Separate stdio launches do not change the tool list of a running desktop client.

```json
{
  "schema_version": 1,
  "site": {"path": "D:/cadence/operator/site.json", "sha256": "<actual-profile-sha256>"},
  "journal": "D:/cadence/operator/schematic.sqlite",
  "cases": {
    "common-source": {
      "path": "D:/cadence/cases/common-source.json",
      "sha256": "<actual-case-file-sha256>"
    }
  }
}
```

## Registering an approved solve

After fresh netlisting, an operator can add a pinned `SolveEnrollment` JSON file under `solves.<case-alias>.solve_dc`, `solve_ac` or `solve_tran` in the catalog. Each entry uses the same path and SHA-256 format as a case file. It identifies the native grant context, operation ID, plan, compiled registration, original diagnostic input and collector profile. The host checks the actual input against the registered source, model, simulation controls and static statements before calling the stock service. A successful native terminal allows a separate, once-only read of the original PSF. The reader checks the actual input and PSF identities before and after extraction. Site-specific runtime and tool paths belong in the operator profile.

An absent enrollment returns `blocked` before a solve claim. To resume after a grant is issued, use the same case, site and journal with the enrolled catalog. A retained completed stage remains bound to its original environment.

The operator can build the enrollment in two steps. `prepare-solve` reads the recorded save, reopen and netlist receipts. Its source JSON specifies the prospective native operation, design, analysis and measurement IDs, reservation size, externally captured cell and ADE state paths and tree hashes, original input hash and the ordered library map. It produces the stock probe, reader definition and a pinned preparation record. The operator uses the stock registration and grant service to inspect the actual installed models and issue the scoped grant. `bind-solve` accepts that observation, installed context, runtime manifest, compiled registration, loader and jobs root. It checks the plan and publishes a new catalog that points to the original journal.

```powershell
python -m cadence_mcp_bridge schematic prepare-solve --catalog original.json --case common-source-r3 --mode dc --source dc-source.json --output prepared-dc
python -m cadence_mcp_bridge schematic bind-solve --catalog original.json --case common-source-r3 --preparation prepared-dc/preparation.json --installed dc-installed.json --output enrolled-dc
python -m cadence_mcp_bridge schematic run --catalog enrolled-dc/catalog.json --case common-source-r3 --stop-after solve_dc
python -m cadence_mcp_bridge schematic lookup --catalog enrolled-dc/catalog.json --case common-source-r3 --stop-after solve_dc
```

For the AC enrollment of the same case, pass `enrolled-dc/catalog.json` as the input catalog and a distinct output directory. A repeated preparation reuses byte-identical files. A conflicting enrollment for an existing stage is rejected. Keep each revision of the catalog alongside its source and installed-context files.

For a new DC case with voltages inside a subcircuit, preparation version 2 gives the stock reader a top-level bench voltage. The generic collector reads every requested internal voltage from the same PSF and evaluates each declared criterion. The repeated bridge illustrates the distinction. Its two internal nodes share the name `tap` but occur under different instance paths and have different measured voltages. Existing version 1 preparations can still be bound and queried using their original definitions.

Run the initial lookup under the Windows account and installed environment that will submit the operation. That account needs read access to each file named inside the catalog, including the bound solve and collector files, and write access to the case journal and evidence directory. A catalog prepared successfully by a different account can still fail to load. If that happens, retain the original journal and grant, verify whether the original native ID was admitted, and correct access to the pinned artifacts before resuming.

## Evidence and result interpretation

The durable sequence is save, independent reopen, fresh netlist, then each declared solve. The site supplies the original candidate decks, effective solver input, retained PSF identity and extracted numerical traces. Each receipt identifies its stage, parent receipt, environment and acquisition. The runner checks the saved view identities after reopening and netlisting, verifies the generated and used decks, and verifies that the original PSF custody record binds the used input to the measured traces. A previous signed ADC deck, a preview or a circuit with the same cell name cannot supply a missing fresh netlist.

The compact response distinguishes execution status, verified evidence stages, functional criteria and a separate performance decision. Completing a solver run can yield a failed criterion. `performance_adopted` stays undecided without a separate comparable experiment and selection. Elapsed time is measured at the host. Site calls and submissions are counted; a site call can comprise multiple remote operations. Provider tokens and prices stay null unless billing telemetry is available.
