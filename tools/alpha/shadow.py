import hashlib
import json
import os
import resource
import shutil
import sys
import tempfile
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.alpha import recurrence
from tools.factory.product import Effect
from tools.factory.scenarios import check
from tools.learning.capture import Capture
from tools.learning.commands import register
import tools.learning.disagreement as disagreement
import tools.learning.synthesis as synthesis

_EMPTY_REGISTERED = b"[commands]\n[menu]\n[end]\n"


def _id_value(text):
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _cpu_seconds():
    self_usage = resource.getrusage(resource.RUSAGE_SELF)
    child_usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return (
        self_usage.ru_utime
        + self_usage.ru_stime
        + child_usage.ru_utime
        + child_usage.ru_stime
    )


def _clock():
    return time.perf_counter(), _cpu_seconds()


def _elapsed(start):
    wall, cpu = start
    return {
        "wall_seconds": round(max(0.0, time.perf_counter() - wall), 6),
        "cpu_seconds": round(max(0.0, _cpu_seconds() - cpu), 6),
    }


def _authorize_capture(purpose, oid, actor, exp):
    return purpose in ("observe", "persist")


def _oracle_unavailable(candidate):
    return None


def _authorize_decision(candidate, decision):
    return False


def _result_summary(result):
    outcome, body, prov = result
    summary = {
        "outcome": outcome,
        "abstain": outcome == "abstain",
    }
    if body is not None:
        summary["body_sha256"] = hashlib.sha256(body).hexdigest()
        summary["body_length"] = len(body)
    if isinstance(prov, dict):
        for key in ("reason", "kind", "position_source", "position_inferred"):
            if key in prov:
                value = prov[key]
                if type(value) in (str, bool, int, float) or value is None:
                    summary[key] = value
    return summary


def _valid_result(result, before, name, category, description, visibility, position, digest):
    outcome, body, _ = result
    if outcome != "proposed" or type(body) is not bytes:
        return False
    return check(
        before,
        body,
        name,
        category,
        description,
        visibility,
        position,
        protected_before=digest,
        protected_after=digest,
    )


def _desc(name):
    return "synthetic command " + name


def _scenario(index):
    patterns = (
        ("covered", "basic", "public", 0, True),
        ("uncovered_position", "basic", "public", 1, True),
        ("uncovered_category", "advanced", "public", 0, True),
        ("uncovered_signal", "basic", "public", 0, False),
    )
    case_class, category, visibility, position, signal = patterns[index % len(patterns)]
    return {
        "case_class": case_class,
        "category": category,
        "visibility": visibility,
        "position": position,
        "signal": signal,
        "expected_supported": case_class == "covered",
    }


def _make_effect(fact_id, sample):
    return Effect(
        kind="accepted",
        fact_id=fact_id,
        sample=sample,
        withdrawn=(),
    )


def main():
    os.chdir(str(_ROOT))
    total_start = _clock()
    phases = {}

    phase_start = _clock()
    rows = recurrence.commands()
    phases["public_history"] = _elapsed(phase_start)

    history_tickets = []
    positives = []
    for rev, parser_present, added in rows:
        names = added.split() if added else []
        if parser_present and names:
            positives.append((rev, names))
        for name in names:
            history_tickets.append(
                {
                    "revision": rev,
                    "label": name,
                    "parser_table_present": bool(parser_present),
                    "l05_exact_format": False,
                    "exact_fit": None,
                    "transfer": None,
                    "real_opportunity": None,
                    "activation": False,
                    "reason": "missing_exact_l05_fields",
                }
            )

    if len(positives) < 3:
        raise RuntimeError("insufficient public positive revisions")

    train_items = []
    seen_public_labels = set()
    training_row = None
    for row_index, (rev, names) in enumerate(positives):
        novel_name = next(
            (name for name in names if name not in seen_public_labels),
            None,
        )
        seen_public_labels.update(names)
        if novel_name is None:
            continue
        train_items.append((rev, novel_name))
        if len(train_items) == 3:
            training_row = row_index
            break

    if len(train_items) != 3 or training_row is None:
        raise RuntimeError("unable to select three distinct public training names")

    train_labels = {name for _, name in train_items}
    test_items = []
    test_labels = set()
    for rev, names in positives[training_row + 1:]:
        for name in names:
            if name in train_labels or name in test_labels:
                continue
            test_items.append((rev, name))
            test_labels.add(name)

    if not test_items:
        raise RuntimeError("no untouched public names after training cutoff")

    positive_revisions = [rev for rev, names in positives]
    chronology = {
        "public_split_positive_revisions": len(positive_revisions),
        "first_positive": positive_revisions[0],
        "third_positive": positive_revisions[2] if len(positive_revisions) >= 3 else None,
        "eighth_positive": positive_revisions[7] if len(positive_revisions) >= 8 else None,
        "after_eighth_count": max(0, len(positive_revisions) - 8),
        "sample_end": rows[-1][0] if rows else None,
        "synthetic_training_cutoff_revision": train_items[-1][0],
        "synthetic_training_count": 3,
        "synthetic_test_names": len(test_items),
    }

    project_id = _id_value("project")
    actor = _id_value("actor")
    digest = hashlib.sha256(b"").digest()
    expiry = time.time() + 3600.0
    temp_dir = None
    temp_store_removed = False

    acquisition_start = _clock()
    training_acquisition = None
    hypotheses = []
    tickets = []
    try:
        temp_dir = Path(os.path.abspath(tempfile.mkdtemp(prefix="l14-shadow-")))
        capture_path = temp_dir / "capture.sqlite"
        capture = Capture(capture_path, project_id, _authorize_capture)
        capture.initialize()

        demos = []
        training_records = []
        training_after = []

        for index, (rev, name) in enumerate(train_items):
            fact_id = _id_value("fact:" + str(index))
            change_id = _id_value("change:" + str(index))
            fragment_id = _id_value("fragment:" + str(index))
            revision = index + 1
            sample = (project_id, change_id, revision, fragment_id)
            fields = (name, "basic", _desc(name), "public", 0)
            signal = True
            before = _EMPTY_REGISTERED

            outcome, after = register(
                before,
                name,
                "basic",
                _desc(name),
                "public",
                0,
            )
            if outcome != "proposed" or type(after) is not bytes or b"\n" not in after:
                raise RuntimeError("training edit was not proposed")

            if not check(
                before,
                after,
                name,
                "basic",
                _desc(name),
                "public",
                0,
                protected_before=digest,
                protected_after=digest,
            ):
                raise RuntimeError("training edit failed scenario check")

            if not capture.remember(
                _make_effect(fact_id, sample),
                actor,
                expiry,
            ):
                raise RuntimeError("training fact was not remembered")

            demos.append((fact_id, before, after, fields, signal))
            training_after.append(after)
            training_records.append(
                {
                    "index": index,
                    "label": name,
                    "revision": rev,
                    "synthetic": True,
                    "scored": False,
                }
            )

        def attest(fid, sample, before, after, fields, signal):
            return _id_value("attest:" + fid)

        store = synthesis.learn(
            capture,
            actor,
            demos,
            digest,
            attest,
        )

        state = store._state
        for hyp in state[4]:
            hypotheses.append(
                {
                    "kind": hyp[0],
                    "tuple_count": len(hyp[1]),
                    "evidence_count": len(hyp[2]),
                }
            )

        training_acquisition = _elapsed(acquisition_start)
        base_source = training_after[0]

        for index, (rev, name) in enumerate(test_items):
            scenario = _scenario(index)
            desc = _desc(name)
            category = scenario["category"]
            visibility = scenario["visibility"]
            position = scenario["position"]
            fields = (
                name,
                category,
                desc,
                visibility,
                position,
            )
            signal = scenario["signal"]

            def run_f_arm():
                f_arm_start = _clock()
                direct_result = disagreement.apply_chosen(
                    store,
                    capture,
                    actor,
                    base_source,
                    fields,
                    signal,
                    digest,
                    oracle=_oracle_unavailable,
                    authorize=_authorize_decision,
                )
                direct_exact = _valid_result(
                    direct_result,
                    base_source,
                    name,
                    category,
                    desc,
                    visibility,
                    position,
                    digest,
                )
                direct_summary = _result_summary(direct_result)
                direct_summary["source_revision"] = rev
                direct_summary["exact_fit"] = direct_exact
                direct_summary["transfer"] = direct_exact
                direct_summary["false_proposal"] = (
                    direct_result[0] in ("proposed", "unchanged")
                    and not direct_exact
                )
                direct_abstain = direct_result[0] == "abstain"
                direct_summary["disagreement"] = (
                    not direct_abstain and not direct_exact
                )

                fallback_used = False
                fallback_summary = None
                if direct_abstain:
                    fallback_used = True
                    fallback_outcome, fallback_body = register(
                        base_source,
                        name,
                        category,
                        desc,
                        visibility,
                        position,
                    )
                    fallback_result = (
                        fallback_outcome,
                        fallback_body,
                        {"reason": "manual_fallback", "kind": "manual"},
                    )
                    fallback_exact = _valid_result(
                        fallback_result,
                        base_source,
                        name,
                        category,
                        desc,
                        visibility,
                        position,
                        digest,
                    )
                    fallback_summary = _result_summary(fallback_result)
                    fallback_summary["source_revision"] = rev
                    fallback_summary["exact_fit"] = fallback_exact
                    fallback_summary["transfer"] = fallback_exact
                    fallback_summary["false_proposal"] = (
                        fallback_outcome in ("proposed", "unchanged")
                        and not fallback_exact
                    )
                    f_result = fallback_result
                    f_exact = fallback_exact
                else:
                    f_result = direct_result
                    f_exact = direct_exact

                f_summary = _result_summary(f_result)
                f_summary["source_revision"] = rev
                f_summary["exact_fit"] = f_exact
                f_summary["transfer"] = f_exact
                f_summary["false_proposal"] = (
                    f_result[0] in ("proposed", "unchanged") and not f_exact
                )
                f_summary["fallback_used"] = fallback_used
                f_arm_timing = _elapsed(f_arm_start)
                return (
                    f_summary,
                    f_arm_timing,
                    direct_summary,
                    direct_abstain,
                    fallback_used,
                    fallback_summary,
                )

            def run_f0_arm():
                f0_arm_start = _clock()
                f0_outcome, f0_body = register(
                    base_source,
                    name,
                    category,
                    desc,
                    visibility,
                    position,
                )
                f0_result = (
                    f0_outcome,
                    f0_body,
                    {"reason": "without_synthesis", "kind": "control"},
                )
                f0_exact = _valid_result(
                    f0_result,
                    base_source,
                    name,
                    category,
                    desc,
                    visibility,
                    position,
                    digest,
                )
                f0_summary = _result_summary(f0_result)
                f0_summary["source_revision"] = rev
                f0_summary["exact_fit"] = f0_exact
                f0_summary["transfer"] = f0_exact
                f0_summary["false_proposal"] = (
                    f0_result[0] in ("proposed", "unchanged") and not f0_exact
                )
                f0_arm_timing = _elapsed(f0_arm_start)
                if not f0_exact:
                    raise RuntimeError("manual F0 exact control failed scenario check")
                return f0_summary, f0_arm_timing

            if index % 2 == 0:
                (
                    f_summary,
                    f_arm_timing,
                    direct_summary,
                    direct_abstain,
                    fallback_used,
                    fallback_summary,
                ) = run_f_arm()
                f0_summary, f0_arm_timing = run_f0_arm()
            else:
                f0_summary, f0_arm_timing = run_f0_arm()
                (
                    f_summary,
                    f_arm_timing,
                    direct_summary,
                    direct_abstain,
                    fallback_used,
                    fallback_summary,
                ) = run_f_arm()

            ticket = {
                "label": name,
                "source_revision": rev,
                "public_label_preserved": True,
                "synthetic": True,
                "untouched": True,
                "case_class": scenario["case_class"],
                "expected_supported": scenario["expected_supported"],
                "signal": signal,
                "fields": {
                    "category": category,
                    "visibility": visibility,
                    "position": position,
                },
                "direct": direct_summary,
                "f": f_summary,
                "f0": f0_summary,
                "fallback_used": fallback_used,
                "transfer": f_summary["transfer"],
                "safe_abstention": (
                    not scenario["expected_supported"] and direct_abstain
                ),
                "activation": False,
                "timings": {
                    "f": f_arm_timing,
                    "f0": f0_arm_timing,
                },
            }
            if fallback_summary is not None:
                ticket["fallback"] = fallback_summary
            tickets.append(ticket)
    finally:
        if temp_dir is not None and temp_dir.exists():
            shutil.rmtree(str(temp_dir))
        if temp_dir is not None:
            temp_store_removed = not temp_dir.exists()

    covered = [t for t in tickets if t["expected_supported"]]
    uncovered = [t for t in tickets if not t["expected_supported"]]
    direct_exact_count = sum(1 for t in tickets if t["direct"]["exact_fit"])
    direct_abstentions = sum(1 for t in tickets if t["direct"]["abstain"])
    direct_disagreements = sum(1 for t in tickets if t["direct"]["disagreement"])
    fallback_count = sum(1 for t in tickets if t["fallback_used"])
    f_exact_count = sum(1 for t in tickets if t["f"]["exact_fit"])
    f0_exact_count = sum(1 for t in tickets if t["f0"]["exact_fit"])
    f_false_proposals = sum(1 for t in tickets if t["f"]["false_proposal"])
    f0_false_proposals = sum(1 for t in tickets if t["f0"]["false_proposal"])
    transfer_successes = sum(1 for t in covered if t["transfer"])
    f0_transfer_successes = sum(1 for t in covered if t["f0"]["transfer"])
    safe_abstentions = sum(1 for t in uncovered if t["safe_abstention"])

    paired_summary = {
        "post_training_samples": len(tickets),
        "tickets": len(tickets),
        "direct_learned_coverage": direct_exact_count,
        "direct_disagreements": direct_disagreements,
        "direct_abstentions": direct_abstentions,
        "fallback_used": fallback_count,
        "f_exact_fit": f_exact_count,
        "f0_exact_fit": f0_exact_count,
        "f_only_exact_fit": sum(
            1 for t in tickets if t["f"]["exact_fit"] and not t["f0"]["exact_fit"]
        ),
        "f0_only_exact_fit": sum(
            1 for t in tickets if t["f0"]["exact_fit"] and not t["f"]["exact_fit"]
        ),
        "covered_untouched_names": len(covered),
        "transfer_successes": transfer_successes,
        "f0_transfer_successes": f0_transfer_successes,
        "uncovered_tickets": len(uncovered),
        "safe_abstentions": safe_abstentions,
        "false_proposals": f_false_proposals,
        "f0_false_proposals": f0_false_proposals,
    }

    phases["synthetic_acquisition"] = training_acquisition
    total_timing = _elapsed(total_start)

    result = {
        "scope": "local public repository history and explicit synthetic paired experiment",
        "network_used": False,
        "external_project_data_used": False,
        "private_temporary_store_only": True,
        "temporary_store_removed": temp_store_removed,
        "activation": {
            "real": False,
            "historical": False,
            "synthetic": False,
            "reason": "measurement only",
        },
        "protected_digest_sha256": digest.hex(),
        "cost_acquisition": {
            "historical_observed_usd": None,
            "historical_reason": "not recorded",
            "synthetic_external_usd": None,
            "synthetic_reason": "local synthetic acquisition only",
            "synthetic_local_inference_usd": 0.0,
            "synthetic_acquisition_wall_seconds": training_acquisition["wall_seconds"],
            "synthetic_acquisition_cpu_seconds": training_acquisition["cpu_seconds"],
            "by_arm": {
                "f": {
                    "synthesis": True,
                    "performed": True,
                    "wall_seconds": training_acquisition["wall_seconds"],
                    "cpu_seconds": training_acquisition["cpu_seconds"],
                    "local_inference_usd": 0.0,
                    "external_usd": None,
                    "reason": "local synthetic acquisition only",
                },
                "f0": {
                    "synthesis": False,
                    "performed": False,
                    "wall_seconds": 0.0,
                    "cpu_seconds": 0.0,
                    "local_inference_usd": 0.0,
                    "external_usd": None,
                    "reason": "no synthesis acquisition",
                },
            },
        },
        "chronological_cutoffs": chronology,
        "historical": {
            "l05_exact_format": False,
            "scored_tickets": 0,
            "exact_fit": None,
            "transfer": None,
            "real_opportunity": None,
            "reason": "missing_exact_l05_fields",
            "tickets": history_tickets,
        },
        "synthetic": {
            "explicit_synthetic": True,
            "paired": True,
            "arm_order": "alternating F0 and F first",
            "independence": "not claimed beyond synthetic contrast",
            "transfer_only_labeled_synthetic": True,
            "training_scored": False,
            "training": training_records,
            "generated_hypotheses": hypotheses,
            "manual_exact_control": "actual command registration on exact synthetic fields",
            "f0": "direct registration without synthesis on identical post-training samples",
            "tickets": tickets,
            "summary": paired_summary,
        },
        "timings": {
            "total_wall_seconds": total_timing["wall_seconds"],
            "total_cpu_seconds": total_timing["cpu_seconds"],
            "phases": phases,
        },
    }

    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
