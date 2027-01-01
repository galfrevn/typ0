# Development route calibration

## Scope

Date 2027-01-01. Physical packed core 340328 bytes with SHA256 31ee4ea95f5e0c500a274e297f62470f4a7fb22af97dd929ba55191ecce55f54.

This covers local headless synthetic classification of 24 command inserts. The deterministic reference matched 24/24. Probe labels have strong cues and do not establish coding efficacy.

A and B are provider labels only and are not E02 product arms.

| Route | Model | Provider | Output limit | Quoted input USD per million tokens | Quoted output USD per million tokens |
| --- | --- | --- | --- | --- | --- |
| A | `deepseek/deepseek-v4.1-flash-1214` | OpenRouter Baidu | 2048 | $0.0225 | $0.09 |
| B | `deepseek/deepseek-v4.1-flash-1017` | OpenRouter PrimaLabs | 2048 | $0.05 | $0.30 |

Both routes use a 2048 output limit. Quoted prices are in USD per million input and output tokens. Model catalog attribution is [OpenRouter model catalog](https://openrouter.ai/api/v1/models).

## Paid results

| Arm | Observations | Completed | Failed | Correct | Incorrect | Charged nanodollars | Charged known | Charged missing | Prompt tokens | Completion tokens |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A | 24 | 23 | 1 | 17 | 6 | 2286582 | 23 | 1 | 3160 | 24873 |
| B | 24 | 21 | 3 | 13 | 8 | 8415946 | 22 | 2 | 2868 | 26531 |

There are 48 unique IDs. 45 are verified billed. v01-B was charged 394268 nanodollars but failed at the client.

Three IDs lack confirmed price and carry maximum reservations. v02-B and v04-B each carry 629145600 nanodollars. v03-A carries 335544320 nanodollars.

Completed records include 12 invalid finish codes, with 5 for A and 7 for B. These are treated as incorrect. Not all content was recovered.

Cost per success and total arm costs remain unknown because cost records are missing.

## Execution

The initial client limit was 60s and then 500s. Execution was interrupted. It was later sharded up to 3 concurrent requests per provider. No repeat or substitution was performed. Original failures are preserved.

## Calibration and sensitivity

The 24 pairs in [calibration.json](calibration.json) exist and are the exact inputs to `tools.alpha.calibration.analyze`.

Run the following command from the repository root.

```sh

python3 -B -c $'import json\nfrom tools.alpha.calibration import analyze\nprint(json.dumps(analyze(json.load(open("plans/alpha/calibration.json", encoding="utf-8"))), indent=2))'
```

| Pair outcome | Count |
| --- | --- |
| Both success | 12 |
| Both failure | 6 |
| Control only success | 5 |
| Candidate only success | 1 |
| Discordant total | 6 |

The discordance rate is 0.25. The Wilson upper95 is 0.449. The target half width is 0.02 and z is 1.96. The IID required tickets are 4312.

| Design effect | Required tickets |
| --- | --- |
| 1.0 | 4312 |
| 1.5 | 6468 |
| 2.0 | 8624 |
| 3.0 | 12936 |

These design effects are transparent scenarios, not estimated from the project bootstrap. Only one project is present. Project clustering is not estimated.

The 20-pair sensitivity excludes client failures. Control successes are 15 and candidate successes are 12, with delta -0.15. Control cost is 1923476 nanodollars and candidate cost is 7438716 nanodollars. Relative savings per success is -3.83. Paired counts are both success 12, both failure 5, control only success 3, candidate only success 0 and discordant 3. Bootstrap confidence intervals are unavailable.

A separate 13-pair sensitivity excludes both client failures and invalid decisions. It has 12 successes in each arm, independently checked. This subset is likely selective and biased.

## Limits

No 7200 episode projection is made.

No generalization beyond this data is claimed.

These numbers authorize no external spending.

## Headless effort diagnostic

On 2027-01-01 UTC on Darwin arm64, the candidate was 339864 bytes. [Observed trials](effort.json) records the SHA256 hashes and observed pairs. The local headless ask forwards each approved synthetic prompt through a loopback harness with no retries. Exact answer checking stripped surrounding whitespace and matched one reference without executing generated code. The fixed model was `deepseek/deepseek-v4.1-flash-1214` via OpenRouter Baidu with a 2048 output cap and no fallback. Prompt and output prices were quoted at USD 0.03 and 0.12 per million tokens. An independent ledger check matched all 24 entries, with receipts rounded up to nanodollars and total charges of 179339 nanodollars.

Twelve fresh synthetic Python multiple-choice replacements placed each correct option three times. Each pair was answered both ways, with none first on odd cases and low first on even cases. Only low was correct on q03, and both were correct on the other eleven.

Per-match cost includes misses and excludes developer time and experiment setup. Overall correctness was 23 of 24. A single run of one family cannot establish a saving on complete tasks. No change to defaults or the sealed study follows.

| Setting | Correct | Prompt tokens | Completion tokens | Reasoning tokens | Charged nanodollars |
|---|---|---:|---:|---:|---:|
| none | 11 | 1335 | 65 | 0 | 47377 |
| low | 12 | 1647 | 699 | 632 | 131962 |

| Setting | Per-match cost including failures nanodollars | Median local harness wall time ms including endpoint quote |
|---|---:|---:|
| none | 4307.0 | 1134.0 |
| low | 10996.833 | 1344.0 |
| Overall | 7797.347826 | 1256.5 |
