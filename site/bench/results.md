# Agent benchmark

- Started: 2026-12-24T02:47:25Z
- Finished: 2026-12-24T02:48:26Z (60.9 s)
- Quick mode: False
- Machine: macOS-26.3.1-arm64-arm-64bit-Mach-O / arm64 (Apple M3 Pro, 11 CPUs)
- Load average: before 2.18, after 1.61

| Agent | Kind | Path | Version | SHA-256 |
| --- | --- | --- | --- | --- |
| typ0 | typ0 | ~/.local/bin/typ0 | typ0 0.0.2 | 93c3ac7d5b0e45ee2721babed2af630e4aae3c85d2d481b2838638865e183905 |
| fx | fx | ~/.local/bin/fx | 0.0.21 | 1e1110a90e22f8314dd547f3178cb7bcd554682ed69fdc6ea89e45c8c2547760 |

Cells show median [min, p95] n=runs; n/a includes the reason.

## Startup latency

| Agent | help (ms) | version (ms) | status-like (ms) | version, 200 runs (ms) |
| --- | --- | --- | --- | --- |
| typ0 | 2.17 [min 1.96, p95 2.35] n=100 | 2.18 [min 2.01, p95 2.41] n=100 | n/a (typ0 has no status command) | 2.19 [min 1.93, p95 2.40] n=200 |
| fx | 2.60 [min 2.35, p95 2.89] n=100 | 2.59 [min 2.40, p95 2.86] n=100 | 2.78 [min 2.56, p95 3.12] n=100 | 2.60 [min 2.26, p95 2.82] n=200 |

- `/usr/bin/true` floor (200 runs): 1.68 [min 1.51, p95 1.94] n=200

## Size

| Agent | On disk (bytes) | On disk | Release download, gzip -9 (bytes) | Download |
| --- | --- | --- | --- | --- |
| typ0 | 213736 | 0.20 MiB | 200250 | 0.19 MiB |
| fx | 7907168 | 7.54 MiB | 5533658 | 5.28 MiB |

## Terminal first output

| Agent | Time to first 200 bytes on terminal (ms) |
| --- | --- |
| typ0 | 1.29 [min 1.19, p95 1.47] n=15 |
| fx | 3.29 [min 3.09, p95 3.71] n=15 |

## Interactive first frame and exit

| Agent | First byte (ms) | First frame (ms) | Exit after Ctrl+D (ms) | CPU (ms) | Peak RSS (MiB) | Runs |
| --- | --- | --- | --- | --- | --- | --- |
| typ0 | 3.28 [min 3.16, p95 5.51] n=12 | 3.28 [min 3.16, p95 5.51] n=12 | 0.37 [min 0.34, p95 0.63] n=12 | 2.88 [min 2.78, p95 5.62] n=12 | 1.78 [min 1.78, p95 1.78] n=12 | 12 |
| fx | 4.15 [min 3.78, p95 6.89] n=12 | 5.67 [min 5.13, p95 9.21] n=12 | 1.69 [min 1.58, p95 26.64] n=12 | 12.79 [min 11.41, p95 17.72] n=12 | 9.28 [min 9.16, p95 9.38] n=12 | 12 |

## Shell command overhead (heavy startup files)

| Agent | Per-call ms | PATH probe ms | Startup-file loads | Requests | Completed |
| --- | --- | --- | --- | --- | --- |
| typ0 | 1.00 [min 1, p95 2] n=100 | 1 [min 1, p95 1] n=1 | 0 | 102 | yes |
| fx | 14.00 [min 13, p95 15] n=100 | 15 [min 15, p95 15] n=1 | 1 | 102 | yes |

## Long scripted turn memory

| Agent | Peak RSS (MiB) | Peak footprint (MiB) | Requests/steps | Completed |
| --- | --- | --- | --- | --- |
| typ0 | 11.52 [min 11.52, p95 11.52] n=1 | 3.66 [min 3.66, p95 3.66] n=1 | 151/150 | yes |
| fx | 14.56 [min 14.56, p95 14.56] n=1 | 10.17 [min 10.17, p95 10.17] n=1 | 151/150 | yes |

## Streamed reply screen latency

| Agent | First word (ms) | Per-word lag (ms) | Full reply (ms) | Raw-mark frames | Runs |
| --- | --- | --- | --- | --- | --- |
| typ0 | 0.98 [min 0.76, p95 1.25] n=5 | 0.81 [min 0.68, p95 0.95] n=5 | 884.83 [min 882.62, p95 888.98] n=5 | 0 [min 0, p95 0] n=5 | 5 |
| fx | 8.31 [min 7.34, p95 8.46] n=5 | 15.21 [min 14.27, p95 15.39] n=5 | 893.21 [min 889.10, p95 900.45] n=5 | 0 [min 0, p95 0] n=5 | 5 |

## First-request bytes

| Agent | blank | code | rules | code-and-rules |
| --- | --- | --- | --- | --- |
| typ0 | 7592 | 7602 | 7702 | 7717 |
| fx | 15057 | 15075 | 15444 | 15444 |

## Grep content search vs local floor

| Agent | Agent grep tool (ms) | Local floor (ms) | Ratio | Files |
| --- | --- | --- | --- | --- |
| typ0 | 195.50 [min 144.00, p95 247.00] n=2 | 309.43 [min 290.56, p95 811.97] n=5 | 0.63 | 20001 |
| fx | 428.50 [min 239.00, p95 618.00] n=2 | 321.00 [min 316.03, p95 355.84] n=5 | 1.33 | 20001 |

- Local floor: rg -l -F --hidden --no-ignore; fixture files: 20001

## Idle interactive session memory

| Agent | RSS (MiB) | Footprint (MiB) | Idle seconds | Runs |
| --- | --- | --- | --- | --- |
| typ0 | 1.78 [min 1.78, p95 1.78] n=1 | 1.39 [min 1.39, p95 1.39] n=1 | 8.0 | 1 |
| fx | 9.00 [min 9.00, p95 9.00] n=1 | 5.41 [min 5.41, p95 5.41] n=1 | 8.0 | 1 |
