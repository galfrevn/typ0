# Paired development replay

## Corrected synthetic selection

The provisional six-case replay used two training edits from one revision. That violated revision uniqueness and is invalidated. This corrected replay uses three unique training revisions with one label per revision. Training labels are `monitor` at `f2cf4cb`, `export` at `cd364cc` and `redo` at `a0f20a0`. Five distinct later test labels are `remember`, `sandbox`, `race`, `doctor` and `check`.

F and F0 rotate which arm runs first. No real efficacy is claimed.

## Synthetic verifier and limits

The real independent synthetic verifier is `tools.factory.scenarios.check`, with manual `F0` and fallback via `register()`. The host declines the oracle callback. Reviewer selection concerns are accepted. The screen selected only positive revisions and provides no negatives. Synthetic fallback counts do not establish direct coverage.

## Measured synthetic result

| Metric | Value |
| --- | ---: |
| Test tickets | 5 |
| Direct learned coverage | 2 |
| Direct abstentions | 3 |
| Fallback used | 3 |
| Safe abstentions | 3 |
| F exact fit | 5 |
| F0 exact fit | 5 |
| Direct disagreements | 0 |
| False proposals | 0 |
| F only exact fit | 0 |
| F0 only exact fit | 0 |
| Transfer successes | 2 |

| Timing | CPU s | Wall s |
| --- | ---: | ---: |
| Public history | 0.032968 | 0.033479 |
| Synthetic acquisition | 0.017357 | 0.017872 |
| Total | 0.051638 | 0.052688 |

F acquisition CPU and wall time equal synthetic acquisition. F0 acquisition is 0. Local inference cost is USD 0.0. External USD is null.

## Historical screen unsupported

The L05 and L09 adapters are unsupported for C06, so historical F is unavailable and no schema transfer is used. The host declines the oracle callback. Historical observations remain unsupported measurement data. Activation is false for historical, real and synthetic scopes.

| Historical field | Value |
| --- | ---: |
| Tickets | 35 |
| Scored tickets | 0 |
| Exact fit | null |
| L05 exact format | false |
| Parser table present | 9 |
| Activation | false |
| Reason | `missing_exact_l05_fields` |

## Reproduce from root

python3 -I -B tools/alpha/paired.py --ledger build/replay.jsonl
python3 -I -B tools/alpha/shadow.py
