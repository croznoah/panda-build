# Panda Build cost tests · December 14, 2026

Eight saved initial designs averaged $1.282 across 190 builder calls. The later cap thread edit was excluded. Older timelines lacked model IDs and completion counts. New turns record the preset, builder, reviewer, effort, completion tokens and review cost. Review cost is included in the turn total. (2026-12-14: the independent reviewer was removed. The agent now checks its own work with the recreate skill and the compare overlay, so the review figures below are historical.)

## Complete runs

| Task | Pipeline | Cost | Builder calls | Time | Result |
| --- | --- | ---: | ---: | ---: | --- |
| GoPro Technic mount, saved | Reported Neon | $0.8764 | 13 | 422 s | 3-hole base |
| Same prompt | Neon medium | $0.4931 | 7 | 272 s | 7-hole base, passed review |
| Same prompt | Sol medium | $0.1900 | 19 | 144 s | 3-hole base, passed review |
| Hook from supplied dimensions | Sol + Neon review | $0.0780 | 7 | 72 s | 50.3 × 11.2 × 100.5 mm, passed review |
| Plate with centered hole | Sol medium | $0.0166 | 5 | 14 s | Passed review |

The mount prompt was “I want you to build a gopro mount lego technic piece”. Both new mounts were single watertight solids, with reported zero interference against their modeled camera tabs. Sol used a narrower base and recommended localized print support. A separate Neon check of the Sol result using the saved review render accepted it for an additional $0.0411. The hybrid experiment used Neon for independent review. The app now uses Sol for both roles.

One sample per configuration. Research, design choices and provider caching vary. No physical fit or load tests were run. The 44% saving on the Neon mount is a single observation. The old trimming threshold was never reached on that particular task.

## Context and batching

The agent can batch independent checks and send edits, execution and renders together. An unsuccessful edit or model run blocks dependent actions within that batch. The prompt still calls for comparisons and independent review. Normal builds keep previous requests intact. Large contexts above 96k reported prompt tokens can be compacted after 24 additional history entries. Prior turns are eligible for compaction at the next prompt.

In a live Neon replay of the 4-inch hook, the request before the trimming boundary warmed the cache. The next request with the previous trimming logic cost $0.1099 with 3,569 cached tokens. Keeping the earlier tool outputs intact cost $0.0172 with 63,567 cached tokens. Both probes used a 64-token response limit. This measures input reuse at one boundary.

## Modeling from the same saved notes

Each trial used the same notes for that part and a fresh offline CAD sandbox. The model generated a Python script and could retry once after a failed build if spend was still below $0.25. Costs include retries. Percentages are mesh intersection volume divided by union volume against the saved STL in the same coordinate frame. Small differences in a screw seat or a bore can matter even with high overlap.

| Model | Hook cost / overlap | Mount cost / overlap |
| --- | --- | --- |
| Sol medium | $0.0342 / 97.89% | $0.0266 / 97.65% |
| Opus medium | $0.1377 / 97.83% | $0.1083 / 97.79% |
| Neon low | $0.2171 / 97.59% after retry | $0.1451 / 97.88% |
| Neon medium | $0.4313 / 97.90% after retry | $0.2504 / truncated at 16k tokens |

This single-script task omits research, tool-driven iteration and review. Neon medium succeeded on the full mount with tools. The results do not establish model equivalence.

## Repeating tests

Run the offline tests with `node --test scripts/*.test.mjs`. The following commands spend OpenRouter credits. The first sends the selected design notes plus any retry context. The second runs the built desktop app with a fresh profile and project under test-output. Its $1.50 budget is checked between steps and can be exceeded by an in-flight request.

```sh
node --env-file=.env scripts/bench-cad.mjs "/path/to/project" low medium
npm run build
node scripts/e2e.mjs bench "I want you to build a gopro mount lego technic piece" 12
```
