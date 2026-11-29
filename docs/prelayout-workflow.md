# Headless OTA workflow

An operator can evaluate or resume one candidate with the same command and journal throughout. The candidate's immutable manifest and its raw SHA-256 are the entry point. A new execution requires the pre-execution rationale card, a measured parent, the bounded native enrollment, and a separately installed site operator. A retained evaluation requires the original copy, geometry, registration, analysis and OP receipts.

```powershell
& $operatorPython -I -B -m cadence_mcp_bridge prelayout-workflow --manifest $manifest --sha256 $manifestSha --journal $journal --execute --timing
```

The worker binds the original physical copy and edit to the campaign and hypothesis, registers the two analyses, obtains the saved DC result and its per-device OP frame, and evaluates the DC screen. It runs AC when the screen passes. Reusing the same manifest and persistent journal reopens the same six operation IDs. Interrupted or indeterminate effects are looked up by the original ID. A phase without an authenticated terminal stays indeterminate. A completed result can be read with `--if-snapshot <digest>`. Omit `--execute` for a read-only retained evaluation. `--timing` includes the timing and transport observables available to this process. Actual LLM usage requires inference-provider metering.

## Installing the site operator

The public bridge wheel includes the workflow, evidence models, journal, and verifier. The organization's private `cadence-prelayout-operator` source distribution holds the Cadence-specific copy, geometry, registration, DC, OP and AC adapters, plus its fixed native programs. An operator with access to that source can reproduce its wheel offline with the same Hatchling build environment used for the bridge.

```powershell
Push-Location $trustedSiteSource
try {
    & $buildPython -I -c "from hatchling.build import build_wheel; import sys; print(build_wheel(sys.argv[1]))" $wheelDirectory
} finally { Pop-Location }
uv pip install --offline --no-deps --python $operatorPython $reviewedBridgeWheel $reviewedSiteWheel
& $operatorPython -I -c "import hashlib,importlib.metadata as m; print(hashlib.sha256(m.distribution('cadence-prelayout-operator').read_text('RECORD').encode()).hexdigest())"
```

Install the two wheels in a private Python 3.12 or 3.13 environment. The site wheel provides the `native` entry point in the `cadence_mcp_bridge.prelayout` group. Enroll the installed RECORD digest in the workflow manifest. The bridge verifies the installed Python files and entry-point identity before using the provider.

For a fresh candidate the site operator needs the current resource opening, untouched source and comparison revisions, active registration, PDK/model and physical-library access, and a valid candidate-specific approval covering its IDs, geometry, disk and EDA limits. The site package supplies the fixed encoder and operator-side extracts. New copy receipts, geometry texts and netlists, PSF paths and result files are produced and consumed in order by the running adapter. The installation described here assumes the approved OTA source family and an operator SSH identity configured for its existing native runtime. Site-only artifacts, permissions and commercial tools are obtained through the lab.

The private site package provides a data-only preparation command. Its input declares the measured parent, candidate proposal and rationale card, the original source and current registry, the six operation IDs, and the authorization window.

```powershell
& $operatorPython -I -B -m cadence_prelayout_operator.enroll --input $enrollmentInput --sha256 $enrollmentSha
```

Its output identifies the immutable manifest, journal and two candidate-scoped approval requests. The site's authorized operator provisions these before the first execution. Keep the manifest and journal together when restarting. Both approvals expire at the supplied time and bind the same candidate.

The v4 measurement registry supports up to 33 designs and 48 routes. The paper campaign uses 25 existing designs and up to eight additional transient benches. An OTA candidate with DC and AC uses two routes. The live gate checks the actual registration size, available storage, incumbent identities and grant expiry.
