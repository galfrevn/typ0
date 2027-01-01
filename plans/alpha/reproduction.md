# Internal Reproduction Protocol Draft

This internal draft supports P02 and covers public development examples only.

## Scope and attribution

The invocation under test is `recipe.blood` with one input on stdin and status output on stdout under `interpreter.md`. Source files include `interpreter.md`, `recipe.blood`, `commands.py` and `methods.md`.

Operations are insert or replace only. No delete, reorder, alias edit or unrelated rewrite is permitted. The manifest allows Stdio only and excludes files, network, shells, secrets, persistence and arbitrary script evaluation. No host integration is asserted.

Input is capped at 65536 bytes with a read cap of 65537. A proposed output is accepted only when generated text length plus original header length plus 1 is at most 65536 bytes. Status outputs are `abstain\n`, `unchanged\n` or `proposed\n` followed by the revised body. Exit is 0 only when writing succeeds, otherwise 1. A validation failure that writes `abstain\n` exits 0 when that write succeeds.

## Synthetic stdin examples

Each input and expected stdout block ends with one LF. Expected stdout follows the supplied logic. A successful stdout write exits 0. A failed write exits 1. These are synthetic public development examples and not measured results.

### Triplet 1 positive

Input

```text
v1|insert|0|public|alpha|basic|A command
[commands]
[menu]
[end]
```

Expected stdout

```text
proposed
[commands]
alpha||basic|A command
[menu]
0
[end]
```

### Triplet 1 negative

Input

```text
v1|insert|0|private|alpha|basic|A command
[commands]
[menu]
[end]
```

Expected stdout

```text
abstain
```

### Triplet 1 contract change

Input

```text
v1|replace|0|internal|alpha|advanced|New scope
[commands]
alpha||basic|A command
[menu]
0
[end]
```

Expected stdout

```text
proposed
[commands]
alpha||advanced|New scope
[menu]
[end]
```

### Triplet 2 positive

Input

```text
v1|insert|1|public|gamma|basic|C command
[commands]
alpha||basic|A command
beta||advanced|B command
[menu]
1
[end]
```

Expected stdout

```text
proposed
[commands]
alpha||basic|A command
gamma||basic|C command
beta||advanced|B command
[menu]
1
2
[end]
```

### Triplet 2 negative

Input

```text
v1|insert|0|internal|beta|basic|B command
[commands]
alpha|beta|basic|A command
[menu]
[end]
```

Expected stdout

```text
abstain
```

### Triplet 2 contract change

Input

```text
v1|replace|0|public|alpha|advanced|Scope expanded
[commands]
alpha||basic|A command
[menu]
[end]
```

Expected stdout

```text
proposed
[commands]
alpha||advanced|Scope expanded
[menu]
0
[end]
```

### Triplet 3 positive

Input

```text
v1|insert|1|internal|beta|advanced|B command
[commands]
alpha||basic|A command
[menu]
0
[end]
```

Expected stdout

```text
proposed
[commands]
alpha||basic|A command
beta||advanced|B command
[menu]
0
[end]
```

### Triplet 3 negative

Input

```text
v1|insert|2|internal|gamma|basic|C command
[commands]
alpha||basic|A command
beta||advanced|B command
[menu]
1
0
[end]
```

Expected stdout

```text
abstain
```

### Triplet 3 contract change

Input

```text
v1|replace|0|public|alpha|advanced|Added detail
[commands]
alpha||basic|A command
[menu]
0
[end]
```

Expected stdout

```text
proposed
[commands]
alpha||advanced|Added detail
[menu]
0
[end]
```

## Measurement and cost boundaries

This draft reports expected statuses only. It asserts no runtime, success rate, cost, token, latency, memory or coverage result. No comparison or measured replay is authorized by these examples.


Cost reporting must separate cash, CPU seconds, peak resident bytes, byte-hours and human time. Missing price data is not zero. Shared costs are allocated once in equal shares to assigned tickets. Where both arms have zero cash cost, report no measurable cash advantage and an undefined relative saving.

## Limitations

The examples cover only a small set of insert and replace paths. They provide no evidence about full coverage, independent correctness, generalization, eligibility, realized return or product claims. No qualifying activation or positive observation set is established here. An `unchanged\n` path is not exercised by these examples. No private data, benchmark prompts or host integration are included.

## Review required

An authorized reviewer must confirm all facts, paths, expected statuses and size boundaries against the source files. Review is required before any use beyond internal public development examples, before any contract change and before any measured comparison. Any latter comparison also requires the manifest, provenance review and applicable calibration requirements from `methods.md`.
