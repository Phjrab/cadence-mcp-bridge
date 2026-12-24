# Reading paired Assura reports

The [operator reader](../src/cadence_mcp_bridge/layout_assura_reports.py)
normalizes a narrow text dialect to the existing private `AssuraExport`
contract. It takes bytes in memory. It opens no files and registers no
command, executable, MCP tool or authorization. The existing
[single-file offline examples](LAYOUT_VERIFICATION.md) remain separate.

## Inputs and trust

Use `parse_assura_reports(context, stdout=..., stderr=..., totals=..., detail=...)`
with the complete streams for one job. Store them privately. Never substitute
a filtered log, a different operation's summary or a fabricated empty file.

| Input | DRC | LVS |
| --- | --- | --- |
| `totals` | Summary report (`.sum`) | Comparison summary (`.csm`) |
| `detail` | Error report (`.err`) | Comparison details (`.cls`) |
| `stdout` | Ordered engine and error database completion, full final row table and totals | Ordered extraction and comparison status, top cells and final verdict |
| `stderr` | Empty stream | Empty stream |

A trusted adapter must construct `AssuraReportContext` from its protected
job record, independently of the report contents. It supplies the exact
`LayoutCheckRequest`, `FixedCheckProfile`, layout and optional schematic
libraries, the three independent byte digests, process exit code and explicit
completion, truncation and waiver status. Retain that context with the operation
and revision. The request pins the immutable layout and profile digests.
The profile binds the deck, options, rule pack, top names, units and, for LVS,
the schematic reference. The library fields identify the two views exactly.

For DRC the adapter also supplies `drc_rows`, the reviewed size of the
error database table. It differs from the number of timed operations in
the summary. Each supported rule needs an `AssuraRuleLayer` mapping from
its table row and rule ID to a physical layer. Use the registered deck
mapping. A layer cannot be inferred safely from a word in the message.
For LVS set `drc_rows` to null and leave `rule_layers` empty.

### One observed R0 terminal

Leave `r0_terminal` unset for flat reports and LVS. For a DRC pair with a
top-level finding followed by a single PCell terminal finding, the adapter
may supply one `AssuraR0Terminal` from the independent reopened inventory.
Keep this observation private. Deriving it from the error report itself
would make the coordinate comparison circular.

| Observation | Required agreement |
| --- | --- |
| `binding`, `layout_sha256`, `layout_library` | The exact revision and layout identified in the context |
| `display_name` | The complete displayed master, view, library and parameter assignments following the cell label |
| `instance_count`, `orientation`, `origin_dbu` | One observed placement, R0, with a single signed integer translation |
| `layer`, `local_box_dbu` | The registered physical layer and one positive-area local terminal rectangle |

The display comparison normalizes horizontal whitespace. Parameter order,
repeated assignments, case, quoting and number spellings remain significant.
The accepted assignments contain short quoted tokens or unquoted decimal
numbers, including scientific notation. Names and values cannot contain
paths or commands. The adapter must reject ambiguous instance or terminal
selections before creating the observation.

The reader requires ASCII with LF or CRLF, a final newline, at most 1 MiB
and 32,768 lines per stream, and at most 4,096 characters per line. The
only empty report allowed is a present, independently hashed DRC error file
under the zero-count conditions below.

## Decision rules

- DRC requires positive summary coverage, one timing record per checked
  operation, an exact top cell and library, ordered normal termination and a
  completed final error database. The sequences and counts of all final
  rows must agree with both official totals. Intermediate task counters
  carry no violation verdict. A zero-byte `.err` is valid only when every
  row and both final totals are zero. Missing bytes and whitespace fail.
- Each nonzero DRC row must describe one unwaived box. Its number,
  message prefix, order and counts must agree with the corresponding detail
  group. For a flat box both coordinate sets must resolve to the same
  positive-area integer DBU box. In the two-finding R0 case the first
  record remains flat. The second record must name the observed PCell and
  reproduce its exact local terminal box. Translating both corners by the
  observed origin must reproduce the separately printed absolute box.
  Only absolute boxes enter the export. The [worker](LAYOUT_ASSURA.md) joins
  that box to the reopened same-layer extents, including touching edges.
- LVS requires normal completion of each stage and zero extraction errors.
  The compared source and destination must agree with the registered cell
  views. An exact match needs agreement among the transcript, summary status,
  summary conclusion and detail file. A status of `matched, pin errs *`
  describes a mismatch. The supported mismatch has one named unbound pin,
  a consistent side and error count, and no unmatched devices or nets.
  Both the comparison statistics and the explicit pin entry are required.
- Other mismatch grammars, other hierarchical markers, repeated findings per
  rule, unknown layers, missing stages, conflicting counts and uncertain
  executions raise `LayoutRejected`. Preserve every such job for review.
  An unsupported result cannot become a clean export.

## Integration limits

An export is a parsing result. Native use still needs the operator's
qualified exporter, authenticated completion, evidence retention, custody,
resource accounting and same-revision DRC gate described in the
[fixed worker contract](LAYOUT_ASSURA.md). The existing worker does not
capture these console streams for this reader. An independently reviewed
integration must retain the necessary streams before using it. Existing
[control replay](LAYOUT_ASSURA_CONTROLS.md) requires nonempty captures and
continues to reject empty details. No live adapter, control admission or
installation is implied by this reader.

Run `python -m pytest tests/unit/test_layout_assura_reports.py` for
deterministic fictional samples and adverse cases. No installation, design
files, deck contents or native output are included.
