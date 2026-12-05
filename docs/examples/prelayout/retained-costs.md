# Retained read and campaign costs

Measure cold verification, warm snapshot retrieval and conditional polling separately. Record response bytes and elapsed time for the same result.

## Campaign orchestration

The public campaign CLI ran the same synthetic inverter experiment through separate temporary journals. Each variant used the same campaign ID, input bytes, geometry proposals, DC/OP screening and AC evaluation. Both completed three candidates under six fixture analysis-stage slots. All four invocation sequences produced identical candidate IDs, artifacts, measurements, decisions and frontier, with comparison digest `1725403d1435852faaa6560c0421996914dfdb35bc78a9b71abb06ec5ff5431a`. This timing includes initialization, planning, saved checkpoints and the final report. It includes zero VM calls, OCEAN or Spectre starts and reservations.

| Host invocation | Client calls | Wall time | Response bytes including final report | Estimated output tokens |
| --- | ---: | ---: | ---: | ---: |
| One stage per call, interpreter reused | 15 | 2.633 s | 28,335 | 7,089 |
| Bounded drive, interpreter reused | 3 | 0.856 s | 11,235 | 2,809 |
| One stage per call, fresh CLI process | 15 | 51.088 s | 28,352 | 7,093 |
| Bounded drive, fresh CLI process | 3 | 10.984 s | 11,237 | 2,811 |

The grouped CLI made one initialization call, one run call and one final report call. Starting a fresh CLI for every stage includes argument parsing, interpreter startup and module imports. The same-interpreter control measures that component separately. These are single end-to-end samples from the working tree. The analytic fixture supplies electrical responses. Native solver wall time and actual LLM token usage were unavailable.

The restart check used a separate journal and campaign ID `106fc21d-4e62-48b3-a29c-287a5636141f` within that journal. It checkpointed the first geometry stage, started an isolated MCP child and read the original revision with `cadence_prelayout_status`. A second child advanced the campaign to completion. A third child issued the same `cadence_prelayout_advance` and returned the identical terminal revision and candidate count. Each child exposed the two campaign tools over stdio. The desktop configuration was unchanged.

Reproduce with the [inverter fixture](inverter-search.json), SHA-256 `6df3d4235a1c9bc81b036d153a949143ea6606fa4cd40ba74eb98011f5d7c0cb`.

```powershell
python scripts/benchmark_prelayout_campaign.py docs/examples/prelayout/inverter-search.json --spectre-ceiling 6
```
