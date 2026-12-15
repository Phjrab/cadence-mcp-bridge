# DRC and LVS contracts v1 (LY-05 / LY-07)

**Offline only.** The examples in [reports](examples/layout/reports) are
handwritten fictional data. No engine, vendor file, deck, installation or
license has been inspected. Support is limited to the six text subsets below.
Compatibility with any installed Assura, PVS or Calibre version is unverified.

## Reproduce a parse

From the checkout root, with the bridge installed, run either example.

```text
cadence-mcp-bridge layout parse-report --context-file docs/examples/layout/reports/synthetic-assura-drc.json --file docs/examples/layout/reports/synthetic-assura-drc.txt
cadence-mcp-bridge layout parse-report --context-file docs/examples/layout/reports/synthetic-calibre-lvs.json --file docs/examples/layout/reports/synthetic-calibre-lvs.txt
```

The first file describes two fictional markers. The second describes one
unmatched net and one unmatched device. A successful command means the input
was parsed. Check `result.total_violations` or `result.matches` separately.
The [output envelope](schemas/layout-parsed-report-v1.schema.json) always has
`evidence = OFFLINE_PARSE` and `execution_verified = false`. Even a complete
zero-count report does not establish that an authorized run occurred.

The local file arguments belong only to the offline CLI. Keep private input
and output outside the checkout. The sidecar binds the exact report bytes
**before** line ending normalization. It includes the request and expected
operator profile hash. A matching digest identifies data but does not prove
the origin of a caller-supplied sidecar.

## Data and interface

| Local schema action | Contents |
| --- | --- |
| [verification-request](schemas/layout-verification-request-v1.schema.json) | Operation UUID, DRC or LVS, revision with parent, expected layout and profile digests |
| [report-context](schemas/layout-report-context-v1.schema.json) | Request, report hash and operator-fixed profile including engine/version, deck ID/version/hash, options ID/hash, pack hash, top and DBU scale. LVS also pins the schematic revision, top and digest |
| [drc-result](schemas/layout-drc-result-v1.schema.json) | Per-rule ID, violation count and marker list with layer and signed integer DBU coordinates. Includes zero-count rules and a reconciled total |
| [lvs-result](schemas/layout-lvs-result-v1.schema.json) | Match flag and separate unique net/device name lists. A mismatch needs at least one name |
| [parsed-report](schemas/layout-parsed-report-v1.schema.json) | Offline evidence flag and one of those two results |

Use `layout schema --action <name>` to print a schema locally. The Python
validators additionally check cross-field consistency, bounded counts, profile
identity and exact coordinates. The operator profile hash uses the validated
model's JSON including defaults, sorted keys, ASCII escaping and compact
separators. The report hash uses the original bytes.

## Accepted synthetic formats

| Reader | DRC subset | LVS subset |
| --- | --- | --- |
| Assura | [Error groups](examples/layout/reports/synthetic-assura-drc.txt) with explicit DBU scale and lower-left/upper-right boxes | [Comparison](examples/layout/reports/synthetic-assura-lvs.txt) with MATCH/MISMATCH and two counted name groups |
| PVS | [CHECK blocks](examples/layout/reports/synthetic-pvs-drc.txt) with points in decimal micrometres. The registered scale must yield exact integer DBU | [Summary](examples/layout/reports/synthetic-pvs-lvs.txt) with counted NET and DEVICE rows and a PASS/FAIL line |
| Calibre | [ASCII result records](examples/layout/reports/synthetic-calibre-drc.txt) with one layer descriptor per rule, consecutive polygon or edge numbers, uncapped counts and an explicit summary | [Comparison](examples/layout/reports/synthetic-calibre-lvs.txt) with CORRECT/INCORRECT and counted net and instance names |

Read the sample and its same-stem JSON as a pair. These grammars require
the shown framing and end marker. A bare results database, an unrecognized
warning, an unfinished file or an unsupported dialect is rejected. A polygon
retains its ordered vertices. An edge record retains consecutive start/end
pairs. Coordinates describe the reported marker only. They are never snapped
to a grid. Unknown syntax, duplicate rules, missing sections, inconsistent
counts, extra records, invalid identifiers and a different top are errors.
The reader accepts ASCII with LF or CRLF, at most 1 MiB, 32,768 lines of at
most 512 characters, 512 DRC groups and 4,096 markers. The JSON sidecar is
limited to 16 KiB. Inputs must be regular local files.

## Deferred execution

`LayoutVerificationExecutor` is a Python protocol only. No runner, callable
engine tool, deck reader, option override, raw command or deployment is
provided. Neither the CLI nor an MCP request can run a physical check.
A future operator must resolve the fixed profile independently from the
registered owned revision and check its pins and authority before a single
dispatch. Identical lookup must reuse the original ID and uncertain outcomes
must remain unresolved until reconciled.

After LY-02 and dedicated authorization, qualify the exact tool and deck on
a known clean cell and a deliberately broken copy. For DRC confirm just the
intended rule and location. For LVS confirm both the matching reference and
the expected disconnected net/device names. Require clean DRC on the exact
revision before LVS. A changed revision, profile or options requires new
evidence. Parsing never updates `drc_confirmed`, promotes a capability,
authorizes PEX or establishes manufacturing signoff.
