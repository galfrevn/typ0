import sys
import time

_START_CPU = time.process_time()

import argparse
import importlib
import importlib.util
import json
import os
import re
import subprocess

try:
    import resource
except ImportError:
    resource = None


def cpu_seconds():
    value = time.process_time()
    if resource is not None:
        usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        value += usage.ru_utime + usage.ru_stime
    return value


SCRIPT = os.path.abspath(__file__)
ALPHA_DIR = os.path.dirname(SCRIPT)
ROOT = os.path.abspath(os.path.join(ALPHA_DIR, os.pardir, os.pardir))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.getcwd() != ROOT:
    os.chdir(ROOT)


def _load_recurrence():
    path = os.path.join(ALPHA_DIR, "recurrence.py")
    spec = importlib.util.spec_from_file_location("_alpha_recurrence", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load sibling recurrence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


recurrence = _load_recurrence()


def _optional_import(names):
    errors = []
    for name in names:
        try:
            module = importlib.import_module(name)
            return name, module, None
        except Exception as exc:
            text = str(exc).splitlines()[0][:120] if str(exc) else ""
            errors.append("%s: %s %s" % (name, type(exc).__name__, text))
    return None, None, "; ".join(errors)


l05_name, l05_module, l05_error = _optional_import(["tools.learning.synthesis"])

l09_name = None
l09_module = None
l09_error = None
if l05_module is not None:
    l09_name, l09_module, l09_error = _optional_import(
        ["tools.learning.disagreement", "tools.alpha.disagreement"]
    )
else:
    l09_error = "blocked by unavailable L05 module"

COLD_INIT_CPU = cpu_seconds() - _START_CPU

L05_REASON = (
    "C06 commands are string registry tables and C06 registrations are C "
    "function-label pairs; L05 requires Blood registration fields, "
    "consumer checks and attestation. No schema transfer is used."
)
L09_REASON = (
    "L09 requires a real L05 trained store with multiple hypotheses; no "
    "compatible L05 store exists for C06."
)

ARMS = ["F", "F0_manual"]
FAMILIES = [
    "commands_split",
    "commands_shared",
    "smoke_pre_guard",
    "smoke_post_guard",
]


def git_order():
    output = subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "rev-list",
            "--first-parent",
            "--reverse",
            recurrence.BASE,
        ],
        cwd=ROOT,
        text=True,
    )
    return {revision[:7]: index for index, revision in enumerate(output.splitlines())}


def canonical_smoke_pair(function, label):
    return "%s->%s" % (function, label)


def command_tickets(snapshots):
    tickets = []
    initialized = False
    previous_menu = set()
    previous_parser = set()

    for revision, source in snapshots:
        if revision == recurrence.BASE[:7]:
            continue
        menu = recurrence.names(source, "CMD_NAMES")
        parser = recurrence.names(source, "PARSE_NAMES")
        if parser and menu != parser:
            raise ValueError("Parser and menu disagree at %s" % revision)

        if not initialized:
            if not menu:
                continue
            initialized = True
            previous_menu = set(menu)
            previous_parser = set(parser)
            continue

        added_menu = menu - previous_menu
        removed_menu = previous_menu - menu
        added_parser = parser - previous_parser
        removed_parser = previous_parser - parser
        schema_change = bool(previous_parser) != bool(parser)
        family = "commands_split" if parser else "commands_shared"

        incoming = sorted(added_parser) if parser else []
        observed = sorted(added_menu)
        removed = sorted(removed_menu)
        unregistered = sorted(set(added_parser) - set(added_menu)) if parser else []

        if schema_change:
            kind = "schema_change"
        elif added_menu or added_parser:
            kind = "incoming_addition" if parser else "addition_without_input"
        elif removed_menu or removed_parser:
            kind = "removal"
        else:
            kind = "no_operation"

        tickets.append(
            {
                "revision": revision,
                "family": family,
                "kind": kind,
                "schema_change": schema_change,
                "incoming": incoming,
                "observed": observed,
                "values": observed,
                "removed": removed,
                "positive": bool(observed),
                "unregistered": unregistered,
                "alias_collisions": [],
            }
        )
        previous_menu = set(menu)
        previous_parser = set(parser)

    return tickets


FUNCTION_RE = re.compile(r"^static void (\w+)\(void\) \{", re.M)
PAIR_RE = re.compile(r'\{"([^"]+)", (\w+)\}')


def smoke_tickets(snapshots):
    tickets = []
    previous_functions = None
    previous_pairs = None
    previous_guard = False
    guarded_seen = False

    for revision, source in snapshots:
        if revision == recurrence.BASE[:7]:
            continue

        code, marker, rest = source.partition("} CASES[] = {")
        if not marker:
            if previous_functions is None:
                continue
            raise ValueError("Missing CASES at %s" % revision)

        registry = rest.partition("};")[0]
        functions = set(FUNCTION_RE.findall(code))
        pairs = {
            (function, label)
            for label, function in PAIR_RE.findall(registry)
        }
        guard = "#ifdef __APPLE__" in registry

        if previous_functions is None:
            previous_functions = functions
            previous_pairs = pairs
            previous_guard = guard
            guarded_seen = guarded_seen or guard
            continue

        fresh = functions - previous_functions
        removed_functions = previous_functions - functions
        added_pairs = pairs - previous_pairs
        removed_pairs = previous_pairs - pairs

        guarded_seen = guarded_seen or guard
        family = "smoke_post_guard" if guarded_seen else "smoke_pre_guard"
        schema_change = guard != previous_guard

        registered_functions = {function for function, _ in pairs}
        unregistered = sorted(fresh - registered_functions)

        previous_by_label = {}
        for function, label in previous_pairs:
            previous_by_label.setdefault(label, set()).add(function)

        collisions = []
        for function in sorted(fresh):
            label = function.replace("_", "-")
            others = previous_by_label.get(label, set()) - {function}
            if others:
                collisions.append(
                    canonical_smoke_pair(function, label)
                )

        incoming = sorted(fresh)
        observed_pairs = sorted(
            {(function, label) for function, label in added_pairs}
        )
        observed = [
            canonical_smoke_pair(function, label)
            for function, label in observed_pairs
        ]

        removed = sorted(
            set(
                ["function:%s" % name for name in removed_functions]
                + [
                    canonical_smoke_pair(function, label)
                    for function, label in removed_pairs
                ]
            )
        )

        if schema_change:
            kind = "schema_change"
        elif added_pairs or fresh:
            kind = "incoming_addition"
        elif removed:
            kind = "removal"
        else:
            kind = "no_operation"

        tickets.append(
            {
                "revision": revision,
                "family": family,
                "kind": kind,
                "schema_change": schema_change,
                "incoming": incoming,
                "observed": observed,
                "values": sorted({label for _, label in observed_pairs}),
                "removed": removed,
                "positive": bool(observed),
                "unregistered": unregistered,
                "alias_collisions": sorted(collisions),
            }
        )

        previous_functions = functions
        previous_pairs = pairs
        previous_guard = guard

    return tickets


def score_f(_ticket):
    return {
        "output_type": "abstain",
        "reason": "unsupported_l05_l09_c06_incompatible",
        "predicted": [],
        "exact": None,
        "missing": [],
        "extra": [],
        "evaluated": False,
        "preserved": None,
    }


SUPPORTED_MANUAL_FAMILIES = {
    "commands_split",
    "smoke_pre_guard",
    "smoke_post_guard",
}


def score_manual(ticket):
    family = ticket["family"]
    if family not in SUPPORTED_MANUAL_FAMILIES:
        return {
            "output_type": "abstain",
            "reason": "unsupported_shared_command_schema",
            "predicted": [],
            "exact": None,
            "missing": [],
            "extra": [],
            "evaluated": False,
            "preserved": None,
        }

    incoming = ticket["incoming"]
    if incoming:
        if family == "commands_split":
            predicted = sorted(incoming)
        else:
            predicted = sorted(
                canonical_smoke_pair(function, function.replace("_", "-"))
                for function in incoming
            )
        output_type = "set"
        reason = "deterministic_manual_spelling"
    else:
        predicted = []
        output_type = "abstain"
        reason = "no_incoming_declaration"

    observed = ticket["observed"]
    preserved = len(ticket.get("removed", [])) == 0
    expected = set(observed)
    actual = set(predicted)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)

    if ticket.get("schema_change") and not incoming and not observed:
        exact = None
        evaluated = False
        reason = reason + "_schema_change"
    elif output_type == "abstain":
        exact = (len(expected) == 0 and preserved)
        evaluated = True
    else:
        exact = (expected == actual and preserved)
        evaluated = True

    return {
        "output_type": output_type,
        "reason": reason,
        "predicted": predicted,
        "exact": exact,
        "missing": missing,
        "extra": extra,
        "evaluated": evaluated,
        "preserved": preserved,
    }


def build_ledger():
    acquisition_start = cpu_seconds()
    order = git_order()

    command_snapshots = list(recurrence.snapshots("src/commands.blood"))
    smoke_snapshots = list(recurrence.snapshots("tools/ci/smoke.c"))

    tickets = command_tickets(command_snapshots)
    tickets.extend(smoke_tickets(smoke_snapshots))

    family_rank = {name: index for index, name in enumerate(FAMILIES)}
    for ticket in tickets:
        revision = ticket["revision"]
        if revision not in order:
            raise ValueError("Revision missing from first-parent order: %s" % revision)
        ticket["_order"] = order[revision]

    tickets.sort(
        key=lambda item: (
            item["_order"],
            family_rank.get(item["family"], len(FAMILIES)),
            item["revision"],
        )
    )

    acquisition_cpu = cpu_seconds() - acquisition_start

    states = {}
    for family in FAMILIES:
        states[family] = {
            "revisions": [],
            "values": set(),
            "cutoff_seq": None,
            "cutoff_revision": None,
        }

    rows = []
    arm_count = len(ARMS)
    ticket_count = len(tickets)
    acquisition_share = (
        acquisition_cpu / float(ticket_count * arm_count)
        if ticket_count and arm_count
        else 0.0
    )

    for index, ticket in enumerate(tickets, 1):
        ticket["_seq"] = index
        family = ticket["family"]
        state = states[family]

        prior_positive = len(state["revisions"])
        prior_values = len(state["values"])
        inference_ready = prior_positive >= 3 and prior_values >= 2

        rotation = index % arm_count
        execution_order = ARMS[rotation:] + ARMS[:rotation]
        scored = {}

        for arm in execution_order:
            scoring_start = cpu_seconds()
            if arm == "F":
                result = score_f(ticket)
            else:
                result = score_manual(ticket)
            scoring_cpu = cpu_seconds() - scoring_start
            scored[arm] = (result, scoring_cpu)

        if ticket["positive"]:
            if ticket["revision"] not in state["revisions"]:
                state["revisions"].append(ticket["revision"])
            state["values"].update(ticket["values"])
            if (
                state["cutoff_seq"] is None
                and len(state["revisions"]) >= 3
                and len(state["values"]) >= 2
            ):
                state["cutoff_seq"] = index
                state["cutoff_revision"] = ticket["revision"]

        for arm in ARMS:
            result, scoring_cpu = scored[arm]
            rows.append(
                {
                    "seq": index,
                    "revision": ticket["revision"],
                    "family": family,
                    "ticket_kind": ticket["kind"],
                    "schema_change": bool(ticket["schema_change"]),
                    "arm": arm,
                    "output_type": result["output_type"],
                    "reason": result["reason"],
                    "predicted": result["predicted"],
                    "observed": ticket["observed"],
                    "observed_addition": bool(ticket["positive"]),
                    "evaluated": bool(result["evaluated"]),
                    "exact": result["exact"],
                    "missing": result["missing"],
                    "extra": result["extra"],
                    "preserved": result["preserved"],
                    "removed": ticket.get("removed", []),
                    "unregistered": ticket.get("unregistered", []),
                    "alias_collisions": ticket.get("alias_collisions", []),
                    "eligibility": {
                        "inference_ready_before_ticket": inference_ready,
                        "prior_positive_revisions": prior_positive,
                        "prior_distinct_values": prior_values,
                        "activation_eligible": False,
                        "near_negatives": "unknown",
                    },
                    "cost": {
                        "external_usd": 0.0,
                        "acquisition_cpu_s": acquisition_share,
                        "scoring_cpu_s": scoring_cpu,
                        "cpu_s": acquisition_share + scoring_cpu,
                    },
                }
            )

    return {
        "order": order,
        "tickets": tickets,
        "rows": rows,
        "states": states,
        "acquisition_cpu": acquisition_cpu,
    }


def family_summaries(built):
    tickets = built["tickets"]
    rows = built["rows"]
    states = built["states"]

    result = {}
    for family in FAMILIES:
        family_tickets = [ticket for ticket in tickets if ticket["family"] == family]
        state = states[family]
        cutoff_seq = state["cutoff_seq"]
        later_positive = 0
        if cutoff_seq is not None:
            later_positive = sum(
                1
                for ticket in family_tickets
                if ticket["_seq"] > cutoff_seq and ticket["positive"]
            )

        manual_rows = [
            row
            for row in rows
            if row["family"] == family and row["arm"] == "F0_manual"
        ]
        positive_rows = [row for row in manual_rows if row["observed_addition"]]
        exact_positive = sum(1 for row in positive_rows if row["exact"] is True)
        mismatch_positive = sum(1 for row in positive_rows if row["exact"] is False)
        unscored_positive = sum(
            1 for row in positive_rows if row["exact"] is None or not row["evaluated"]
        )
        abstention_matches = sum(
            1
            for row in manual_rows
            if not row["observed_addition"]
            and row["output_type"] == "abstain"
            and row["exact"] is True
        )
        abstention_mismatches = sum(
            1
            for row in manual_rows
            if not row["observed_addition"]
            and row["evaluated"]
            and row["exact"] is False
        )

        mismatch_revisions = sorted(
            {
                row["revision"]
                for row in positive_rows
                if row["exact"] is False
            }
        )
        unscored_revisions = sorted(
            {
                row["revision"]
                for row in positive_rows
                if row["exact"] is None or not row["evaluated"]
            }
        )

        if cutoff_seq is None:
            activation_reason = "insufficient_positive_revisions_or_values"
        elif later_positive < 5:
            activation_reason = "insufficient_subsequent_positives"
        else:
            activation_reason = "natural_near_negatives_unknown"

        result[family] = {
            "assigned": len(family_tickets),
            "positive_revisions": len(
                {ticket["revision"] for ticket in family_tickets if ticket["positive"]}
            ),
            "cutoff_revision": state["cutoff_revision"],
            "later_positives": later_positive,
            "manual_exact_positive": exact_positive,
            "manual_mismatch_positive": mismatch_positive,
            "manual_unscored_positive": unscored_positive,
            "abstention_matches_observed_empty": abstention_matches,
            "abstention_mismatches_observed_empty": abstention_mismatches,
            "mismatch_revisions": mismatch_revisions,
            "unscored_revisions": unscored_revisions,
            "unregistered_fresh": sorted(
                {
                    name
                    for ticket in family_tickets
                    for name in ticket.get("unregistered", [])
                }
            ),
            "alias_collisions": sorted(
                {
                    name
                    for ticket in family_tickets
                    for name in ticket.get("alias_collisions", [])
                }
            ),
            "near_negatives": "unknown",
            "activation_eligible": False,
            "activation_reason": activation_reason,
        }
    return result


def write_ledger(path, rows):
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(
                json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n"
            )


def arm_cost_summary(rows):
    result = {}
    for arm in ARMS:
        arm_rows = [row for row in rows if row["arm"] == arm]
        scoring = sum(float(row["cost"]["scoring_cpu_s"]) for row in arm_rows)
        acquisition = sum(float(row["cost"]["acquisition_cpu_s"]) for row in arm_rows)
        result[arm] = {
            "scoring_cpu_s": scoring,
            "acquisition_cpu_s": acquisition,
            "total_cpu_s": scoring + acquisition,
            "external_usd": 0.0,
        }
    return result


def format_seconds(value):
    return "%.6f" % value


def print_markdown(built, summaries, ledger_path):
    costs = arm_cost_summary(built["rows"])
    print("# L14 exploratory C06 replay")
    print()
    print("- Baseline: `%s`" % recurrence.BASE)
    print("- Window: first-parent revisions strictly before baseline, local fixed Git")
    print("- External spend: USD 0.000000 for the local comparator")
    print(
        "- Cold init CPU: %s s, reported separately"
        % format_seconds(COLD_INIT_CPU)
    )
    print(
        "- Ticket acquisition CPU: %s s, allocated across assigned ticket-arm entries"
        % format_seconds(built["acquisition_cpu"])
    )
    print()

    print("## Real adapters")
    print()
    if l05_name is None:
        print("- L05: unsupported. Import unavailable: %s" % l05_error)
    else:
        print("- L05: unsupported for C06 (%s). %s" % (l05_name, L05_REASON))
    if l09_name is None:
        print("- L09: unsupported. %s" % L09_REASON)
        if l09_error:
            print("  Import detail: %s" % l09_error)
    else:
        print("- L09: unsupported for C06 (%s). %s" % (l09_name, L09_REASON))
    print("- F: unavailable for C06; ledger entries are unevaluated abstentions.")
    print("- No F vs F0 contrast is reported.")
    print()

    print("## Exact set comparison by schema family")
    print()
    print(
        "| Family | Assigned | Positive revisions | Manual exact/mismatch/unscored "
        "positive | Observed-empty abstention matches | Cutoff | Later positives |"
    )
    print("| --- | ---: | ---: | ---: | ---: | --- | ---: |")
    for family in FAMILIES:
        item = summaries[family]
        cutoff = item["cutoff_revision"] or "none"
        triplet = "%d/%d/%d" % (
            item["manual_exact_positive"],
            item["manual_mismatch_positive"],
            item["manual_unscored_positive"],
        )
        print(
            "| `%s` | %d | %d | %s | %d | `%s` | %d |"
            % (
                family,
                item["assigned"],
                item["positive_revisions"],
                triplet,
                item["abstention_matches_observed_empty"],
                cutoff,
                item["later_positives"],
            )
        )
    print()

    print("Manual positive mismatch revisions:")
    print()
    for family in FAMILIES:
        item = summaries[family]
        mismatches = item["mismatch_revisions"]
        unscored = item["unscored_revisions"]
        text = ", ".join("`%s`" % rev for rev in mismatches) if mismatches else "none"
        print("- `%s`: %s" % (family, text))
        if unscored:
            print(
                "  Unscored positive revisions: %s"
                % ", ".join("`%s`" % rev for rev in unscored)
            )
    print()

    print("Near negatives are unknown in every family.")
    print(
        "Natural unregistered candidates: commands %s; smoke %s."
        % (
            summaries["commands_split"]["unregistered_fresh"]
            + summaries["commands_shared"]["unregistered_fresh"],
            summaries["smoke_pre_guard"]["unregistered_fresh"]
            + summaries["smoke_post_guard"]["unregistered_fresh"],
        )
    )
    print(
        "Activation: not eligible. Every family lacks the required ten independent "
        "natural near negatives, and follow-up may be incomplete."
    )
    print("No activation or savings claim is made.")
    print()

    print("## CPU cost")
    print()
    print("| Arm | External USD | Scoring CPU s | Allocated acquisition CPU s | Total CPU s |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for arm in ARMS:
        item = costs[arm]
        print(
            "| `%s` | 0.000000 | %s | %s | %s |"
            % (
                arm,
                format_seconds(item["scoring_cpu_s"]),
                format_seconds(item["acquisition_cpu_s"]),
                format_seconds(item["total_cpu_s"]),
            )
        )
    print()

    if ledger_path:
        print("Ledger: `%s` (%d chronological JSONL rows)" % (ledger_path, len(built["rows"])))
    else:
        print("Ledger: not written; use `--ledger PATH` for chronological JSONL.")


def main():
    parser = argparse.ArgumentParser(
        description="Chronological C06 exploratory comparison for L14."
    )
    parser.add_argument(
        "--ledger",
        metavar="PATH",
        help="Write chronological JSONL with one row per assigned revision and arm.",
    )
    args = parser.parse_args()

    built = build_ledger()
    if args.ledger:
        write_ledger(args.ledger, built["rows"])
    summaries = family_summaries(built)
    print_markdown(built, summaries, args.ledger)


if __name__ == "__main__":
    main()
