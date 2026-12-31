# Snapshot and Apply API

`snapshot(root, paths, *, permitted, ignored)` returns a sorted tuple of `(path, bytes)` pairs.

`apply(snap, patches, *, writable)` returns a sorted tuple of `(path, bytes)` pairs. Patches are `(path, old_sha256_hex, replacement_bytes)`. The digest must match the current entry, the path must be writable and in the snapshot, each path may be patched once, and the call is all-or-nothing.

`root` is an already-open directory file descriptor the caller trusts as immutable for the duration. All traversal is descriptor-relative with `O_NOFOLLOW`, so paths cannot escape.

Exact trusted allowlists: `permitted` for snapshot paths and `writable` for apply paths. Both must be `frozenset[str]`. Paths outside them are rejected. `ignored` is a `frozenset[str]` of case-folded prefixes whose traversal or descendants are refused. Denied segments and secret filename rules apply independently.

The credentials filter is best effort and never sufficient. Only reviewed secret-free inputs may be processed.

Quotas: 256 files, 1 MiB per file, 8 MiB total, 32 path components, 512 path chars, 128 component chars, 64 ignored entries. Regular-file, single-link, non-executable, and mid-read stability checks also apply. All processing is local only.