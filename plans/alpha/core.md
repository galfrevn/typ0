# Alpha core

Historical [internal preview](preview.html) is the previous snapshot only.

Native control tuning on 2027-01-01 Darwin arm64 Blood 0.0.26. Each experiment used 31 warm alternating pairs after one warm-up per binary. Every sample recorded zero children. Results are raw observations only. No speed or percentile claim.

| Item | Record |
|---|---|
| Baseline before Alpha | 337960 bytes |
| Previous Alpha | 340328 bytes |
| Rejected candidate | Withholding inlining grew to 340464 bytes |
| Selected candidate | Reverse slash env check order to avoid unnecessary lookups, remove two forced non-inlining annotations, reuse length conversion, retain 4096 read to avoid extra reads |
| Rebuild | 339392 bytes, identical rebuild, SHA256 86fb654e602a76e26f5294ca94186d3273163fa805cd4e5859e1554e07d4c017 |
| Raw | 1009352 |
| Checks | 484 smoke and 7 PTY checks passed |

| Comparison | Condition | A vs B | p50 A vs B ms | p95 A vs B ms | Median paired ms | Notes |
|---|---|---|---|---|---|---|
| 1 | Concurrent with smoke | Original vs selected | 3.411 vs 3.294 | 4.805 vs 4.726 | -0.005 | |
| 2 | No concurrent smoke | Original vs selected | 3.390 vs 3.379 | 4.856 vs 6.859 | +0.126 | Two selected outliers 6.859 and 8.216ms |
| 3 | | Prior Alpha vs selected | 3.753 vs 4.310 | 5.273 vs 5.024 | -0.012 | Median idle RSS both 2195456 |

Median RSS for comparisons 1 and 2, original vs selected, was 2473984 vs 2195456.

Recorded regressions. Selected size was 339392 bytes against baseline 337960. Candidate withholding inlining grew to 340464 and was rejected. Comparison 2 recorded selected p95 6.859ms with selected outliers 6.859 and 8.216ms and median paired +0.126ms. Comparison 3 recorded selected p50 4.310ms against prior Alpha 3.753ms.

| PA record | Value |
|---|---|
| PA0 PA1 PA2 payload staging bytes excluding dependencies and manifests | 339392, 442338, 498632 |
| PA1 latest review | 141.410ms incl PTY |
| PA2 active observation | 24084480 RSS |

## Follow-up over 248 pairs

Eight predefined batches of 31 warm pairs each. One warm-up per batch excluded. Order alternated. Same physical binaries, new temporary home, full synchronized PTY frame and RSS after 2s, zero child processes. Measured in normal development use including G02 and other tests.

| Pooled timing (ms) | Median | p95 nearest rank | p99 | Max | RSS median B |
|---|---|---|---|---|---|
| Baseline | 3.873 | 5.155 | 6.464 | 11.379 | 2473984 |
| Candidate | 3.689 | 4.931 | 5.537 | 5.883 | 2195456 |

Median paired delta -0.064 ms. Earlier 31-pair p95 regression did not repeat in pooled results. Two batches showed higher candidate p95. No speedup claim or controlled attribution.

## Directory identity at the control boundary

Measured on Darwin arm64 at SHA `726061f666e97ac57c039d97ecd8af27727da40f8cff98cf2c5aa12215b39c56`.

Before selection, 3 of 15 PTY tests failed for mixed case project alias, Unicode normalization alias, and hardlink from outside into project. After selection, 15 of 15 passed. All four candidates passed all 15.

The selected design uses an auxiliary trusted single-link file. It passed all 15 PTY tests and had the smallest packed size. Identity uses root plus helper plus at most one ancestor status lookup, only when invoking a component. There is no lifetime guarantee and no protection against concurrent substitutions. Hardlinked installs are refused.

| Candidate | Packed bytes | Raw bytes |
|---|---:|---:|
| previous | 339392 | 1009352 |
| ancestry all parents | 340144 | 1009352 |
| two scans | 340608 | 1009352 |
| count then scan | 340376 | 1009352 |
| selected matching-depth helper | 340064 | 1009352 |

| State | Case | Median ms | p95 ms | n |
|---|---|---:|---:|---:|
| previous | regular | 23.047 | 27.298 | 21 |
| previous | deep32 | 23.408 | 27.201 | 21 |
| selected | regular | 23.922 | 29.643 | 21 |
| selected | deep32 | 24.030 | 28.211 | 21 |

Two-path full synthetic timings were taken after warmup, with 21 visits each. No speed claim. Samples start just before PTY send and stop at the unique displayed reply. They include helper launch and Python startup and exclude initial session startup.

## Packing verification

Raw executable 1,009,352 bytes. Compressed payload excluding launcher 330,454 bytes. Complete packed executable 340,528 bytes. Final candidate matches the original complete packed executable and raw file byte for byte via cmp. Complete executable SHA-256 is `919b782ed6811aa7719b8dacda72a015d7ca6075bc6a41b45245a55fe437b18c`.

Final encoder timings after guard and redundant lookup removal versus the original encoder. Measured 2027-01-01 on development macOS arm64 M3 Pro using four alternating pairs and unchanged d6bae72 raw file. n=4 per variant. Medians below.

| Variant | Wall s | CPU s | Peak RSS bytes |
|---|---|---|---|
| Original | 13.807 | 13.782 | 146,776,064 |
| Final encoder | 7.975 | 7.973 | 144,031,744 |

Row-minimum caching avoids rescanning unchanged pairs with triangular storage. Prior fixture byte equivalence remains true.

Parameter selection retained 96, best of 9 whole-opcode counts from 32 to 160 step 16, max 800 seeds. Parameter trials were separate from the final timing sample. Reducing to 400 seeds gave one 6.837 s trial but added 170 bytes. Model charge 3.2 to 3.6 saved 68 bytes in one case with no cross-platform evidence. Keep parameters. No startup or runtime claim is made.

## Explicit control startup measurements

On 2027-01-01 an M3 Pro Darwin arm64 shared development host ran Blood 0.0.26. Baseline bfb6daa had 337,960 packed bytes and SHA-256 17166045e57a43131c803d59874ade26f194df031baef9e4e0b8a9f59fdea82d. The candidate had 339,864 packed bytes, 1,009,352 raw bytes and packed SHA-256 03ac5065bc63b7148823a2bb692e5a284664622aef81b022bb6d4cd8a4e9fbd5. Prior packed size was 340,528. Independent packed and raw rebuilds matched. Eight batches used 31 alternating paired warmed PTY launches to synchronized first frame, giving 248 pairs. Each arm had one warmup per batch. Idle was measured after two seconds. Statistics use exact nearest rank p50, p95, p99 and max. Frame units are ms. Idle RSS and tree units are bytes. Tree equals RSS and idle children are zero. No speedup claim. [Aggregates](startup-direct.json).

| Metric | Baseline p50/p95/p99/max | Candidate p50/p95/p99/max | Paired median delta | Order effects baseline first / candidate first |
|---|---|---|---|---|
| Frame ms | 3.733/3.969/4.29/4.756 | 3.736/4.000/4.178/4.571 | -0.0095 | -0.022 / +0.0055 |
| Idle RSS bytes | 2,457,600/2,473,984/2,473,984/2,473,984 | 2,179,072/2,195,456/2,195,456/2,195,456 | -262,144 | -278,528 / -262,144 |

## Alpine Linux profile checks, 2027-01-02

This comparison covers baseline bfb6daa and candidate 427daac with [raw samples and staging records](linux-427daac.json). Host environment was M3 Pro arm64 macOS with Docker LinuxKit 6.10.14, Alpine 3.22.8, Python 3.12.16, and unprivileged offline containers. Each run used 31 alternating pairs with one warmup each, PTY launch to a synchronized frame containing /help, and /proc VmRSS after two seconds idle. Cross builds used Blood 0.0.26, LLVM 23.1.7, and Alpine musl.

The first series partly overlapped, then aarch64 was repeated without x86_64. ARM median increased both times. Emulated x86_64 results cannot predict native performance.

| Arch | Metric | bfb6daa | 427daac |
| --- | --- | --- | --- |
| aarch64 | packed bytes | 336696 | 339491 |
| aarch64 | median RSS bytes | 1617920 | 1626112 |
| aarch64 run 1 | p50 ms | 5.930 | 6.236 |
| aarch64 run 1 | p95 ms | 7.207 | 7.197 |
| aarch64 repeat | p50 ms | 5.974 | 6.183 |
| aarch64 repeat | p95 ms | 6.926 | 7.100 |
| x86_64 | packed bytes | 342163 | 344375 |
| x86_64 | median RSS bytes | 4726784 | 4734976 |
| x86_64 | p50 ms | 27.827 | 28.018 |
| x86_64 | p95 ms | 29.673 | 30.152 |

No idle children. No speed claim. Both passed headless and interactive smoke, seven control PTY checks, two native exits, 20 PA1 operations and six PA2 commands. Sampled PA2 active tree peaks 20885504 aarch64 and 35516416 x86_64. Both ran 176 Factory checks (PF0 24 PF1 10 PT0 85 PW0 29 PS0 28). G06 uses separate fixture binary cross compiled from identical recipe.blood (no compiler in guest), outside package bytes. Staging version 427daac for Factory and disposable signatures, 0.2.9 local fixture. Separately verified eight Linux-target manifests per arch using temporary Ed25519 keys on Darwin, each with 3 negative checks. Unsigned temporary installs. No release. No production or hosted certification.
