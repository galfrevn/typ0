# C06 · How long do the two registries stay useful?

**Result on 2026-12-31 UTC.** The two-table command schema ended with zero
remaining additions after its eighth positive revision. The smoke registry
had 26 later revisions with additions under a name-only contract. A contract
that also tracks platform guards would leave at most 18. Neither family
supplied ten independent near negatives. Neither reached eligibility or
activation. No observed savings can be attributed to learning.

## Reproduce from the product history

Run `python3 tools/alpha/recurrence.py` from a full local clone with Python
3.9+ and Git. The [script](../../tools/alpha/recurrence.py) reads the first
parent chain through `bfb6daa534b2dd88b8367db5b3311a541aa86d83` (395
revisions, ending 2026-12-31). It reads the 23 command and 45 smoke file
revisions directly from Git, without executing their contents. Compare
the JSON arrays in row order with the following records, excluding headers.

* [Commands](auditoria/comandos.csv) has revision, separate parser flag and
  sorted menu additions. All 23 rows matched.
* [Smoke registry](auditoria/registros.csv) has revision, group, function,
  predicted label, observed label and equality flag. All 52 rows matched.

Twelve local runs yielded identical output. After one warmup the median
was 135.8 ms and maximum 140.2 ms including Python and Git startup on the
[C01 host](baseline.md). No model calls were made. The regexes cover this
fixed historical syntax. They do not validate arbitrary C or Blood.

## Opportunity windows

Count each first-parent revision once, even if it adds several names.
The third positive revision is the earliest synthesis cutoff with distinct
values here. The eighth adds five later positives. Neither cutoff alone
authorizes action. The last column counts strictly later positive revisions
under the optimistic assumption that all other criteria had already passed.

| Registry contract | Start | Third | Eighth | End | Positive revisions | Later |
|---|---|---|---|---|---:|---:|
| Separate parser and menu | `a46b3bf` | `a0f20a0` | `17a1e77` | Removed in `569fce4` | 8 | 0 |
| Shared parser and menu | `569fce4` | Unreached | Unreached | Sample end | 1 | 0 |
| Smoke label pairs | `bb9bd36` | `6fd4053` | `d0839cb` | Sample end | 34 | 26 |
| Smoke before a platform guard | `bb9bd36` | `6fd4053` | `d0839cb` | Changed in `404fd20` | 12 | 4 |
| Smoke with platform guard | `404fd20` | `1f01208` | `f14b959` | Sample end | 22 | 14 |

The last two rows are a sensitivity analysis of the preceding row. Follow-up
is incomplete wherever the sample ended. The first correction, next warning,
review time and any actual post-activation opportunities are unobserved.

The early menu appeared at `f607448` with 17 names and grew by four in
`a2eaa15`. Exclude this initialization from the split-table window. Parser
and menu name sets agreed throughout that window. Nine new names arrived in
eight revisions. Its eighth positive preceded the parser table removal by
25 minutes and 36 seconds on December 29. Afterward `1b9992e` added five
names in one revision. This history offers no explicit private visibility
labels and no demonstrated negative requiring omission from help.

For smoke, exclude the initial table. Extract new `static void name(void)`
definitions before the table, predict labels by replacing underscores with
hyphens and compare with newly registered pairs. The first eight revisions
had 13 pairs including two exceptions, `sign_in` → `login` and `undo_many` →
`many`. Later the manual control matched 36 of 39 pairs and all additions in
23 of 26 revisions. The other labels were `pull_request` → `pr`,
`connect_server` → `connect` and `web_search` → `search`.

The first `#ifdef __APPLE__` inside the registry appeared in `404fd20`.
Restarting the count there leaves three exact revisions out of four before
the change and 14 out of 14 after the new eighth positive. A correct label
does not establish placement, platform eligibility, compilation or behavior.
No new candidate function remained unregistered. Existing helper functions
and revisions without additions do not establish independent near negatives.
Alias errors are positive examples with wrong predictions.

## Cost sensitivity

Historical marginal cost for these edits is unknown. Applying the
[illustrative assumption](validacion.md) of a 25% reduction on a USD 0.001277
attempt yields USD 0.00031925 per successful reuse. A USD 0.01 acquisition
would need 32 such successes before verification, failures, maintenance or
human review. Even 26 perfect opportunities under that assumption recover
only USD 0.0083005. With the platform reset, 18 recover USD 0.0057465.
No additional command additions remained in the retired schema. These
calculations describe a hypothetical price and workload. The historical
observations are development data only. Compare against the manual generator
in both arms of L14 and keep real activation suspended.
