# Running and re-reading a transient study

`paper-tran workflow` accepts an ordered list of one to eight enrolled cases. It can run an ordinary registered transient recipe, read a strobe acquisition with CIC measurements, or evaluate a paired switched-capacitor charge study. Each case retains its original operation ID and plan digest. The workflow records a completed measurement for each case, so a later unfinished case can resume independently.

## Prepare and run

For a completed ADC experiment, the case directory contains its reviewed `adc-measurement.json`, original simulator inputs and the terminal custody, receipt and waveform. The manifest specifies their relative paths. The example preparation command validates the native input identities and prints the workflow file's SHA-256. Repeat `--adc-root` to include a golden case and its candidate. For a registered stock case, use `--registered-recipe`. For a paired charge test, use `--sc-root` with the confirmed case's `stock/proposal.private.json` and its `startup/{criteria.json,input.scs,export.ocn}`.

```console
python -I -m cadence_mcp_bridge paper-tran workflow --recipe cases.json --sha256 RECIPE_SHA256 --journal study.sqlite
```

The default command reads local evidence. A circuit can finish simulation and fail the electrical criterion. For instance, the paired charge measurement reports `measurement.passed` and each branch's signed increments and failed checks separately from `status`.

After the first complete run, supply the returned `original_result_sha256` with `--if-result-sha256` to obtain `UNCHANGED` directly from the journal. Large raw data stays in the original case directories. The detailed derived tables and RTL evidence are stored beside the journal in its `.reports` directory. Archive the journal and that directory together. Passing a new measurement manifest reuses the original simulation material while keeping the earlier analysis.

## Live execution

Use the same command with `--execute` for a new enrolled operation. With `--observe`, the workflow may query the original job and retrieve its existing output. The ordinary stock path uses the generation and simulation stages of the original `paper-tran run` recipe, including its registration, input identity and confirmed grant. The workflow returns an in-progress status when the requested wait interval ends. A lost submission is reconciled by the same ID and journal.

Site-specific extended acquisitions require the installed operator's fixed `cadence-paper-tran-site` data wheel in the **same interpreter**. Each catalog row names one operation, exact plan, deck, grant, result directory, control and transfer program digests, and all their local prerequisites. A site administrator reviews these rows and their native guards before packaging them:

```console
python -m pip install --no-deps dist/SITE_WHEEL.whl
```

The catalog wheel contains data only. The case author cannot select shell commands. The fixed control and transfer adapters belong to the installed site enrollment. The operator must separately stage the physical source and sealed native program and confirm its finite grant. The host checks the same plan, script and prerequisite digests before using the configured adapter. Before submitting, it looks up the original operation, checks for an existing intent and atomically records a claim. After a successful terminal it fetches the original capture and verifies the evidence before computing the metrics. A pending or failed run keeps its original identity and journal entry.

For another candidate in a registered transient family, reuse the installed generator, simulation service and measurement reader. Prepare the candidate's new source revision and benchmark settings, record its operation ID, and supply its registered recipe and confirmed grant. The recorded measurements can be re-evaluated under a new manifest using `--adc-manifest PATH`. A change in sizing or in the parameters already supported by the registered family needs new data, a physical source and an admitted operation.

The extended strobe acquisitions used for CIC and paired charge measurements also need a control capsule for the new operation. Its deck, signal selections, time grid, budget and transfer program must be reviewed and enrolled by the site operator. Where a site's installed adapter embeds these values in its source, the operator must provide a newly sealed adapter and catalog row. The public workflow consumes those artifacts. It does not generate proprietary Cadence cells or issue a new grant.

## Short clocked analog acquisitions

Use a clocked acquisition to qualify a modulator over a short stimulus. Its manifest records the parent and candidate deck, reader, plan, physical clock, common sample grid, signal roles and expected row count. The reader verifies the native reservation, journal, saved PSF and waveform before producing decisions.csv and the compact clock and rail measurements. A circuit-specific feedback test can use the same original waveform separately.

```console
python -I -m cadence_mcp_bridge paper-tran workflow --recipe short.json --sha256 RECIPE_SHA --journal short.sqlite
```

The returned analog summary includes the number of qualified edges, high decisions, transitions, phase-plateau samples and decision-stream digest. CIC or frequency-domain analysis requires an ADC measurement manifest with the actual RTL and FFT window. For a retained short case the two commands above run locally. Fresh execution also requires the confirmed site enrollment described above.

## Bound a call and reconnect

Keep the manifest, digest, operation IDs and SQLite path identical. The limits below control a client call and do not change any approved native setting.

```console
python -I -m cadence_mcp_bridge paper-tran workflow --recipe cases.json --sha256 HASH --journal study.sqlite --execute --wait-seconds 0 --compact --trace
python -I -m cadence_mcp_bridge paper-tran workflow --recipe cases.json --sha256 HASH --journal study.sqlite --observe --wait-seconds 90 --compact --trace
python -I -m cadence_mcp_bridge paper-tran workflow --recipe cases.json --sha256 HASH --journal study.sqlite --observe --wait-seconds 0 --compact --if-result-sha256 PREVIOUS_DIGEST
```

A zero polling budget still allows one status check per reached case, an authorized initial submission in execute mode, and retrieval of a finished capture. The budget limits polling across the call. In-flight transport, local verification and fetching may take additional time. Observe never submits. If a later case is still absent, resume with execute only under its existing authorization. Preserve the journal and reconcile any unknown outcome against the original ID.

Use the observation digest for pending states and the original result digest after success. A repeated pending observation still exits 2 and includes its observed status, even when the response says UNCHANGED. Only completed results are cached. Read a full result by dropping compact and the digest. Successful acquisition alone establishes no electrical verdict.

Capsule polling normally backs off from 2 to 60 seconds. For a predictable long job, set --first-poll-seconds using the lower end of earlier durations. This affects only a fresh submission. Use --poll-cap-seconds for later polls, balancing transport count against time to detect completion. Reconnecting always checks immediately. For example, in an idealized 500-second run with zero transport time, default polling first sees completion at 542 seconds after 13 post-submit queries. A 440-second first delay and a 20-second cap see completion at 500 seconds after four queries. An early failure could then go unnoticed for 440 seconds. Use the short wait mode when early visibility matters.

The optional JSONL trace in study.reports records wall timestamps and monotonic durations, including capsule calls, polling sleeps, projection and the client envelope. Capsule byte counts cover the local adapter protocol, which can perform multiple remote transfers. The client JSON byte count excludes the newline and interpreter startup. A verified clocked capture contributes available native finish, solver, reader and total elapsed fields. Compare native finish to the first successful status and fetch only when clock alignment is known. Nested spans overlap. A cache hit does not replay native timing. Missing times, SSH counts and model billing remain unknown.

## Reuse an expanded clocked capture

A clocked measurement manifest can include up to 32 auxiliary_columns after its standard physical signals in the native criteria order. Declare their exact waveform headers. Every row, timestamp and channel is still checked. The optional qualification_offsets_fs selects an ordered subset of measured aperture offsets with samples on both sides of zero and at zero. This permits retaining extra timing probes while applying the same predeclared central decision window. Omitting the field checks the entire aperture. Changing the measurement manifest creates a separate projection under the original ID. Retain the original reader, criteria, deck, journal, custody and waveform. The same-ID site submit claim remains shared. For two-case spectral comparisons the extra channels and qualification protocol must also agree.

## Nonperiodic transient samples

For startup, hold and other nonuniform observations use an irregular-acquisition case with the same enrollment and measurement file fields as a clocked acquisition. Its measurement manifest shares the capture identities, file paths, row and byte limits. Replace signals and acquisition with nodes (ordered absolute waveform headers), times_fs (strictly increasing integer femtoseconds from zero), and time_tolerance_fs. The supplied grid must hash to the native criteria timestamp_table_sha256 using one decimal integer and LF per row. The criteria must also identify the original operation, parent input, deck, reader, channel order, tolerance and stop. The manifest is limited to 1 MiB and 65,536 samples.

The existing acquisition journal and transfer adapter verify the successful terminal chain, reservation, PSF identity and complete waveform before returning channel ranges. CAPTURE_VERIFIED_ONLY leaves the circuit verdict to the separately pinned evaluator. Match its input to wave_sha256 and retain the evaluator's identity alongside its verdict. A changed scoring rule can reuse this same acquisition.
