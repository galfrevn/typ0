# Interpreter Manifest

## Scope
Interpreter reads stdin once, validates one recipe document, and writes stdout only. Permissions are `std.sys.Stdio`. No files, network, shells, secrets, persistence, or arbitrary script evaluation. Operations are insert or replace only. No delete, reorder, alias edit, or unrelated rewrite.

## Header
Literal pipe format followed by examples.

```text
v1|<op>|<index>|<visibility>|<name>|<category>|<description>
v1|insert|0|public|alpha|basic|A command
v1|replace|12|internal|beta|advanced|B command
```

Fields are exactly 7. `op` is insert or replace. `index` is canonical decimal with at most 3 digits and no leading zero. `visibility` is public or internal. `name` is 1 to 31 characters starting `a` to `z`, then `a` to `z`, `0` to `9`, underscore, or hyphen. `category` is basic or advanced. `description` is 1 to 80 printable ASCII characters excluding pipe and suffixes `[commands]`, `[menu]`, `[end]`.

## Limits and validation
Input is at most 65536 bytes. Read cap is 65537. Input must be valid UTF8, ASCII bytes only, LF permitted, at most 1024 LF. Other control bytes and bytes 127 or higher are rejected.

Exactly one `[commands]`, `[menu]`, and `[end]` appear in that order. `[end]` is not the final split field. Commands hold at most 256 rows of 4 pipe fields. Aliases are empty or valid names. Names and aliases are unique. Menu entries are canonical decimal indices, strictly increasing and below row count.

Proposed output passes only when generated text length plus original header length plus 1 is at most 65536 bytes. Status outputs are `abstain\n`, `unchanged\n`, or `proposed\n` followed by the revised body. Exit is 0 only when writing succeeds, otherwise 1. No host integration is asserted.
