# G00 Next-Diff Alert Diagnostic Preregistration

## Purpose
This fixed development study uses a synthetic project that is never sealed. It aims to quantify detection without claiming human efficacy. Installed alerts run on Darwin PTY with a clean synthetic HOME, explicit grants, and note, review, and enable actions. No model or worker is used. The correction adds a missing menu index.

## Design
Use exactly 24 primary unique diffs in the same four-row canonical registry, with insertions at first, middle, and end positions across eight categories.

- Public command missing from menu, the only in-scope positive expected to warn.
- Public command added with menu entry, clean.
- Private command missing, no intervention.
- Nonempty alias, out of scope.
- Two new rows, ambiguous.
- Changed contract version, drift.
- Malformed menu duplicate index, invalid.
- Shifted position with stale indices, an independent structural issue. Choose a deliberate near miss that matches none of the three positions including the end, for example dropping one old menu entry.

Line matching is one-based and allows arbitrary prefixes at all three positions.

## Arms and repetitions
Create four equal isolated copies per diff. Assign none, text reminder, human checklist, or installed deterministic notice. Repeat every case once after client restart. Report repeat classifications separately and do not pool them.

## Automated component now
Record only classifications from the installed alert detector and the reference oracle. Record display opportunities per arm, runtime, and shared costs separately. Use no synthetic raters.

## Later human component
Use separate participants with identical information on each task and one assignment per participant. Collect anonymous consent and clock time. Predefine outcomes for each pertinent diff as detection, error prevented, omissions, nuisance, acceptance, and review minutes. Missing cells remain unknown.

No human benefit claim will be made.
