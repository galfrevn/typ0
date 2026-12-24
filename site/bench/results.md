# Agent benchmark

- Started: 2026-12-24T18:53:32Z
- Finished: 2026-12-24T18:54:35Z (63.1 s)
- Quick mode: False
- Machine: macOS-26.3.1-arm64-arm-64bit-Mach-O / arm64 (Apple M3 Pro, 11 CPUs)
- Load average: before 3.44, after 2.69

| Agent | Kind | Path | Version | SHA-256 |
| --- | --- | --- | --- | --- |
| typ0 | typ0 | ~/.local/bin/typ0 | typ0 0.1.0 | 7e5093f72ec1cf4baa3a527b9cabe856b9fa7fdad568195eef641abc0be7a754 |
| fx | fx | ~/.local/bin/fx | 0.0.21 | 1e1110a90e22f8314dd547f3178cb7bcd554682ed69fdc6ea89e45c8c2547760 |

Cells show median [min, p95] n=runs; n/a includes the reason.

## Startup latency

| Agent | help (ms) | version (ms) | status-like (ms) | version, 200 runs (ms) |
| --- | --- | --- | --- | --- |
| typ0 | 2.29 [min 2.18, p95 2.39] n=100 | 2.46 [min 2.17, p95 5.23] n=100 | n/a (typ0 has no status command) | 2.88 [min 2.31, p95 9.03] n=200 |
| fx | 2.66 [min 2.55, p95 2.79] n=100 | 2.79 [min 2.53, p95 5.42] n=100 | 3.98 [min 3.01, p95 9.68] n=100 | 3.23 [min 2.70, p95 9.81] n=200 |

- `/usr/bin/true` floor (200 runs): 2.15 [min 1.69, p95 7.92] n=200

## Size

| Agent | On disk (bytes) | On disk | Release download, gzip -9 (bytes) | Download |
| --- | --- | --- | --- | --- |
| typ0 | 295816 | 0.28 MiB | 287580 | 0.27 MiB |
| fx | 7907168 | 7.54 MiB | 5533658 | 5.28 MiB |

## Terminal first output

| Agent | Time to first 200 bytes on terminal (ms) |
| --- | --- |
| typ0 | 1.58 [min 1.44, p95 1.62] n=15 |
| fx | 3.48 [min 3.36, p95 3.64] n=15 |

## Interactive first frame and exit

| Agent | First byte (ms) | First frame (ms) | Exit after Ctrl+D (ms) | CPU (ms) | Peak RSS (MiB) | Runs |
| --- | --- | --- | --- | --- | --- | --- |
| typ0 | 3.59 [min 3.34, p95 16.28] n=12 | 3.59 [min 3.34, p95 16.28] n=12 | 0.40 [min 0.36, p95 1.97] n=12 | 3.25 [min 3.11, p95 13.99] n=12 | 1.92 [min 1.91, p95 1.94] n=12 | 12 |
| fx | 4.22 [min 3.97, p95 18.99] n=12 | 5.71 [min 5.46, p95 23.71] n=12 | 1.79 [min 1.66, p95 3.11] n=12 | 12.67 [min 11.97, p95 34.46] n=12 | 9.22 [min 9.08, p95 9.56] n=12 | 12 |

## Shell command overhead (heavy startup files)

| Agent | Per-call ms | PATH probe ms | Startup-file loads | Requests | Completed |
| --- | --- | --- | --- | --- | --- |
| typ0 | 1.00 [min 1, p95 2] n=100 | 2 [min 2, p95 2] n=1 | 0 | 102 | yes |
| fx | 15.00 [min 14, p95 15] n=100 | 16 [min 16, p95 16] n=1 | 1 | 102 | yes |

## Long scripted turn memory

| Agent | Peak RSS (MiB) | Peak footprint (MiB) | Requests/steps | Completed |
| --- | --- | --- | --- | --- |
| typ0 | 11.47 [min 11.47, p95 11.47] n=1 | 3.72 [min 3.72, p95 3.72] n=1 | 151/150 | yes |
| fx | 14.47 [min 14.47, p95 14.47] n=1 | 10.14 [min 10.14, p95 10.14] n=1 | 151/150 | yes |

## Streamed reply screen latency

| Agent | First word (ms) | Per-word lag (ms) | Full reply (ms) | Raw-mark frames | Runs |
| --- | --- | --- | --- | --- | --- |
| typ0 | 0.88 [min 0.26, p95 1.08] n=5 | 0.59 [min 0.48, p95 0.87] n=5 | 890.51 [min 884.22, p95 898.23] n=5 | 0 [min 0, p95 0] n=5 | 5 |
| fx | 7.06 [min 6.10, p95 8.04] n=5 | 15.38 [min 14.82, p95 16.46] n=5 | 896.73 [min 895.56, p95 899.95] n=5 | 0 [min 0, p95 0] n=5 | 5 |

## First-request bytes

| Agent | blank | code | rules | code-and-rules |
| --- | --- | --- | --- | --- |
| typ0 | 8783 | 8793 | 8992 | 9007 |
| fx | 15057 | 15075 | 15444 | 15444 |

## Grep content search vs local floor

| Agent | Agent grep tool (ms) | Local floor (ms) | Ratio | Files |
| --- | --- | --- | --- | --- |
| typ0 | 223.50 [min 172.00, p95 275.00] n=2 | 304.65 [min 295.14, p95 438.22] n=5 | 0.73 | 20001 |
| fx | 460.50 [min 270.00, p95 651.00] n=2 | 298.00 [min 281.04, p95 321.43] n=5 | 1.54 | 20001 |

- Local floor: rg -l -F --hidden --no-ignore; fixture files: 20001

## Idle interactive session memory

| Agent | RSS (MiB) | Footprint (MiB) | Idle seconds | Runs |
| --- | --- | --- | --- | --- |
| typ0 | 1.89 [min 1.89, p95 1.89] n=1 | 1.49 [min 1.49, p95 1.49] n=1 | 8.0 | 1 |
| fx | 8.72 [min 8.72, p95 8.72] n=1 | 5.11 [min 5.11, p95 5.11] n=1 | 8.0 | 1 |
