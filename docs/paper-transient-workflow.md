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
