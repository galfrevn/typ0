**Reconstruction summary**
The program replays 53 source rows across 14 revisions, using git show for headers and target declarations and git grep for revision-local caller evidence. Measured totals are tp=34, miss=5, tn=3, unknown=11 (5 parameter, 6 return), fp=0, wrong_signature=0. The source table has 41 true exposed and 12 internal cases. No caller mismatches were found.

**Dependency cluster and limits**
Dependency cluster is local git history plus the supplied CSV. Parsing is regex based. There is no ABI validation. Caller evidence is partial because grep excludes the target source file and only sees same-revision callers. Unknown cases remain separate even when non-exposure would be correct, and are never counted as success.
