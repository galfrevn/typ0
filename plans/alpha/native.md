# L12 Offline Development Experiment

The [exporter.py](../../tools/learning/exporter.py) module was invoked via import on Darwin 25.3.0 arm64 with runtime 0.0.26 (26b18274). No new dependencies or C files were added and no public contract changed.

Cold `/usr/bin/time -lp` used an isolated fresh scratch compile then run with `--offline --release` and EOF. The toolchain was fixed, the environment was stripped, and `sandbox-exec` denied network and writes outside scratch except `/dev/null`.

| Case | Time (s) | Peak RSS (bytes) |
| --- | ---: | ---: |
| Reference | 1.40 | 255721472 |
| Insert | 1.37 | 256835584 |
| Replace | 1.36 | 256393216 |

Each executable was 218592 bytes.

Separate benchmark variants emit ready LF before reading stdin. Each ran via `sandbox-exec` with denied network, writes, and fork. Twelve cases per opcode checked equality and opposite opcode abstained. Forty-one alternating runs per arm used one valid public example.

| Opcode | Arm | Median (µs) | p95 (µs) | Median incl. launch (ms) | p95 incl. launch (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| Insert | Reference | 298.708 | 364.167 | 8.645 | 9.224 |
| Insert | Specialized | 303.291 | 371.625 | 8.664 | 9.388 |
| Replace | Reference | 315.333 | 693.542 | 8.996 | 17.770 |
| Replace | Specialized | 315.375 | 391.125 | 8.915 | 9.886 |

Timings run from readiness through stdin, stdout, and process exit in microseconds. Combined child max RSS per series from `getrusage` was 1523712 and 1556480 bytes.

| Artifact | SHA-256 |
| --- | --- |
| Compiler | `24396022cdd65d8bbf61c8f4d4e3e091847107a4add767a15f679929cf5aef7b` |
| Template | `860fee564a0b4d17b5cbd5890200e5de5f04ca070cfdf7c8b6687f8d8a59de2d` |
| Native insert binary | `fffeb6f8aac530a022043591704246040ed8e83ba75127897e0f72433acb5a51` |
| Native replace binary | `e3235a91bd08454afe196a84af519f7fb9bea5d3d24aecdef441a30a6d5d14ca` |

## Trusted Host Obligations

`export` verifies the template digest and unique layout before replacement. `choose_native` pins `template_digest`, `output_binary`, `inputs`, `compiler`, `operation`, `policy`, `sandbox`, `platform`, and `workload`. It requires equal output and rejection, valid hex pins, supported opcode, positive use count, nonnegative timings, unexpired lease, and ten percent projected gain unless distribution-only is authorized.

## Decision

No release was made. No speed gain is recommended. No net gain, no activation, fall back to the interpreter.
