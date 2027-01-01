# PA1 Development Diagnostic

Links [preregistration](alert-diagnostic.md), [timings and cases](alert-observations.json), [scoring](alert-score.json), [byte oracle](alert-reference.json).

Integration 83a2ec4 packed core sha256 919b782ed6811aa7719b8dacda72a015d7ca6075bc6a41b45245a55fe437b18c size 340528 bytes, packed manifest 341959 bytes, PA1 453579 payload bytes. Darwin arm64 Python 3.9.6 version 0.2.9.

**Detection.** Primary scored 3 matched positives of 24 cases at one-based lines 2, 5 and 8. Misses 0. Nuisance 0. Repeat scored identically. Latency primary median 98.931 ms and p95 100.212 ms. Repeat median 98.533 ms and p95 99.836 ms. Display mismatches 0. Hash verified isolated input copies. Same 3-entry near miss occurs across positions. Guard latency includes PTY polling.

**Costs.** CPU children 5.024769 s, self 0.036178 s. RSS high water children 25,018,368 bytes, self 19,185,664 bytes. Pass one 2.374307458 s, pass two 2.367229 s, combined wall 5.361902292 s, whole-run wall 5.819498 s. Setup enable, note and review were 0.100267917, 0.146754958 and 0.099694792 s, total 0.346921708 s. Staging, verification and uninstall were synthetic local checks.

**Validation.** Byte oracle was built after the trial using only the fixture contract and no products. It independently recomputed all 24 cases, including line number checks per pass, from the original synthetic data with no access to labels. It parsed the original before and after bytes, compared menu command names and rows around insertion before reading results, then checked each case SHA-256 and exact lines/null per pass. All 24 agree per pass. Scoring uses the prespecified expectation and recorded expected_line. Separate derived display opportunities were forced always for reminder/checklist and never for none. No UI behavior was observed beyond detector responses.

**Limitations.** The trial involved no humans and no inference. No efficacy claims are made.
