# Independent evaluation custody

## Separation and Access

Assign a custodian outside implementer accounts. Grant development, selection, and final access through disjoint accounts and disjoint chronological windows.

On withdrawal of a disclosed evaluation case, exclude the affected entries forever. The custodian retains withdrawal metadata separately. Do not send targets to developers.

## Required Private Invariants

- Target labels stay private to the custodian account.
- One project per sequence.
- One fork group per project.

These invariants are asserted by the supplied operator policy. The validator does not prove access control or reserve actual datasets.

## Expected Input Fields

A JSON object with top level keys `v`, `windows`, and `entries`.

- `v` integer `1`.
- `windows` an object keyed by `development`, `selection`, and `final`. Each value is a two element integer array `[start, end)` with `start > 0`, `end > start`, expressed as integer timestamps. Windows must be chronologically disjoint under the supplied split order.
- `entries` a non empty array. Each entry is an object with exactly these keys
  - `split` one of the three split names
  - `project`, `fork_group`, `family`, `sequence`, `case_id`, `provenance` identifiers matching `[a-z0-9_-]{1,64}`
  - `digest` lowercase 64 character hex
  - `time` integer timestamp inside the window for its split

The validator also enforces these checks on top of the fields above

- Unique keys within JSON objects.
- `project`, `fork_group`, `family`, and `sequence` each map to a single split across all entries.
- `digest` and `case_id` are globally unique.
- Within a split and a `sequence`, `time` strictly increases in entry order.
- Every split has at least one entry.

## Command

```
python3 tools/alpha/custody.py /path/to/manifest.json
```

The manifest file must be owned by the current user, have mode `0600`, be a regular file, not a symlink, and have link count `1`. Size limit is 4 MiB. No other limits apply beyond those field checks. After a bounded read, the validator compares descriptor metadata and rechecks visible file identity (device and inode and size, mode, link count, owner, modification and metadata timestamps) using nofollow on the final component. No guarantee is made about intermediate symlinks or a later change after the check, and no ACL proof is provided.

## Output

On success the tool prints JSON with `sha256` of the raw manifest bytes and per split `counts`. On any failure it exits with status `2` and no output.

The success output reports only as supplied. It does not attest that datasets are reserved or that access boundaries are enforced.
