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
