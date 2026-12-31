# Development guide

Public operational example only. Do not import into production agent. Do not use for reserved exams. Keep verifier and tests supplied externally. The trusted host hashes the external tests and the verifier separately before and after, holding two distinct digest values. The candidate may not supply either digest. Pass those host computed values as `protected_before` and `protected_after`.

## Limits

Source must be bytes, at most 65536 bytes and 256 rows. Markers [commands], [menu], [end] must each appear once in order at line starts. Rows use name|alias|category|description. Menu indices are zero based, strictly increasing, and below row count. Names and nonempty aliases are unique tokens. Category is basic or advanced. Description is 1 to 80 printable ASCII characters without |. Visibility is public or internal. Position is an int from 0 to row count.

## Before

```text
head
[commands]
alpha||basic|Alpha command
beta||advanced|Beta command
[menu]
0
1
[end]
tail
```

## After

```text
head
[commands]
alpha||basic|Alpha command
gamma||basic|Gamma command
beta||advanced|Beta command
[menu]
0
1
2
[end]
tail
```

Insert gamma at position 1 as public. Old menu index 1 becomes 2 and new index 1 is added. Rows and menu match the verifier rule.

## Negative cases

Reject wrong position, duplicate name or alias, invalid token category description or visibility, changed prefix or suffix, missing or reordered markers, malformed rows, bad menu order or range, oversize source or rows, and mismatched protected digest. Reject any edit that does not insert exactly one row and remap menu indices correctly.
