## Development study screen

`tools/alpha/study.py` provides `screen(...)`. It accepts a nonempty list or tuple of row dicts with the module's exact schema keys. Each project and ticket pair occurs once, giving one aggregate per project ticket. Trusted host validation rejects malformed rows, duplicate project and ticket pairs, invalid kinds or incidents, nonboolean fields, and out of range counts, costs or latency. Guards are not validation exceptions. A nonboolean or false guard makes results exploratory. Guards are host assertions, not proof of independence, freezing or precision.

Rows keep supplied order. Natural rows combine positive and real_negative kinds. Family, changed and F against F0 subsets use natural rows only. Synthetic negatives stay separate. Per-project and leave-one-project or leave-one-ticket sensitivities are reported. Missing nanousd values remain unknown and are never imputed as zero. Incomplete costs, undefined ratios or draws, missing or weak intervals, guard failure, insufficient projects or unmet floors make results exploratory.

The changed regression gate is stricter than a net comparison. It requires zero paired control-only successes in the changed natural subset, so candidate gains cannot offset matched deterioration. Changed point counts and per-project observations remain visible. Changed checks are point observations only.

Positive subtask coverage counts independently accepted and preserved positive subtasks without inference, including parameters, regardless of whole-ticket success. Its denominator is all assigned positive subtasks. Negatives report zero counts. Coverage requires at least 30 percent and is never filtered by candidate success.

Any incident suspends the version and fails the no-suspending-incident gate. Status is always development_only and measurements_only, with exploratory reasons, endpoint gates and no permission, activation or spending authority. Sealed cases, scoring, raw data, actual study, arm assignment, deployment and publication are excluded. Transfer endpoints are excluded.
