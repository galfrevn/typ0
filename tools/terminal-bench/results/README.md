# Coding agent measurements

See the [21-task comparison with DeepSeek and Muse](nightly.md) and the [earlier three-task pilot](models.md). The tables below cover the release and a separate GLM follow-up.

Recorded on an Apple M3 Pro running macOS 26.3.1. Updated 2026-12-30T22:04-03:00.

**typ0 v0.2.9 had the lowest median execution time among five agents on both Terminal-Bench subsets.** On GLM it passed 54 of 63 attempts, one fewer than Pi and OpenCode. On Mistral it passed 6 of 9, two fewer than Pi. Pikachu had the lowest estimated cost per success on GLM and OpenCode on Mistral, comparing only attempts metered for all five.

[GLM results](#glm-53-flashx) · [Mistral results](#mistral-5-flash) · [Later build](#separate-glm-comparison-after-the-release)

## Native macOS startup

Each executable started once to warm the cache, then 11 times in shuffled order, with an empty profile each time. Docker workloads ran concurrently. First screen includes login or setup. Memory is median main-process RSS after two seconds. No prompts were sent. [Raw samples and binary digests](https://github.com/galfrevn/typ0/blob/bfb6daa534b2dd88b8367db5b3311a541aa86d83/site/bench/compare.json).

| Agent | Version | Bytes | First screen | RSS |
| --- | --- | ---: | ---: | ---: |
| typ0 | 0.2.9 | 336,312 | 6.52 ms | 2.21 MB |
| fx | 0.0.21 | 7,907,168 | 14.16 ms | 26.44 MB |
| Pi | 1.12.0 | 103,905,122 | 282.14 ms | 117.82 MB |
| OpenCode | 2.4.5 | 235,846,720 | 1720.43 ms | 237.58 MB |
| Codex | 0.174.0 | 279,061,520 | 182.07 ms | 79.97 MB |
| Claude Code | 2.1.358 | 339,743,312 | 96.70 ms | 114.02 MB |

## Terminal-Bench 2.1 subsets

These are independent runs on selected tasks. They do not give a full-suite score. The two sets overlap and use different concurrency. Compare agents within each model only.

We used Harbor 0.32.0 under Linux x86-64 emulation in Docker. The five agents received the same model and high reasoning effort setting through OpenRouter. Each model had one provider at launch. We requested restrictions on native web tools. The [tool audit](models.md#native-web-tool-audit) found an exception in fx. Shell commands could access the network. [Protocol and commands](../README.md).

The five-agent runs use the [published v0.2.9 Linux x86-64 binary](https://github.com/galfrevn/typ0/releases/tag/v0.2.9) for typ0, with SHA-256 `544dbecb70a76db1285ced5404ad7cdcded8b144a8ad63dc077155f2c10393a6`. The other agents are fx 0.0.21, OpenCode 2.7.0, Pi 1.12.0 and Pikachu 1.1.2.

Each comparison includes only task and pass pairs recorded for all five agents. A reward of 1 counts as a pass even if the agent exited with an error. Missing rewards count as failures. The last column of the pass table keeps only pairs for which every agent received a reward. Execution times include failures and exclude setup and verification. Docker load varied during the runs. A fast failure can lower the median. Nine GLM attempts lacked a verdict. Eight ended with a verifier timeout and one with an agent timeout. The CSV files flag the pairs used in each table as matched, all_verified and all_metered.

### GLM 5.3 FlashX

`z-ai/glm-5.3-flashx` via Z.AI.

315/315 attempts recorded. 63/63 matched attempts per agent. We ran 21 tasks in 3 passes with concurrency 3 per agent. [Trial data](glm.csv).

| Agent | Passed | Unverified | Median execution | Mean execution | Median setup | All five verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| OpenCode | 55/63 (87.3%) | 1 | 56.7 s | 132.9 s | 309.9 s | 54/61 (88.5%) |
| Pi | 55/63 (87.3%) | 2 | 53.0 s | 122.0 s | 109.7 s | 55/61 (90.2%) |
| Pikachu | 54/63 (85.7%) | 2 | 61.0 s | 128.8 s | 106.9 s | 54/61 (88.5%) |
| typ0 | 54/63 (85.7%) | 2 | 46.9 s | 135.3 s | 103.5 s | 54/61 (88.5%) |
| fx | 52/63 (82.5%) | 2 | 84.6 s | 175.3 s | 99.3 s | 52/61 (85.2%) |

The fx logs show one `web_fetch` call to Hugging Face on each pass of `count-dataset-tokens`. Excluding these three attempts for every agent, OpenCode passed 53/60, Pi and the release each passed 52/60, Pikachu passed 51/60 and fx passed 49/60. The release still had the lowest median execution time at 42.9 s.

On the 61 attempts with a verdict for all five, Pi and v0.2.9 both passed 52 and both failed four. Of the five where the two disagreed, Pi passed three and v0.2.9 passed two. In the comparison between OpenCode and v0.2.9, each passed five that the other missed. Two attempts without a verdict for v0.2.9 count as failures in the full table. Pi had the lowest mean execution time.

| Agent | Pass 1 | Pass 2 | Pass 3 | Median on common successes |
| --- | ---: | ---: | ---: | ---: |
| typ0 | 18/21 (85.7%) | 18/21 (85.7%) | 18/21 (85.7%) | 35.1 s |
| fx | 17/21 (81.0%) | 17/21 (81.0%) | 18/21 (85.7%) | 62.8 s |
| OpenCode | 17/21 (81.0%) | 20/21 (95.2%) | 18/21 (85.7%) | 52.5 s |
| Pi | 19/21 (90.5%) | 18/21 (85.7%) | 18/21 (85.7%) | 44.0 s |
| Pikachu | 18/21 (85.7%) | 17/21 (81.0%) | 19/21 (90.5%) | 49.5 s |

The timing column uses only the 40 attempts per agent that all five solved. Each pass column uses all matched attempts in that pass.

**Comparable spend** covers 61/63 matched attempts per agent with metering available for all five. Cached tokens are part of input. Costs cover recorded model calls, including reported reasoning tokens. Auxiliary calls may be missing. Estimates use one price schedule per million tokens for uncached input, cached input and output respectively ($0.37, $0.075, $1.25). Cost per success includes spending on failures. These are estimates from reported usage. Provider charges may differ.

| Agent | Passed | Input | Cached | Output | Estimated USD | USD / success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pikachu | 54/61 | 4,178,425 | 3,716,864 | 263,372 | $0.7788 | $0.01442 |
| Pi | 54/61 | 5,608,116 | 5,118,272 | 284,726 | $0.9210 | $0.01706 |
| typ0 | 53/61 | 5,703,012 | 5,125,696 | 316,442 | $0.9936 | $0.01875 |
| OpenCode | 54/61 | 10,040,755 | 9,281,152 | 355,318 | $1.4213 | $0.02632 |
| fx | 51/61 | 10,928,934 | 10,053,824 | 460,140 | $1.6530 | $0.03241 |

### Mistral 5 Flash

`mistralai/mistral-5-flash` via Mistral.

45/45 attempts recorded. 9/9 matched attempts per agent. We ran 3 tasks in 3 passes with concurrency 1 per agent. [Trial data](mistral.csv).

| Agent | Passed | Unverified | Median execution | Mean execution | Median setup | All five verified |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Pi | 8/9 (88.9%) | 0 | 56.6 s | 199.5 s | 102.1 s | 8/9 (88.9%) |
| Pikachu | 7/9 (77.8%) | 0 | 32.5 s | 150.0 s | 76.6 s | 7/9 (77.8%) |
| fx | 7/9 (77.8%) | 0 | 54.9 s | 231.5 s | 82.2 s | 7/9 (77.8%) |
| OpenCode | 6/9 (66.7%) | 0 | 44.5 s | 163.2 s | 435.5 s | 6/9 (66.7%) |
| typ0 | 6/9 (66.7%) | 0 | 23.3 s | 272.7 s | 86.7 s | 6/9 (66.7%) |

All five agents passed each attempt on two of the three tasks. The entire difference in pass rates came from the remaining task, `raman-fitting`. Pi passed twice and v0.2.9 failed three times, including two 900-second timeouts. Those three failures account for 95% of the release's execution time on this subset. Pikachu had the lowest mean execution time.

| Agent | Pass 1 | Pass 2 | Pass 3 | Median on common successes |
| --- | ---: | ---: | ---: | ---: |
| typ0 | 2/3 (66.7%) | 2/3 (66.7%) | 2/3 (66.7%) | 20.1 s |
| fx | 2/3 (66.7%) | 2/3 (66.7%) | 3/3 (100.0%) | 34.1 s |
| OpenCode | 2/3 (66.7%) | 2/3 (66.7%) | 2/3 (66.7%) | 36.4 s |
| Pi | 3/3 (100.0%) | 2/3 (66.7%) | 3/3 (100.0%) | 40.8 s |
| Pikachu | 2/3 (66.7%) | 3/3 (100.0%) | 2/3 (66.7%) | 23.6 s |

The timing column uses only the 6 attempts per agent that all five solved. Each pass column uses all matched attempts in that pass.

**Comparable spend** covers 7/9 matched attempts per agent with metering available for all five. Cached tokens are part of input. Costs cover recorded model calls, including reported reasoning tokens. Auxiliary calls may be missing. Estimates use one price schedule per million tokens for uncached input, cached input and output respectively ($0.105, $0.0125, $0.3). Cost per success includes spending on failures. These are estimates from reported usage. Provider charges may differ.

| Agent | Passed | Input | Cached | Output | Estimated USD | USD / success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| OpenCode | 6/7 | 1,016,961 | 915,968 | 35,475 | $0.0327 | $0.00545 |
| Pikachu | 7/7 | 1,075,480 | 941,568 | 44,150 | $0.0391 | $0.00558 |
| fx | 6/7 | 1,146,447 | 956,416 | 63,894 | $0.0511 | $0.00851 |
| typ0 | 6/7 | 1,574,511 | 1,455,104 | 71,363 | $0.0521 | $0.00869 |
| Pi | 6/7 | 1,937,183 | 1,736,192 | 52,258 | $0.0585 | $0.00975 |

## Separate GLM comparison after the release

We also ran [commit a061b39](https://github.com/galfrevn/typ0/commit/a061b39578d5f9e544930ab290f7ac08977188e6) with shorter instructions and a faster tool filter. This build still prints 0.2.9. Its Linux x86-64 binary is 338,027 bytes with SHA-256 `3a8f1873287719095b911848bd777ff4b8e385a0b30c09da56cf8a4006b8e715`. These results are separate from the five-agent comparison. The two builds started at different times with different host load and may have shared a provider cache. These timings are observational. A shared spend threshold cancelled the final supplementary attempt (tune-mjcf, pass 3) before verification. We resumed just that attempt and preserved the other 62 results. The interrupted attempt is excluded from the tables.

63/63 supplementary attempts recorded. Pass rates and medians cover 63 matched task and pass pairs. Token and spending totals cover the 58 pairs with measurements for both builds. [Supplementary trial data](glm-main.csv).

| Build | Passed | Median execution | Input | Output | Estimated USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| v0.2.9 | 54/63 (85.7%) | 46.9 s | 5,223,630 | 286,782 | $0.9084 |
| a061b39 | 55/63 (87.3%) | 48.4 s | 4,329,045 | 246,928 | $0.7685 |

With verifier results for both builds, v0.2.9 passed 54/61 (88.5%) and a061b39 passed 53/61 (86.9%). The lead reverses when we exclude missing rewards. These runs do not establish a gain in accuracy. The later verification change in [76298d7](https://github.com/galfrevn/typ0/commit/76298d7f3f174d0290ad4a883e37427546dba4ca) is outside this comparison.
