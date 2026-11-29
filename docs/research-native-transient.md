# Running a registered transient case

Use `cadence-mcp-bridge paper-tran run` to run a protected schematic and testbench through an already enrolled native transient route. The same operation ID retrieves the original result after a client restart. A generation registration can also be included when a reviewed generation plan and a matching analysis enrollment already exist.

The site operator supplies the case JSON, its SHA-256, a writable checkpoint location, and the existing runner and grant. The case uses these fields.

| Field | Required content |
| --- | --- |
| `context` | Operator settings path, context ID and context digest |
| `runtime_manifest`, `compiled_registration` | Absolute local path and SHA-256 of each enrolled artifact |
| `submission` | Approved operation ID, expected plan SHA-256 and native validation request |
| `source_tree_sha256`, `static_statements_sha256` | Physical testbench tree and static input identities from the exact compiled route |
| `measurements` | Optional transient queries with this operation ID and plan SHA, logical registered signal names, time windows in seconds and measurement definitions |
| `generation` | Optional registered generation context, registration leaf, enrollment directory and query |

Run once with the reviewed file.

```sh
cadence-mcp-bridge paper-tran run --recipe case.json --sha256 "$CASE_SHA256" --journal checkpoint.sqlite --execute
```

For a status lookup or a repeat of the measured result, use the same command without `--execute`. The checkpoint records the intent before submission. When a response is lost the client checks the original ID. After a successful result it reuses the recorded measurements and original result digest. A second case cannot reuse a previously claimed ID in that checkpoint. An unresolved submission requires the operator's original service journal.

For an adaptive transient exceeding 256 saved points the operator selects a dense reader at registration by setting `maximum_samples` between 257 and 4096. This reader accepts up to six registered voltage and supply-current signals on one original time axis. It writes every sample into a frame of at most 256 KiB. Choose a sample limit that accommodates adaptive breakpoints as well as the nominal minimum of `ceil(stop/maxstep) + 1`. Source bindings and the actual final interval are checked again against the original input. Change the simulation or extraction budget through the site operator when a circuit exceeds these bounds.

Reports use all verified samples when computing extrema, time-weighted means, threshold crossings, settling and slew. A query's display-point limit controls the size of its plotted series. A threshold or settling window without supporting samples yields an explicit unevaluated result. Average supply power requires an enrolled supply branch, its current direction and the matching voltage reference.

For a separate read of an existing PSF the `paper-tran reader` action emits a fixed OCEAN program from a pinned `TranVectorPlan`. That plan names the original operation, executed input, terminal receipt, PSF tree and bounded signals. The site operator must independently establish those identities and admit the read. `paper-tran metrics` reads the resulting closed vector file locally, checks its digest and ordered time axis, and applies a matching transient query.

On a repeated read, pass the previous `original_result_sha256` via `--if-result-sha256`. A matching checkpoint returns `UNCHANGED`, the operation ID and the original result digest. A different digest returns the available metrics.

## Register a group of measured circuits

An operator can assemble up to eight transient routes in a single local package. Each case needs a sealed source cell and ADE state, an original diagnostic Spectre input, a stock registration observation, a reader definition and the criterion selected before simulation. The operator first adds the corresponding design, variable, analysis and measurement declarations to a local grantless compiler context. That context pins the active predecessor runtime and the approved PDK and environment.

```sh
cadence-mcp-bridge native-registration observe --settings compiler.json --context lab --request probe.json --output observation.json
cadence-mcp-bridge paper-tran registry-schema
cadence-mcp-bridge paper-tran registry --group group.json --sha256 "$GROUP_SHA256" --output next-runtime
```

Perform the observation once per physical case and keep the original files. `group.json` names the compiler settings, context ID and context digest, plus the three incumbent artifacts: the native manifest, typed declaration and compiled registration. Each file reference contains an absolute `path` and the SHA-256 of the original bytes. A case contains its UUIDv4, references to the criterion, probe, observation, reader and diagnostic input, and both measured source and ADE tree digests. The schema command prints the complete input format. Set `prelayout_geometry` to the incumbent package's value to retain its executable assets.

The command validates every case against the registered conditions and compares the surviving routes and packaged executables to the predecessor. A successful run publishes the declaration, native package and a proof with route counts and content digests together in a fresh directory. The independent site operator applies the reviewed package, confirms each finite grant and uses `paper-tran run` with the approved operation ID. Using this path on a new installation requires access to the actual PDK, source views, ADE state, authorized stock collector and installed native operator.
