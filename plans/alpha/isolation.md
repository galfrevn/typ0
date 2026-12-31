# F11 · Offline attempt isolation

[The executor](../../tools/factory/isolation.py) provides two independent mechanisms. Both require the trusted host to check [permission](policy.md), [live authority](authority.md), the input manifest and resource bounds before dispatch. Every result still needs a live lease and independent verification. The base executable gains no process or storage at startup.

## Portable data operation

`edit_range(data, *, sha256, offset, expected, replacement, max_bytes)` returns a new byte string for one exact replacement. Supply the authorized file bytes and lowercase SHA-256 digest, a byte offset, original and replacement bytes and a positive ceiling of at most 1 MiB. An empty original inserts at a UTF-8 boundary. An empty replacement deletes. Invalid text, NUL, a stale file or fragment, an invalid offset and overflow fail with `ValueError`. Identical replacement returns the input unchanged.

This operation accepts only built-in data types. It takes no callback, executable, path, network connection, process, environment or file handle. The scheduler can discard the returned value on cancellation without rolling back a write. F03 supplies the selected bytes and verifies the permitted output. Do not pass untrusted code into the controller or execute the output.

## Native worker

The tested profile is macOS arm64 on Darwin 25.3.0. Other platforms can use the portable operation. Launching a native process requires the installed system sandbox, a trusted thin 64-bit Mach-O executable up to 16 MiB and its independent SHA-256 pin. Supply the absolute installation path and lowercase digest to `Launcher(binary, sha256)`. For F02 schema validation additionally pass `schema=path, schema_sha256=digest` for a pinned file up to 64 KiB. Only the selected schema is copied into the attempt. Keep the installation under operator control, outside candidate access. Upgrade via atomic replacement. Never modify installed files in place while executing. A private hard link keeps the selected inode stable across replacement. Read-only or cross-device installations use a private verified copy when linking is unavailable.

Use `async with launch(argv) as child` with host-constructed arguments. F02 sets `--no-save` and feeds bounded UTF-8 over standard input. Do not let a candidate choose programs, flags, schemas, profile paths or pins. A fresh private directory is the working directory, HOME and TMPDIR. Those are the only supplied environment entries. Standard error is discarded. No extra descriptors are inherited. The kernel profile permits loading the pinned executable and system libraries, plus reading the staged schema. It denies file writes, network access and process creation. Detach is prevented at creation. No shell or project scripts run.

The caller bounds elapsed time, resources and total output. The launcher supplies 64 KiB stream buffering, stops the worker on context exit, drains the pipe and waits for exit even during cancellation. Cleanup removes the private directory. A failed sandbox startup is a failure, with no unrestricted retry. On `Quarantined`, lost supervision or missing teardown evidence, fence further work and keep all reservations until the operator confirms retirement. A killed supervisor cannot attest to cleanup. This local profile supports one process, without arbitrary project builds, detached tasks or external inference.

## Development evidence

On 2026-12-31, Python 3.9.6 and 3.15.2 passed the following checks on the same Darwin host. The kernel tests ran outside a nested sandbox, where applying a second profile was denied. The nested case failed closed.

- A temporary native probe failed to read an unselected fixture, write it or create a file, bind loopback, fork, spawn itself into a detached session or run another executable. A synthetic environment marker was absent. Abrupt worker termination, repeated cancellation during launch and cancellation with a full unread pipe left no live worker or attempt directory.
- A synthetic typed worker exercised F02 with a pinned schema. The actual packed base executable returned version output. A headless call without credentials or network returned no result, exit 1 and unknown reported cost. No provider request left the machine.
- The probe's median warm end-to-end launch time over 12 attempts was 244.1 and 239.0 ms with per-attempt copying, then 13.5 and 13.4 ms with private links. The packed executable's first version call took 204.4 and 18.4 ms, followed by medians of 17.1 and 14.3 ms over five calls. OS cache state was uncontrolled. These include isolation and teardown, separate from interactive first-frame timing.
- A 64 KiB in-memory replacement took 33.9 and 33.1 microseconds per call in the median of five 100-call batches. Insertion, deletion, replacement and no-op checks passed. All 47 malformed or stale operations were rejected on each runtime.
