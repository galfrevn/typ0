import hashlib
import json
import math
from pathlib import Path


class ManifestError(ValueError):
    pass


ARMS = ("A", "B", "C", "D", "E", "F0", "F")
CONTROL_ARMS = ("A", "B", "C", "D", "E", "F0")
INTEGRATION_ARMS = ("A", "B", "E", "F0", "F")
CONTINUATIONS = ("stable_contract", "unrelated_documentation", "removed_structure")
HEX = set("0123456789abcdefABCDEF")

MANIFEST_FIELDS = (
    "project_cutoffs",
    "inputs",
    "assigned_ticket_groups",
    "evaluator",
    "permissions",
    "arm_differences",
    "matching_controls",
    "model_ids",
    "dated_prices",
    "versions",
    "resource_limits",
    "region",
    "retries",
    "cache",
    "hardware",
    "trial_groups",
    "trial_hash_groups",
    "costs",
    "preapproval",
    "external_alternatives",
    "integration_inputs",
    "rotation_sequence",
    "artifact_hashes",
    "command_script_hashes",
    "signed_manifest_digest",
)

COMMAND_SPECS = (
    ("paired.py", ("python3", "-I", "-B", "tools/alpha/paired.py", "--ledger", "build/replay.jsonl")),
    ("shadow.py", ("python3", "-I", "-B", "tools/alpha/shadow.py")),
    ("cohort.py", ("python3", "-I", "-B", "tools/alpha/cohort.py", "build/cohort")),
    ("lockstep.py", ("python3", "-I", "-B", "tools/alpha/lockstep.py", "build/cohort")),
)


def _is_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in HEX for c in value)


def _check_json_keys(value, seen=None):
    if seen is None:
        seen = set()
    if isinstance(value, dict):
        ident = id(value)
        if ident in seen:
            raise ManifestError("cyclic manifest")
        seen.add(ident)
        for key, item in value.items():
            if not isinstance(key, str):
                raise ManifestError("manifest keys must be strings")
            _check_json_keys(item, seen)
        seen.remove(ident)
    elif isinstance(value, (list, tuple)):
        ident = id(value)
        if ident in seen:
            raise ManifestError("cyclic manifest")
        seen.add(ident)
        for item in value:
            _check_json_keys(item, seen)
        seen.remove(ident)


def _canonical_manifest_digest(manifest):
    payload = {
        key: value
        for key, value in manifest.items()
        if key != "signed_manifest_digest"
    }
    _check_json_keys(payload)
    try:
        encoded = json.dumps(
            payload,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError, OverflowError) as exc:
        raise ManifestError("manifest is not canonical JSON") from exc
    return hashlib.sha256(encoded).hexdigest()


def _nonempty_str(value):
    return isinstance(value, str) and value.strip() != ""


def _nonempty_value(value):
    if isinstance(value, str):
        return _nonempty_str(value)
    if isinstance(value, (dict, list, tuple)):
        return len(value) > 0
    return False


def _numeric(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _verify(verify_digest, label, digest):
    if not callable(verify_digest):
        raise ManifestError("trusted verify_digest callback is required")
    if not _is_digest(digest):
        raise ManifestError("invalid digest for " + label)
    try:
        ok = verify_digest(label, digest, strict=True)
    except Exception as exc:
        raise ManifestError("digest verification failed for " + label) from exc
    if ok is not True:
        raise ManifestError("digest not verified for " + label)


def withheld_template():
    return {
        "status": "withheld",
        "execution": False,
        "verification": "not_run",
        "reason": "externally_attested_signed_manifest_required",
        "required_fields": list(MANIFEST_FIELDS),
    }


def _flatten_partition(groups):
    if not isinstance(groups, dict) or not groups:
        raise ManifestError("partition must be a non-empty mapping")
    seen = set()
    for key, values in groups.items():
        if not _nonempty_str(key):
            raise ManifestError("partition key must be non-empty")
        if not isinstance(values, (list, tuple)) or not values:
            raise ManifestError("partition values must be non-empty lists")
        for item in values:
            if not _nonempty_str(item):
                raise ManifestError("partition member must be non-empty")
            if item in seen:
                raise ManifestError("duplicate partition member")
            seen.add(item)
    return seen


def _assigned_ids(manifest):
    return _flatten_partition(manifest["assigned_ticket_groups"])


def _integration_map(inputs):
    if not isinstance(inputs, dict) or len(inputs) != 6:
        return None
    normalized = {}
    wanted = set(CONTINUATIONS)
    for key, value in inputs.items():
        if not _nonempty_str(key):
            return None
        if not isinstance(value, dict) or set(value.keys()) != wanted:
            return None
        if not all(_nonempty_str(value[c]) for c in CONTINUATIONS):
            return None
        normalized[key] = dict(value)
    return normalized


def command_descriptors(script_hashes, verify_digest):
    if not isinstance(script_hashes, dict):
        raise ManifestError("command script hashes must be supplied")
    out = []
    for name, argv in COMMAND_SPECS:
        digest = script_hashes.get(name)
        if digest is None:
            raise ManifestError("missing script hash for " + name)
        _verify(verify_digest, "script:" + name, digest)
        out.append({
            "name": name,
            "argv": list(argv),
            "sha256": digest,
            "verified": True,
        })
    return out


def _local_script_pins():
    base = Path(__file__).resolve().parent
    pins = {}
    for name, _argv in COMMAND_SPECS:
        if Path(name).name != name:
            raise ManifestError("script must be in tools/alpha")
        path = (base / name).resolve()
        if path.parent != base or path.name != name:
            raise ManifestError("script must be in tools/alpha")
        pins[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return pins


def _e01_expected_arm_differences():
    shared_f = {
        "runtime": "shared_frozen_runtime",
        "adapters": "shared_frozen_adapters",
        "generators": "shared_frozen_generators",
        "policy": "shared_frozen_policy",
        "selector": "shared_frozen_selector",
        "hand_written": "all_hand_written_conditions_including_consumer_detection",
    }
    f0 = dict(shared_f)
    f0.update({
        "capability": "F_without_synthesis_and_learned_derivatives",
        "synthesis": False,
        "learned_derivatives": False,
    })
    f = dict(shared_f)
    f.update({
        "capability": "F0_plus_frozen_synthesized_programs",
        "synthesis": True,
        "learned_derivatives": True,
    })
    return {
        "A": {"capability": "ordinary_agent_same_tool_permissions"},
        "B": {"capability": "A_plus_curated_textual_skill"},
        "C": {"capability": "exact_validated_patch_replay"},
        "D": {"capability": "script_generated_once_from_same_demonstrations"},
        "E": {"capability": "existing_project_generator_or_manual_generator"},
        "F0": f0,
        "F": f,
    }


def _validate_arm_design(manifest):
    permissions = manifest["permissions"]
    differences = manifest["arm_differences"]
    for arm in ARMS:
        if not isinstance(permissions.get(arm), dict) or not permissions[arm]:
            raise ManifestError("permissions required for " + arm)
        if not isinstance(differences.get(arm), dict) or not differences[arm]:
            raise ManifestError("arm differences required for " + arm)
    if permissions["A"] != permissions["B"]:
        raise ManifestError("A and B permissions must match")
    if permissions["F0"] != permissions["F"]:
        raise ManifestError("F0 and F permissions must match")

    f0 = differences["F0"]
    f = differences["F"]
    for field in ("runtime", "adapters", "generators", "policy", "selector", "hand_written"):
        if not _nonempty_value(f0.get(field)) or f0.get(field) != f.get(field):
            raise ManifestError("F0/F parity field mismatch: " + field)
    if f0.get("synthesis") is not False or f0.get("learned_derivatives") is not False:
        raise ManifestError("F0 learned derivatives must be disabled")
    if f.get("synthesis") is not True or f.get("learned_derivatives") is not True:
        raise ManifestError("F learned derivatives must be enabled")


def _validate_external(alternatives, manifest, verify_digest):
    if not isinstance(alternatives, (list, tuple)):
        raise ManifestError("external alternatives must be a list")
    model_ids = manifest["model_ids"]
    protocol = manifest["versions"].get("protocol")
    seen = set()
    for alt in alternatives:
        if not isinstance(alt, dict):
            raise ManifestError("external alternative must be a mapping")
        alt_id = alt.get("id")
        if not _nonempty_str(alt_id) or alt_id in seen:
            raise ManifestError("external alternative id must be unique and non-empty")
        seen.add(alt_id)
        if alt.get("credential_free") is not True:
            raise ManifestError("external alternative must be credential free")
        if alt.get("kind") not in ("model", "agent"):
            raise ManifestError("external alternative kind must be model or agent")
        if alt.get("kind") == "model" and not _nonempty_str(alt.get("model_id")):
            raise ManifestError("external model id is required")
        if alt.get("model_id") not in model_ids:
            raise ManifestError("external model id must be frozen in model_ids")
        if alt.get("protocol") != protocol or not _nonempty_str(protocol):
            raise ManifestError("external alternative must use pinned development protocol")
        for field in ("evaluator_digest", "input_digest", "grouping_digest"):
            value = alt.get(field)
            if value is None:
                raise ManifestError("external alternative missing " + field)
            _verify(verify_digest, "external:" + alt_id + ":" + field, value)
        if not _nonempty_value(alt.get("permissions")) or not _nonempty_value(alt.get("limits")):
            raise ManifestError("external alternative permissions and limits required")
    if alternatives and not _nonempty_value(manifest["dated_prices"]):
        raise ManifestError("dated prices required for external alternatives")
    return seen


def validate_manifest(manifest, verify_digest):
    if not isinstance(manifest, dict):
        raise ManifestError("signed-off manifest is required")
    supplied_digest = manifest.get("signed_manifest_digest")
    if not _is_digest(supplied_digest):
        raise ManifestError("invalid signed manifest digest")
    computed_digest = _canonical_manifest_digest(manifest)
    if computed_digest != supplied_digest:
        raise ManifestError("signed manifest digest mismatch")
    _verify(verify_digest, "manifest", supplied_digest)

    for field in MANIFEST_FIELDS:
        if field not in manifest or manifest[field] is None:
            raise ManifestError("missing manifest field: " + field)


    if not isinstance(manifest["project_cutoffs"], dict) or not manifest["project_cutoffs"]:
        raise ManifestError("project cutoffs required")
    for project, cutoff in manifest["project_cutoffs"].items():
        if not _nonempty_str(project) or not _nonempty_str(str(cutoff)):
            raise ManifestError("project cutoff must be fully scoped")
    if not isinstance(manifest["inputs"], dict) or not manifest["inputs"]:
        raise ManifestError("inputs required")

    assigned = _assigned_ids(manifest)
    trial_ids = _flatten_partition(manifest["trial_groups"])
    if trial_ids != assigned:
        raise ManifestError("trial groups must cover assigned tickets exactly")
    hash_ids = _flatten_partition(manifest["trial_hash_groups"])
    if hash_ids != set(manifest["trial_groups"].keys()):
        raise ManifestError("trial hash groups must cover trial groups exactly")

    evaluator = manifest["evaluator"]
    if not isinstance(evaluator, dict) or evaluator.get("independent") is not True:
        raise ManifestError("independent evaluator required")
    if not _nonempty_str(evaluator.get("oracle")):
        raise ManifestError("evaluator oracle required")
    _verify(verify_digest, "evaluator", evaluator.get("digest"))

    _validate_arm_design(manifest)

    controls = manifest["matching_controls"]
    if not isinstance(controls, dict) or not controls:
        raise ManifestError("matching controls required")
    candidates = controls.get("best_control_candidates")
    if not isinstance(candidates, (list, tuple)) or set(candidates) != set(CONTROL_ARMS):
        raise ManifestError("best control candidates must be A,B,C,D,E,F0")
    if len(candidates) != len(CONTROL_ARMS):
        raise ManifestError("duplicate control candidate")
    fixed_control = controls.get("fixed_control")
    if fixed_control is not None and fixed_control not in CONTROL_ARMS:
        raise ManifestError("fixed control must be A,B,C,D,E,F0")

    if not isinstance(manifest["model_ids"], (list, tuple)):
        raise ManifestError("model_ids must be a list")
    if any(not _nonempty_str(x) for x in manifest["model_ids"]):
        raise ManifestError("model id must be non-empty")
    if len(set(manifest["model_ids"])) != len(manifest["model_ids"]):
        raise ManifestError("duplicate model id")

    if not isinstance(manifest["dated_prices"], (dict, list, tuple)):
        raise ManifestError("dated prices must be supplied")
    versions = manifest["versions"]
    if not isinstance(versions, dict) or not _nonempty_str(versions.get("protocol")):
        raise ManifestError("pinned protocol version required")
    if not isinstance(manifest["resource_limits"], dict) or not manifest["resource_limits"]:
        raise ManifestError("resource limits required")
    if not _nonempty_str(manifest["region"]):
        raise ManifestError("region required")
    retries = manifest["retries"]
    if not isinstance(retries, int) or isinstance(retries, bool) or retries < 0:
        raise ManifestError("retries must be a non-negative integer")
    cache = manifest["cache"]
    if not isinstance(cache, dict) or not _nonempty_str(cache.get("state")):
        raise ManifestError("cache state required")
    if cache.get("shared") is True and cache.get("mutable") is True:
        raise ManifestError("mutable caches must not be shared")
    if not _nonempty_value(manifest["hardware"]):
        raise ManifestError("hardware required")
    if not isinstance(manifest["costs"], dict) or not manifest["costs"]:
        raise ManifestError("costs required")
    approval = manifest["preapproval"]
    if not isinstance(approval, dict) or not _numeric(approval.get("approved_total")):
        raise ManifestError("pre-approval total required")
    if approval["approved_total"] < 0 or not _nonempty_str(approval.get("approver")):
        raise ManifestError("pre-approval must be scoped and non-negative")

    _validate_external(manifest["external_alternatives"], manifest, verify_digest)

    if _integration_map(manifest["integration_inputs"]) is None:
        raise ManifestError("six integration requests with three continuations required")

    rotation = manifest["rotation_sequence"]
    if (not isinstance(rotation, (list, tuple)) or len(rotation) != len(ARMS)
            or len(set(rotation)) != len(ARMS) or set(rotation) != set(ARMS)):
        raise ManifestError("rotation sequence must be a permutation of all arms")

    artifacts = manifest["artifact_hashes"]
    if not isinstance(artifacts, dict) or not artifacts:
        raise ManifestError("artifact hashes required")
    for name, digest in artifacts.items():
        if not _nonempty_str(name):
            raise ManifestError("artifact name required")
        _verify(verify_digest, "artifact:" + name, digest)

    command_descriptors(manifest["command_script_hashes"], verify_digest)
    return True


def materialize_integration_episodes(inputs=None):
    parsed = _integration_map(inputs) if inputs is not None else None
    if parsed is None:
        requests = list(range(6))
        authority = None
    else:
        requests = sorted(parsed.keys(), key=lambda x: str(x))
        authority = parsed
    withheld = authority is None
    episodes = []
    for request in requests:
        for continuation in CONTINUATIONS:
            auth = "withheld" if withheld else authority[request][continuation]
            for arm in INTEGRATION_ARMS:
                episodes.append({
                    "episode": str(request) + ":" + continuation + ":" + arm,
                    "request": request,
                    "checkpoint": request,
                    "continuation": continuation,
                    "arm": arm,
                    "authority": auth,
                    "parity": "withheld" if withheld else "parity",
                })
    if len(episodes) != 90:
        raise ManifestError("integration material must contain 90 episodes")
    return episodes


def classify_external_row(row, alternative, peer=None):
    if not isinstance(row, dict) or not isinstance(alternative, dict):
        return {"paired": False, "parity": "non-parity", "reason": "invalid_row"}
    complete = row.get("success") is not None and row.get("spend") is not None
    matched = all(
        row.get(field) is not None and row.get(field) == alternative.get(field)
        for field in ("evaluator_digest", "input_digest", "grouping_digest")
    )
    if not complete or not matched:
        return {"paired": False, "parity": "non-parity", "reason": "incomplete_or_unmatched"}
    if not isinstance(peer, dict):
        return {"paired": False, "parity": "non-parity", "reason": "missing_peer"}
    peer_complete = peer.get("success") is not None and peer.get("spend") is not None
    peer_matched = all(
        peer.get(field) is not None and peer.get(field) == alternative.get(field)
        for field in ("evaluator_digest", "input_digest", "grouping_digest")
    )
    same_authority = row.get("authority") is not None and row.get("authority") == peer.get("authority")
    different_arm = (row.get("arm") is not None and peer.get("arm") is not None
                     and row.get("arm") != peer.get("arm"))
    if peer_complete and peer_matched and same_authority and different_arm:
        return {"paired": True, "parity": "parity", "reason": None}
    return {"paired": False, "parity": "non-parity", "reason": "peer_mismatch"}


def independent_rate(successes, assigned):
    if not isinstance(successes, int) or isinstance(successes, bool) or successes < 0:
        raise ManifestError("independent successes must be a non-negative integer")
    if not isinstance(assigned, int) or isinstance(assigned, bool) or assigned <= 0:
        raise ManifestError("assigned denominator must be positive")
    if successes > assigned:
        raise ManifestError("successes exceed assigned denominator")
    from fractions import Fraction
    return Fraction(successes, assigned)


def select_control(manifest, stats, verify_digest, fixed_comparator=None):
    validate_manifest(manifest, verify_digest)
    assigned = _assigned_ids(manifest)
    if not isinstance(stats, dict):
        raise ManifestError("arm statistics required")
    for arm in CONTROL_ARMS:
        if arm not in stats:
            raise ManifestError("statistics required for " + arm)
    control_pin = manifest["matching_controls"].get("fixed_control")
    if control_pin is not None:
        if fixed_comparator is not None and fixed_comparator != control_pin:
            raise ManifestError("comparator fixation mismatch")
        fixed_comparator = control_pin
    if fixed_comparator is not None and fixed_comparator not in CONTROL_ARMS:
        raise ManifestError("comparator fixation invalid")

    rows = []
    total_spend = {}
    for arm in CONTROL_ARMS:
        item = stats[arm]
        if not isinstance(item, dict) or not isinstance(item.get("available"), bool):
            raise ManifestError("explicit availability required for " + arm)
        if not item["available"]:
            continue
        ids = item.get("assigned_ticket_ids")
        if not isinstance(ids, (list, tuple)) or len(ids) != len(assigned) or set(ids) != assigned:
            raise ManifestError("assigned population mismatch for " + arm)
        successes = item.get("independent_successes")
        if successes is None:
            raise ManifestError("independent completions required for " + arm)
        spend = item.get("total_spend")
        if not _numeric(spend) or spend < 0:
            raise ManifestError("total spend required for " + arm)
        rate = independent_rate(successes, len(assigned))
        total_spend[arm] = spend
        rows.append((arm, successes, rate, spend))

    if not rows:
        raise ManifestError("no viable control arm")
    top_rate = max(row[2] for row in rows)
    if top_rate == 0:
        result = {
            "control": None,
            "reason": "undefined_cost_per_success",
            "total_spend": total_spend,
        }
        if fixed_comparator is not None:
            raise ManifestError("comparator fixation conflicts with undefined selection")
        return result

    tied = [row for row in rows if row[2] == top_rate]
    ranked = []
    for arm, successes, rate, spend in tied:
        if successes <= 0:
            raise ManifestError("cost per success undefined for tied arm")
        ranked.append((arm, spend / successes))
    best = min(ranked, key=lambda x: (x[1], x[0]))[0]
    if fixed_comparator is not None and fixed_comparator != best:
        raise ManifestError("comparator fixation mismatch")
    return {"control": best, "total_spend": total_spend}


def verify_comparator_fixation(control, rows):
    if not _nonempty_str(control):
        raise ManifestError("control required")
    if not isinstance(rows, (list, tuple)) or not rows:
        raise ManifestError("measured rows required")
    for row in rows:
        if not isinstance(row, dict) or row.get("comparator") != control:
            raise ManifestError("comparator changed during measured window")
    return True


def build_comparison_plan(manifest=None, verify_digest=None):
    if manifest is None or verify_digest is None:
        return withheld_template()
    try:
        validate_manifest(manifest, verify_digest)
    except ManifestError as exc:
        result = withheld_template()
        result["reason"] = str(exc)
        return result
    return {
        "status": "ready",
        "execution": False,
        "manifest_digest": manifest["signed_manifest_digest"],
        "commands": command_descriptors(manifest["command_script_hashes"], verify_digest),
        "assigned_ticket_ids": sorted(_assigned_ids(manifest)),
        "arms": list(ARMS),
    }

if __name__ == "__main__":
    design = withheld_template()
    design["script_pins"] = _local_script_pins()
    design["integration_episodes"] = materialize_integration_episodes()
    design["expected_arm_differences"] = _e01_expected_arm_differences()
    print(json.dumps(
        design,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ))
