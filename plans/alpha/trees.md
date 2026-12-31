# Integration note

`trees.build(base, paths, hunks, patches, head=..., destination=..., policy=..., verifier=...)` assumes a canonical `base` snapshot and `snapshot.apply` behavior. It returns `Build(view, delivery, identity)`. `trees.check(current, approved, verified)` requires equal ten-element identities and the first four values to satisfy `_id`.

Hashing is SHA-256 with domain separation plus type and length framing. `identity` hashes base, sorted paths, hunks, view, patches and full delivery. Hunks are limited to 256 and 8 MiB, ordered, nonoverlapping and checked against base bytes.

Limitations include no signatures or trust establishment and no direct publishing capability. The host must rebuild a fresh snapshot and identity immediately before release, run `check`, and reject private content before use. Unselected inputs are always excluded from view construction and cannot affect patched delivery. Any `context_only` hunk rejects all patches, so worker edits are disallowed for context-only builds.
