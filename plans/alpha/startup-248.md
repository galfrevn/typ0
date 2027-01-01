# Startup Benchmark

## Method

8 batches of 31 paired warmed PTY launches were measured to synchronized first frame. Each batch used one warmup per arm and alternating order. Each sample used 2 seconds idle. Total 248 paired observations per arm. Host was M3 Pro Darwin arm64 with other development running.

## Frame and RSS

Percentiles use nearest rank. RSS is bytes with KiB in parentheses.

| Metric | Arm | p50 | p95 | p99 | max |
|---|---:|---:|---:|---:|---:|
| frame_ms | baseline | 3.753 | 4.071 | 4.651 | 6.039 |
| frame_ms | candidate | 3.747 | 4.085 | 4.883 | 5.627 |
| RSS bytes | baseline | 2457600 (2400 KiB) | 2473984 (2416 KiB) | 2473984 (2416 KiB) | 2473984 (2416 KiB) |
| RSS bytes | candidate | 2473984 (2416 KiB) | 2490368 (2432 KiB) | 2490368 (2432 KiB) | 2490368 (2432 KiB) |

## Paired medians

Conventional paired median is the median of candidate minus baseline per pair. Units are ms for frame, bytes for RSS and tree, and count for children.

| Metric | Paired median conventional | Baseline first | Candidate first |
|---|---:|---:|---:|
| frame_ms | -0.021 | -0.011 | -0.0255 |
| rss_bytes | 32768 | 32768 | 24576 |
| tree_bytes | 32768 | 32768 | 24576 |
| children | 0 | 0 | 0 |

## Batch variation

Per-batch paired frame medians in ms are -0.035, -0.027, -0.032, -0.041, 0.016, 0.051, 0.019, -0.025. Range is -0.041 to 0.051 ms.

## Limitations

Shared host with other development running. No isolated or cold claim. Warmed PTY launches only. 8 batches limit batch-level inference. Batch variation is material relative to the paired median. No speed claim is made.

## Artifacts

Original bfb6daa 337960 bytes sha256 17166045e57a43131c803d59874ade26f194df031baef9e4e0b8a9f59fdea82d. Candidate source at 3dbeff0 340064 bytes sha256 726061f666e97ac57c039d97ecd8af27727da40f8cff98cf2c5aa12215b39c56. Aggregate [startup-248.json](startup-248.json).
