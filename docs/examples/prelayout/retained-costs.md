# Retained read and campaign costs

Measure cold verification, warm snapshot retrieval and conditional polling separately. Record response bytes and elapsed time for the same result.

## Campaign orchestration

The public campaign CLI ran the same synthetic inverter experiment through separate temporary journals. Each variant used the same campaign ID, input bytes, geometry proposals, DC/OP screening and AC evaluation. Both completed three candidates under six fixture analysis-stage slots. All four invocation sequences produced identical candidate IDs, artifacts, measurements, decisions and frontier, with comparison digest `c3e7f8d42a2f304e2c7f1d438051323a9a5c73ab8f43e1d6291ace06198e95b0`. This timing includes initialization, planning, saved checkpoints and the final report. It includes zero VM calls, OCEAN or Spectre starts and reservations.

| Host invocation | Client calls | Wall time | Response bytes including final report | Estimated output tokens |
| --- | ---: | ---: | ---: | ---: |
| One stage per call, interpreter reused | 15 | 2.914 s | 21,623 | 5,411 |
| Bounded drive, interpreter reused | 3 | 1.017 s | 9,621 | 2,406 |
| One stage per call, fresh CLI process | 15 | 53.446 s | 21,643 | 5,416 |
| Bounded drive, fresh CLI process | 3 | 11.147 s | 9,624 | 2,407 |

The grouped CLI made one initialization call, one run call and one final report call. Starting a fresh CLI for every stage includes argument parsing, interpreter startup and module imports. The same-interpreter control measures that component separately. These are single end-to-end samples from the working tree. The analytic fixture supplies electrical responses. Native solver wall time and actual LLM token usage were unavailable.

The restart check used a separate journal and campaign ID `106fc21d-4e62-48b3-a29c-287a5636141f` within that journal. It checkpointed the first geometry stage, started an isolated MCP child and read the original revision with `cadence_prelayout_status`. A second child advanced the campaign to completion. A third child issued the same `cadence_prelayout_advance` and returned the identical terminal revision and candidate count. Each child exposed the two campaign tools over stdio. The desktop configuration was unchanged.

Reproduce with the [inverter fixture](inverter-search.json), SHA-256 `6df3d4235a1c9bc81b036d153a949143ea6606fa4cd40ba74eb98011f5d7c0cb`.

```powershell
python scripts/benchmark_prelayout_campaign.py docs/examples/prelayout/inverter-search.json --spectre-ceiling 6
```
