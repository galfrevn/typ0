## Development finding for history.py

At bfb6daa, history.py processed 395 revisions with 197 warmup. The scored set had 120 revisions containing eligible modified files, 85 multi-file revisions, and 565 correlated seeds. Python 3.9 and 3.15 runs took 6.889s and 6.016s.

Mean per-revision top-three hit rate on multi-file actual counts was 58.438 percent frozen, 65.509 percent updated, 67.695 percent combined, and 63.971 percent frequency baseline. Pooled per-suggestion precision was 36.991, 40.649, 41.121, and 43.363 percent respectively.

A prior exploratory study reported 68.46 for combined. That differs and cannot be reconciled here, so these results should not be overclaimed. The implication is limited to reading priority. Combined ranking offers better file-reading priority than frozen or frequency, with updated co-edit signal helping. This is prioritization evidence only.
