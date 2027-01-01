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

## Registration measurements

Measurements ran 2027-01-01 on shared Darwin arm64, Python 3.9 then 3.15.

The revised parser tracks row offsets, verifies name and alias uniqueness on bytes, releases the set, reuses the unchanged menu prefix, and accepts only plain strings for category and visibility. Validation covered 6640 fixed scenarios, 10000 seeded randomized inputs, 1240 successful replays per interpreter, and zero ordinary-value differences. Cases included public middle insertion in 2, 64, 255 rows with aliases and all visible, reapplication after inserting into 255 rows, and malformed 65536-byte repeated-newline rows or menu.

Medians used 13 alternating 20-call batches. Peak is one separate warmed call. Logs list per-variant wall us, process CPU us, traced peak bytes. Only registration on public development examples was timed.

| Case | Interpreter | Variant | Wall us | Process CPU us | Traced peak bytes |
| --- | --- | --- | --- | --- | --- |
| valid_2 | Python 3.9 | baseline | 10.044 | 10.000 | 2613 |
| valid_2 | Python 3.9 | revised | 5.696 | 5.700 | 1812 |
| valid_64 | Python 3.9 | baseline | 136.433 | 136.350 | 32524 |
| valid_64 | Python 3.9 | revised | 68.731 | 68.650 | 14590 |
| valid_255 | Python 3.9 | baseline | 518.104 | 518.050 | 130251 |
| valid_255 | Python 3.9 | revised | 263.863 | 263.850 | 53226 |
| idempotent_255 | Python 3.9 | baseline | 417.256 | 417.250 | 116572 |
| idempotent_255 | Python 3.9 | revised | 236.385 | 236.250 | 53262 |
| malformed_row_64k | Python 3.9 | baseline | 402.267 | 402.200 | 694708 |
| malformed_row_64k | Python 3.9 | revised | 30.665 | 30.700 | 1554 |
| malformed_menu_64k | Python 3.9 | baseline | 502.579 | 502.600 | 694949 |
| malformed_menu_64k | Python 3.9 | revised | 26.558 | 26.550 | 1634 |
| valid_2 | Python 3.15 | baseline | 5.760 | 5.750 | 2457 |
| valid_2 | Python 3.15 | revised | 2.994 | 3.000 | 1872 |
| valid_64 | Python 3.15 | baseline | 89.860 | 89.850 | 30540 |
| valid_64 | Python 3.15 | revised | 40.160 | 40.000 | 14510 |
| valid_255 | Python 3.15 | baseline | 352.467 | 352.450 | 122155 |
| valid_255 | Python 3.15 | revised | 156.490 | 156.500 | 53146 |
| idempotent_255 | Python 3.15 | baseline | 293.131 | 293.000 | 108296 |
| idempotent_255 | Python 3.15 | revised | 142.565 | 142.550 | 53182 |
| malformed_row_64k | Python 3.15 | baseline | 343.429 | 341.900 | 694668 |
| malformed_row_64k | Python 3.15 | revised | 44.081 | 44.100 | 1450 |
| malformed_menu_64k | Python 3.15 | baseline | 318.848 | 318.500 | 694877 |
| malformed_menu_64k | Python 3.15 | revised | 43.815 | 43.800 | 1650 |
