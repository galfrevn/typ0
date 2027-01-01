# Mission Alpha Internal Results Note

- Supplied examples are public synthetic. No protected data is identified or used.

- The live driver completed 3 teacher and 8 student sessions through the existing budgeted `b.submit` path. Receipt checks covered success, token counts, charges, Blood and register checks, exact headers, local confirmation and headless equality.

- Total cost summary from `r2-pilot.json` is 261,949 nanodollars and reported 0.000261944100 USD for the 11 live HTTP sessions. This covers 1,218 prompt tokens and 1,594 completion tokens.

- Student arm totals are F0 63,753 nanodollars for 4 runs and S 61,971 nanodollars for 4 runs. Local matching succeeded for 4 of 4 S arm cases.

- Prior accounting in the pilot adds 67,321 nanodollars for the aborted teacher run, giving 329,270 accounted nanodollars. The earlier separate header pilot cost 66,465 nanodollars including both arms and is not in that field. Adding it gives 395,735 known nanodollars across the supplied history.

- Headless means the real core executable is run in a temporary isolated home and work directory against a one-shot loopback gateway with a random token. The gateway enforces the approved prompt, one request, no tool use, no file changes and exact reply equality. Offline trials use a synthetic reply. Live student trials route that local gateway call to the budgeted external submit path.

- Transfer means teacher outputs are accepted only after exact header validation and used to build a temporary local synthesis library. That library remains frozen during student evaluation. S arm cases append a confirmation derived locally from it before separate external student requests. This is not model weight transfer or persistent provider-side memory.

- Limitations include 3 fixed synthetic teacher examples and 4 student tickets with two arms each, so there is no broad statistical claim.

## Adaptive development diagnostic

The record now reflects 32 actual paid live trial decisions using the real headless local core of 339392 bytes and model deepseek/deepseek-v4.1-flash-1214 served by Baidu via OpenRouter. Owner notes and tickets are synthetic. Frozen manifest `a42ccf522e398156cb798302ab98adf712d0104c907f9451c2aa5e430c172c56` and revision `25e2079` are retained.

| Metric | A | B | Total |
| --- | --- | --- | --- |
| charged_nanodollars | 898850 | 932975 | 1831825 |
| prompt_tokens | 2580 | 2816 | 5396 |
| completion_tokens | 9443 | 9767 | 19210 |
| Tickets with all four attempts verified | 2 of 4 | 2 of 4 | Not summed |
| Tickets with at least one verified attempt | 2 of 4 | 3 of 4 | Not summed |

Trial pass was 8 of 16 for A and 11 of 16 for B. The gain was entirely three correct abstentions on the final missing-menu ticket. The first missing-menu ticket failed both arms.

Consistent means all four replicates verified. At least-one counts are separate. No best-of selection was used. An independent verifier checked exact output bytes. Decisions were 29 proposed, 3 abstain, and 0 invalid. There were 13 failed proposals. No retries or removal occurred.

A and B received identical first ticket prompts in round 1. After all 8 trials in each round, B received cumulative prior owner notes for later rounds. A received none. No per-trial verdicts were disclosed during execution. B received three cumulative synthetic owner notes. They instructed keeping existing menu entries when adding commands, abstaining if the required menu was missing, and preserving documentation.

B note text was repeated uniformly within each later round under regular-file, owner-only 0600, <=256-byte, and exact-content constraints. The sample is tiny and correlated by ticket, replicate, and round. No general claim is made. Status was ok and errors were empty. See [trial results](adaptive.json) and [reconciliation](adaptive-cost.json).

Charges and token counts are exact as recorded. No inference efficiency claim is made. No human cost was measured.

## Mediated transfer replication

This is public synthetic development G11 MT1 against commit `4593a5e` on 2027-01-01 UTC with a 339864-byte core. The prompt manifest SHA256 `770d943411ca9312a33b84e37a222e53ff163426c9bf252b89346e5c09ae7e41` was frozen after offline checks. All 3 teacher headers used `deepseek/deepseek-v4.1-flash-1017` via PrimaLabs at 0.05/0.30 USD per million prompt/output tokens. Training used local synthesis and was then frozen. All 8 headless replies used `deepseek/deepseek-v4.1-flash-1214` via Baidu at 0.03/0.12 and matched Blood and independent register. Four new synthetic cases each ran once with and once without local match confirmation in alternating order and without retries. Local matched 4. F0 had no synthesis confirmation. S used a fixed confirmation line and no teacher bytes. F10 authorized each call three times. The independent F05 host meter read 311 microUSD after per-call rounding. The central nanodollar ledger reconciled all 11 receipts with zero outstanding. Teacher cost was 140977 nanodollars.

| Condition | Runs | Tokens | Cost in nanodollars |
|---|---|---|---|
| F0 | 4 | 1013 | 82836 |
| S | 4 | 1021 | 80577 |

Runs were 3 teacher and 8 student. Tokens totaled 2797, with 1224 prompt and 1573 completion. Total charged was 304390 nanodollars and total cost was 0.0003043854 USD. See the [aggregate](mediated.json).

Aggregate prior 0 means standalone replication. Prior pilots and adaptive costs above were separate. There is no study-wide savings, teacher strength or certification claim.
