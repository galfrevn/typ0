# G08 Development Measurement Status

## Current joint-results status

The current harness run produced 264 observations on 12 novel synthetic inserts in two readiness-marked runtime modes `warm_interpreter` and `native_export`. Each task has a unique `task_id` and `initial_input_digest`. Each configuration receives the same input body, insert name, description, position request, mode readiness path and exact checks. Configurations are `baseline`, `joint` and the nine `loo_<component>` entries for `map`, `policies`, `programs`, `disagreement`, `selective_invalidation`, `prediction`, `optimistic_execution`, `speculation` and `evolution`. The 264 count is 12 tasks times 11 configurations times two modes. All observations completed with exact final-byte and idempotence checks. No model or inference was used. Selection, register, plan, branch, interpreter, evolution and idempotence calls use real local APIs through referenced modules.

The harness records `calls` as zero model or inference calls. Local helper invocation counts remain in observation details and are not summarized here. `tokens`, `cost` and `losing_costs` are unknown. Branch helper work, including discarded branches, is inside measured wall and CPU. Billing fees, token conversion, cost rates and human time are unavailable and unknown. Summary units are microseconds for wall, CPU and preload wall and bytes for RSS. Raw observations use nanoseconds, USD micro for cost and losing cost when known and counts for discarded branches.

### Temporary harness distinctions

`evolve.evolution` calls `trained.score` by resubstitution on the four training examples. The first returned boolean is recorded for the unchanged incumbent and the second for the challenger. Competition evidence and host verification are then evaluated. Qualification requires valid evidence, no critical result and challenger exactness on all four examples. This evaluation is resubstitution-only and uses no held-out set or retrained incumbent.

`prep.prep` provides fixed synthetic ranking and position inputs. With `map`, a fixed six-event coedit stream ranks `src/alpha`, `src/beta` and `src/gamma`. The coedit top read is `src/beta` and the frequency-only top read is `src/alpha`. With `policies`, a live rule resolves `P2` to position 2 and the explicit default is position 1. The harness drift input is this policy-driven shift. It is synthetic and outside observed repository history. Prediction takes the majority of `(2,2,1)` as position 2. It is verified and used when the policy gives position 2. It is unused when the explicit position is 1. Selective invalidation uses three synthetic evidence records. Enabled selective processing reuses one record and rechecks two. Disabled processing rechecks all three.

The branch path establishes sequential recheck only. Parallel and concurrent execution are outside its scope. `branches.branches` returns final bytes and a discarded count. The harness requires final bytes to equal registered bytes. Speculation-active configurations report 12 discarded branches across the 12 tasks. `baseline` and `loo_speculation` report 0.

Each observation enters `ready.ready(mode)` before trial timing, so preload wall is outside trial wall. Each run receives an isolated single-use binary even when the interpreter path is not invoked. Trial wall covers all selection, helper work, execution, branching and checks inside the ready context. Process CPU is parent trial CPU plus reaped child CPU. Child contribution can include launch and cleanup outside trial wall and cannot be separated from preload. Parent and child peak RSS are cumulative high-water marks and are not additive. `peak_memory` is their maximum.

### Joint measurements and nine paired contrasts

Candidate-minus-joint paired wall deltas are medians of within-task paired differences. A negative value means the candidate was faster than `joint`. Discarded totals are summed over 12 tasks.

`warm_interpreter`

| Config | n | Median wall us | Median CPU us incl child launch | Median paired wall delta vs joint us | Discarded total |
|---|---:|---:|---:|---:|---:|
| baseline | 12 | 321.9 | 7951.5 | -3341.6 | 0 |
| joint | 12 | 3710.4 | 11306.5 | 0.0 | 12 |
| loo_map | 12 | 3638.9 | 11592.5 | -36.1 | 12 |
| loo_policies | 12 | 3494.8 | 11016.0 | -157.0 | 12 |
| loo_programs | 12 | 3329.3 | 11197.5 | -317.4 | 12 |
| loo_disagreement | 12 | 3671.0 | 11418.5 | 6.5 | 12 |
| loo_selective_invalidation | 12 | 3615.9 | 11497.0 | -177.2 | 12 |
| loo_prediction | 12 | 3588.6 | 11068.5 | -73.1 | 12 |
| loo_optimistic_execution | 12 | 3578.6 | 11406.5 | -210.5 | 12 |
| loo_speculation | 12 | 3551.1 | 11273.5 | -74.0 | 0 |
| loo_evolution | 12 | 1829.2 | 9611.0 | -1961.2 | 12 |

`native_export`

| Config | n | Median wall us | Median CPU us incl child launch | Median paired wall delta vs joint us | Discarded total |
|---|---:|---:|---:|---:|---:|
| baseline | 12 | 320.1 | 8202.0 | -3318.8 | 0 |
| joint | 12 | 3638.9 | 11038.5 | 0.0 | 12 |
| loo_map | 12 | 3553.7 | 11154.0 | -31.3 | 12 |
| loo_policies | 12 | 3684.9 | 11189.0 | 5.9 | 12 |
| loo_programs | 12 | 3325.3 | 11312.5 | -251.7 | 12 |
| loo_disagreement | 12 | 3620.8 | 11277.5 | 23.7 | 12 |
| loo_selective_invalidation | 12 | 3526.3 | 11391.0 | -50.2 | 12 |
| loo_prediction | 12 | 3724.4 | 11422.0 | 48.8 | 12 |
| loo_optimistic_execution | 12 | 3530.1 | 11438.5 | -141.3 | 12 |
| loo_speculation | 12 | 3699.5 | 11705.5 | -51.9 | 0 |
| loo_evolution | 12 | 1877.1 | 9579.5 | -1785.8 | 12 |

Across observations, median preload wall was 9289.9 us. Maximum parent RSS was 36159488 bytes and maximum child RSS was 1490944 bytes. These are separate cumulative high-water marks and must not be added. The median paired native minus reference joint wall was -126.958 us.

The population is 12 synthetic tasks and 264 observations. It is too small and specialized for statistical inference, deployment conclusions or efficacy claims. Negative deltas are observations and do not establish evidence for activating any optimization. No optimization is recommended for activation.

## Earlier analyzer contract and partial status

`ablation.py` adds `analyze(plan, observations)` for frozen development trial summaries. The plan declares `plan_id`, unique `task_id` and `initial_input_digest` pairs, required configurations `baseline`, `joint` and nine `loo_<component>` entries, metrics `calls`, `tokens`, `cost`, `wall`, `cpu`, `peak_memory`, `discarded_branches` and `losing_costs`, runtime modes `warm_interpreter` and `native_export`, and `selection_and_checks_included=true`. Observations identify task, digest, configuration, mode, status and optional metrics. Oracle observations use oracle configuration and mode. Analysis covers both runtime modes and reports counts, sums, means and candidate-minus-reference deltas. It separates missing, failed, censored, unknown and invalid states. Ablations compare each LOO configuration with `joint`. Output sets `benefit_inferred=false`.

Earlier partial status had the nine paired LOO contrasts against `joint` missing in both runtime modes for `map`, `policies`, `programs`, `disagreement`, `selective_invalidation`, `prediction`, `optimistic_execution`, `speculation` and `evolution`. No warm interpreter or native export component contrast was established then. The current joint measurements above supersede that missing status. Historical notes report no release, no recommended speed gain, no net gain and interpreter fallback. Synthetic data must not support a benefit recommendation.

Historical local mechanism measurements lack paired component ablation trial structure. Cold native compile runs measured 1.40, 1.37 and 1.36 s for reference, insert and replace, with peak RSS 255721472, 256835584 and 256393216 bytes. Specialized insert median and p95 were 303.291 and 371.625 us. Reference insert values were 298.708 and 364.167 us. Specialized replace values were 315.375 and 391.125 us. Reference replace values were 315.333 and 693.542 us.

## Earlier development microbenchmark

Four synthetic shapes, 20 alternating pairs per contrast, Python 3.15 with tracemalloc. `scenarios.check` validated. Covered cases had all three arms exact. The covered contrast compared `disagreement.apply_chosen` with deterministic synthetic oracle, `synthesis.apply` and manual registration. Joint minus direct synthesis mean was +24 us wall, +25 us CPU, +8 peak allocated bytes. Joint minus manual was +927 us wall, +926 us CPU, +1973 peak bytes. Partial signal cases had all arms exact. Joint minus synthesis was +1996 us wall, +1993 us CPU, +1302 peak bytes. Joint minus manual was +2775 us wall, +2774 us CPU, +3139 peak bytes. Novel position failed or abstained. Novel category was exact for manual only. Others abstained or failed. Exceptions counted as failures. There was no inference, external scoring, efficacy claim or native comparison. Scope excluded the then absent full G08 warm interpreter and native joint.

## Compact replication recipe

Use existing Python and referenced modules without new dependencies. Run the replication harness externally. Build 12 task tuples from `learn.trained()`. They are `task_00` through `task_11`, names `local_insert_00` through `local_insert_11` and corresponding local synthetic registry descriptions. Hash the trained body, name, description, `basic`, `public` and requested position 0 into unique task digests. Build the frozen plan with 11 configurations, nine required metrics, two readiness-marked modes and `selection_and_checks_included=true`.

For each task, alternate configuration order on even and odd tasks. Alternate mode order by task and configuration index. For each configuration and mode, enter `ready.ready(mode)` and record preload wall separately. Start trial timing. Run `prep.prep` with enabled preparation components. Run `evolve.evolution(trained.examples, trained.score)` only when evolution is enabled. Run initial `commands.register` and require proposed bytes. Run `trained.plan` when programs or disagreement is enabled and require its expected bytes to equal registered bytes. Run the isolated binary on plan header plus body when programs are enabled and require the expected `proposed\n` frame. Run `branches.branches` and require final bytes to equal registered bytes. Run the idempotence `commands.register` and require unchanged with no value. Record trial wall, parent trial CPU plus child CPU, maximum parent or child high-water RSS, discarded branch count, local invocation details and unknown token, cost and losing-cost fields. Finish after 264 observations. Call `ablation.analyze(plan, observations)` and require success.

Referenced tracked modules include `tools.alpha.ablation`, `tools.alpha.history`, `tools.learning.policies`, `tools.factory.evidence` and `tools.learning.competition`. The harness uses local modules `prep`, `evolve`, `branches`, `commands`, `learn` and `ready`. Branch and plan execution uses real tracked modules `tools.factory.speculation`, `tools.factory.race`, `tools.learning.synthesis`, `tools.learning.disagreement`, `tools.learning.commands` and `tools.learning.recipe.blood`.

## Command registry comparison

We compared the registry at 9e5edc5 with the revised parser in sequential synthetic runs on Darwin arm64 with Python 3.15 on 2027-01-01. Both runs covered 12 tasks, 11 configurations and two modes, giving 264 observations per implementation. Both versions passed byte and idempotence checks. Independent checks found the same plans, input digests, paths and discarded totals. Neither run used inference.

Wall and CPU are medians per configuration per implementation in microseconds. w1 and w2 are original and new trial wall medians. c1 and c2 are original and new CPU medians. CPU includes reaped child launch. Trial wall is after readiness. dWus is median paired candidate minus original wall. disc is discarded branches per configuration per run.

| config | mode | w1us | w2us | c1us | c2us | dWus | disc |
| --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | warm_interpreter | 277.44 | 280.19 | 7127.00 | 7084.00 | 4.77 | 0 |
| baseline | native_export | 277.25 | 267.46 | 7327.00 | 7232.50 | -27.52 | 0 |
| joint | warm_interpreter | 3111.08 | 3055.69 | 9880.00 | 10039.50 | -7.98 | 12 |
| joint | native_export | 3182.33 | 3157.10 | 9967.50 | 9997.00 | -36.77 | 12 |
| loo_map | warm_interpreter | 3164.00 | 3045.10 | 9927.00 | 9941.00 | -86.25 | 12 |
| loo_map | native_export | 3160.19 | 3140.27 | 10054.50 | 9944.00 | -67.25 | 12 |
| loo_policies | warm_interpreter | 3198.71 | 3011.35 | 9987.00 | 9844.00 | -166.46 | 12 |
| loo_policies | native_export | 3064.04 | 3032.42 | 9884.00 | 9782.50 | -47.77 | 12 |
| loo_programs | warm_interpreter | 2802.92 | 2798.31 | 9761.00 | 9714.00 | -13.35 | 12 |
| loo_programs | native_export | 2833.75 | 2807.96 | 9810.50 | 9669.50 | -13.10 | 12 |
| loo_disagreement | warm_interpreter | 3081.56 | 3013.00 | 9949.50 | 9808.50 | -43.06 | 12 |
| loo_disagreement | native_export | 3157.67 | 3081.92 | 10122.00 | 9838.50 | -95.56 | 12 |
| loo_selective_invalidation | warm_interpreter | 3081.63 | 3033.42 | 9944.50 | 9779.50 | -33.02 | 12 |
| loo_selective_invalidation | native_export | 3064.54 | 3029.56 | 9870.50 | 9779.50 | -21.67 | 12 |
| loo_prediction | warm_interpreter | 3150.35 | 3045.79 | 10124.50 | 9873.50 | -105.12 | 12 |
| loo_prediction | native_export | 3054.10 | 3054.65 | 9893.50 | 9862.00 | -62.40 | 12 |
| loo_optimistic_execution | warm_interpreter | 2941.37 | 2873.12 | 9802.50 | 9722.00 | -80.79 | 12 |
| loo_optimistic_execution | native_export | 2916.29 | 2850.96 | 9680.00 | 9674.00 | -32.21 | 12 |
| loo_speculation | warm_interpreter | 2923.44 | 2854.94 | 9719.50 | 9721.50 | -66.21 | 0 |
| loo_speculation | native_export | 2919.33 | 2833.85 | 9675.50 | 9648.50 | -129.00 | 0 |
| loo_evolution | warm_interpreter | 1486.02 | 1482.48 | 8298.50 | 8287.50 | -18.75 | 12 |
| loo_evolution | native_export | 1523.42 | 1492.17 | 8284.00 | 8369.00 | -48.58 | 12 |

The warm baseline median wall increased from 277.44 to 280.19 microseconds for baseline warm_interpreter. Joint median CPU increased in both modes, from 9880.00 to 10039.50 microseconds in warm_interpreter and from 9967.50 to 9997.00 microseconds in native_export. Joint stays well above baseline in wall and CPU in both modes, with 12 discarded branches per configuration per run versus 0 for baseline. That discard contrast is consistent with added branch work, but discard count alone does not explain all elevated timings, since loo_speculation has 0 discards and remains far above baseline. Run order, shared host and synthetic data confound inference, so no activation recommendation follows.
