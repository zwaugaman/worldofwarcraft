"""Review recorded raid effects without contacting or changing a game.

    python scripts/raid_review.py path/to/report.json
    python scripts/raid_review.py path/to/report.json --compare earlier/report.json

Select --realm for a two-realm concurrency report. CombatEntry.t and metric
bounds are simulation milliseconds; event_window uses Unix wall milliseconds.
They must never be mixed, including when the simulation runs at another speed.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys


DAMAGE = {"melee", "spell", "dot"}
HEALING = {"heal", "hot"}


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def mapping(value):
    return value if isinstance(value, dict) else {}


def history_frames(samples, realm, allow_unlabelled=True):
    """Retain sample order and unknown rows without mixing concurrent realms."""
    frames = []
    if not isinstance(samples, list):
        return frames
    for index, batch in enumerate(samples):
        nested = isinstance(batch, list)
        for offset, sample in enumerate(batch if nested else [batch]):
            reference = {"sample_index": index, "batch_index": offset if nested else None}
            if not isinstance(sample, dict):
                frames.append((reference, {}, "invalid sample"))
                continue
            label = sample.get("realm", sample.get("instance"))
            if label is not None and label != realm:
                continue
            if label is None and (nested or not allow_unlabelled):
                frames.append((reference, {}, "sample realm is unknown"))
                continue
            frames.append((reference, sample, None))
    return frames


def survival_history(name, guid, frames, raw_samples, begin, finish, end, endpoint_confirmed):
    """Describe retained state samples; never turn them into native death events."""
    alive_count = dead_count = 0
    deaths, recoveries, unknown, excluded, gaps = [], [], [], [], []
    previous, first, last, between = None, None, None, 0
    latest_counter, positive_counter = None, False
    counter_missing = 0
    counter_invalid = []
    window_known = number(begin) and number(finish) and finish > begin
    if not isinstance(raw_samples, list):
        gaps.append("sample history is missing or invalid")
    elif not raw_samples:
        gaps.append("sample history is empty")
    if not window_known:
        gaps.append("simulation-time metric bounds are unknown; history timing is not fully bounded")

    def counter(state, reference):
        nonlocal latest_counter, positive_counter, counter_missing
        probe = mapping(state.get("probe"))
        if "battle_resurrections" not in probe:
            counter_missing += 1
            return
        value = probe["battle_resurrections"]
        if type(value) is not int or value < 0:
            counter_invalid.append({**reference, "reason": "controller recovery count is not a nonnegative integer"})
            return
        if latest_counter is not None and value < latest_counter["count"]:
            gaps.append("controller recovery count decreased; controller state may have reset")
        latest_counter = {**reference, "count": value}
        positive_counter = positive_counter or value > 0

    for reference, sample, problem in frames:
        state = mapping(mapping(sample.get("actors")).get(name))
        timestamp = state.get("now_ms")
        reference = {**reference, "source": "samples", "game_ms": timestamp if number(timestamp) else None}
        if number(timestamp) and window_known and not begin <= timestamp <= finish:
            excluded.append({**reference, "reason": "outside actor simulation-time metric bounds"})
            continue
        reason = problem
        if not state:
            reason = reason or "actor sample is missing or invalid"
        elif not guid or state.get("guid") != guid:
            reason = "actor sample identity is missing or changed"
        if reason is None:
            counter(state, reference)
        value = state.get("alive")
        if reason is None and type(value) is not bool:
            reason = "alive is missing or is not a boolean"
        if reason is not None:
            unknown.append({**reference, "reported_alive": value if type(value) is bool else None, "reason": reason})
            between += 1
            continue
        if not number(timestamp):
            gaps.append("one or more actor samples lack game timestamps; sample order is retained")
        observation = {**reference, "alive": value}
        if previous is not None and number(timestamp) and number(previous["game_ms"]) and timestamp < previous["game_ms"]:
            gaps.append("sample game timestamps moved backwards; no transition is inferred across that edge")
            previous = None
        alive_count += value is True
        dead_count += value is False
        if previous is not None and previous["alive"] is not value:
            transition = {"from": previous, "to": observation, "unknown_samples_between": between,
                          "source": "sampled state transition; not a native death/resurrection event"}
            (recoveries if value else deaths).append(transition)
        first = first or observation
        previous = last = observation
        between = 0

    # Endpoint evidence and controller state remain distinct from sample edges.
    # In particular, an alive endpoint cannot erase an earlier dead sample.
    if guid and end.get("guid") == guid:
        counter(end, {"source": "combat_end", "sample_index": None, "batch_index": None,
                      "game_ms": end.get("now_ms") if number(end.get("now_ms")) else None})
    known = alive_count + dead_count
    if isinstance(raw_samples, list) and raw_samples and not frames:
        gaps.append("no samples for the selected realm")
    all_alive = False if dead_count else True if known and not unknown else None
    contradicted = dead_count > 0 or positive_counter or (endpoint_confirmed and end.get("alive") is False)
    reasons = []
    if dead_count:
        reasons.append("a retained actor sample explicitly reports alive=false")
    if positive_counter:
        reasons.append("the controller explicitly reports one or more observed recoveries")
    if endpoint_confirmed and end.get("alive") is False:
        reasons.append("the confirmed endpoint reports alive=false")
    return {"scope": "retained report samples in actor game-time bounds when timestamps are available",
        "sample_history_status": "observed" if known else "unknown",
        "retained_sample_rows": len(frames), "known_alive_observations": alive_count if known else None,
        "known_dead_observations": dead_count if known else None,
        "sampled_death_transitions": deaths if known else None,
        "sampled_recovery_transitions": recoveries if known else None,
        "first_known_sample": first, "last_known_sample": last,
        "unknown_alive_observations": unknown, "excluded_samples": excluded,
        "all_alive_in_sampled_history": all_alive,
        "alive_endpoint_after_dead_sample": end.get("alive") if dead_count and endpoint_confirmed else None,
        "latest_controller_recovery_count": latest_counter["count"] if latest_counter is not None else None,
        "controller_recovery_counter": {"field": "probe.battle_resurrections", "latest_observation": latest_counter,
            "missing_observations": counter_missing, "invalid_observations": counter_invalid,
            "positive_count_observed": positive_counter if latest_counter is not None else None},
        "continuous_survival_claim": False if contradicted else None,
        "continuous_survival_contradictions": reasons,
        "native_death_events": None, "native_resurrection_events": None, "native_events_checked": False,
        "evidence_gaps": list(dict.fromkeys(gaps)),
        "limits": ["Counts describe retained state observations/transitions, not exact deaths or native resurrection events.",
                   "No history or unknown alive state is not zero deaths. Unsampled intervals may hide a death and recovery.",
                   "Continuous survival is contradicted or unverified; finite samples never prove every intervening moment.",
                   "The recovery counter is the latest valid explicit controller value in report order, with endpoint last; missing values are not zero."]}


def review(report, realm=None):
    """Recalculate effects from each actor's own log, never spectator totals."""
    if not isinstance(report, dict):
        raise ValueError("Expected a JSON report object")
    outer = report
    if "realms" in report:
        realms = mapping(report["realms"])
        if realm is None or realm not in realms:
            raise ValueError("Select --realm from: " + ", ".join(sorted(realms)))
        report = mapping(realms[realm])
    elif realm is not None and realm != report.get("instance"):
        raise ValueError("Selected realm does not match this report")
    realm = realm or report.get("instance")
    baseline = mapping(report.get("baseline"))
    endpoint = mapping(report.get("combat_end"))
    metrics = mapping(report.get("metrics"))
    before_actors = mapping(baseline.get("actors"))
    end_actors = mapping(endpoint.get("actors"))
    boss = mapping(baseline.get("boss"))
    final_boss = mapping(endpoint.get("boss"))
    boss_guid = boss.get("guid")
    history_samples = report.get("samples", outer.get("samples") if outer is not report else None)
    frames = history_frames(history_samples, realm, allow_unlabelled=outer is report or "samples" in report)
    gaps = []
    actors = {}
    for name in sorted(set(metrics) | set(before_actors) | set(end_actors)):
        metric = mapping(metrics.get(name))
        before = mapping(before_actors.get(name))
        end = mapping(end_actors.get(name))
        probe = mapping(end.get("probe"))
        guid = end.get("guid") or before.get("guid")
        begin, finish = metric.get("measured_start_ms"), metric.get("measured_end_ms")
        valid_window = number(begin) and number(finish) and finish > begin
        confirmed = (valid_window and metric.get("endpoint_verified") is True
                     and not endpoint.get("snapshot_unconfirmed")
                     and type(end.get("alive")) is bool
                     and metric.get("alive_at_end") is end["alive"])
        actor_gaps = []
        if not guid:
            actor_gaps.append("missing actor identity")
        if before.get("guid") and end.get("guid") and before["guid"] != end["guid"]:
            actor_gaps.append("actor identity changed between baseline and endpoint")
        if not valid_window:
            actor_gaps.append("missing or invalid simulation-time metric bounds")
        controller_started = number(probe.get("started_ms"))
        if not controller_started:
            actor_gaps.append("combat controller start was not observed; preparation is not a combat window")
        elif valid_window and begin < probe["started_ms"]:
            actor_gaps.append("metric window begins before the observed combat controller start")
        if not confirmed:
            actor_gaps.append("combat endpoint is unconfirmed; rates and survival are unknown")
        entries = metric.get("combat_log")
        if not isinstance(entries, list):
            entries = []
            actor_gaps.append("combat log is missing")
        if len(entries) >= 5000:
            actor_gaps.append("combat log reached SDK ring capacity; earlier events may be absent")
        totals = Counter()
        effects = {}
        excluded = invalid = 0
        for entry in entries:
            if not isinstance(entry, dict) or not number(entry.get("t")):
                invalid += 1
                continue
            if not valid_window or not begin <= entry["t"] <= finish:
                excluded += 1
                continue
            if not guid or mapping(entry.get("src")).get("guid") != guid:
                continue
            kind = entry.get("kind")
            if not isinstance(kind, str):
                invalid += 1
                continue
            if kind not in DAMAGE | HEALING:
                continue
            amount = entry.get("amount", 0)
            if not number(amount) or amount < 0:
                invalid += 1
                continue
            category = "damage" if kind in DAMAGE else "healing"
            totals[category] += amount
            if category == "damage" and boss_guid and mapping(entry.get("dst")).get("guid") == boss_guid:
                totals["boss_damage"] += amount
            spell = str(entry.get("spell", 0))
            effect = effects.setdefault(spell, {"events": 0, "damage": 0, "healing": 0})
            effect["events"] += 1
            effect[category] += amount
        if invalid:
            actor_gaps.append(f"{invalid} malformed combat entries excluded")
        if not boss_guid:
            actor_gaps.append("missing boss identity; boss damage is unknown")
        for key in ("damage", "boss_damage", "healing"):
            if key == "boss_damage" and not boss_guid:
                continue
            if key in metric and metric[key] != totals[key]:
                actor_gaps.append(f"stored {key} differs from bounded native log")
        outcomes = Counter()
        unresolved = []
        attempts = probe.get("attempts")
        attempts = attempts if isinstance(attempts, list) else []
        for index, attempt in enumerate(attempts):
            if not isinstance(attempt, dict):
                continue
            outcome = mapping(attempt.get("outcome"))
            code = mapping(outcome.get("error")).get("code")
            if code == "wait_timeout":
                outcomes["unresolved_wait"] += 1
                unresolved.append({"attempt_index": index, "at_ms": attempt.get("at_ms"),
                    "operation": attempt.get("name") or attempt.get("op"),
                    "spell": attempt.get("spell"), "request_id": outcome.get("id")})
            elif outcome.get("ok") is True:
                outcomes["acknowledged"] += 1
            elif code:
                outcomes[str(code)] += 1
            else:
                outcomes["unknown"] += 1
        seconds = (finish - begin) / 1000 if valid_window else None
        rates_known = confirmed and not actor_gaps
        actors[name] = {"guid": guid, "game_seconds": seconds,
            "combat_controller_started": controller_started,
            "endpoint_verified": confirmed, "alive_at_end": end.get("alive") if confirmed else None,
            "damage": totals["damage"], "boss_damage": totals["boss_damage"] if boss_guid else None,
            "healing": totals["healing"],
            "dps": round(totals["damage"] / seconds, 2) if rates_known else None,
            "hps": round(totals["healing"] / seconds, 2) if rates_known else None,
            "effects_by_spell": effects, "request_outcomes": dict(outcomes),
            "unresolved_waits": unresolved, "retained_attempts": len(attempts),
            "omitted_attempts": probe.get("omitted_attempts", 0),
            "excluded_outside_window": excluded, "evidence_gaps": actor_gaps,
            "survival_history": survival_history(name, guid, frames, history_samples, begin, finish, end, confirmed)}
        gaps.extend(f"{name}: {gap}" for gap in actor_gaps)
    if not actors:
        gaps.append("no actor measurements")
    delta = None
    if (boss_guid and final_boss.get("guid") == boss_guid
            and number(boss.get("health")) and number(final_boss.get("health"))
            and not endpoint.get("snapshot_unconfirmed")):
        delta = boss["health"] - final_boss["health"]
    restoration = report.get("restored", outer.get("restored"))
    if isinstance(restoration, list):
        restoration = next((v for v in restoration if isinstance(v, dict) and v.get("instance") == realm), None)
    restoration = mapping(restoration)
    speeds = sorted({a["simulation_speed"] for a in before_actors.values()
                     if isinstance(a, dict) and number(a.get("simulation_speed"))})
    samples = report.get("samples", [])
    samples = samples if isinstance(samples, list) else []
    combat_observed = any(mapping(mapping(sample).get("boss")).get("in_combat") is True
                          for batch in samples
                          for sample in (batch if isinstance(batch, list) else [batch]))
    combat_observed = combat_observed or final_boss.get("in_combat") is True
    combat_observed = combat_observed or any((a["boss_damage"] or 0) > 0 for a in actors.values())
    observed_health = [unit["health"] for batch in samples
                       for sample in (batch if isinstance(batch, list) else [batch])
                       for unit in [mapping(mapping(sample).get("boss"))]
                       if boss_guid and unit.get("guid") == boss_guid and number(unit.get("health"))]
    lowest_health = min(observed_health) if observed_health else None
    # A summary flag is only a reported claim here. This read-only reviewer does
    # not reopen event archives, validate their timestamps or establish a kill.
    return {"schema_version": 1, "instance": realm,
        "recorded_source_sha256": mapping(report.get("source_sha256")),
        "recorded_sdk_runtime": mapping(report.get("sdk_runtime")),
        "encounter_entry": boss.get("entry"), "simulation_speeds": speeds,
        "combat_observed": combat_observed,
        "actors": actors, "measured_actor_damage": sum(a["damage"] for a in actors.values()),
        "measured_actor_healing": sum(a["healing"] for a in actors.values()),
        "boss_health_decrease": delta,
        "lowest_sampled_boss_health": lowest_health,
        "boss_health_recovered_after_low": (final_boss["health"] > lowest_health
            if lowest_health is not None and final_boss.get("guid") == boss_guid
            and number(final_boss.get("health")) and not endpoint.get("snapshot_unconfirmed") else None),
        "all_alive_at_observed_endpoint": (all(a["alive_at_end"] is True for a in actors.values())
                                      if actors and all(a["endpoint_verified"] for a in actors.values()) else None),
        "survival_history_summary": {
            "all_alive_in_sampled_history": (False if any(a["survival_history"]["all_alive_in_sampled_history"] is False for a in actors.values())
                else True if actors and all(a["survival_history"]["all_alive_in_sampled_history"] is True for a in actors.values()) else None),
            "continuous_survival_claim": False if any(a["survival_history"]["continuous_survival_claim"] is False for a in actors.values()) else None,
            "actors_with_dead_samples": [name for name, a in actors.items() if (a["survival_history"]["known_dead_observations"] or 0) > 0],
            "actors_with_sampled_recoveries": [name for name, a in actors.items() if a["survival_history"]["sampled_recovery_transitions"]],
            "actors_alive_at_endpoint_after_dead_sample": [name for name, a in actors.items() if a["survival_history"]["alive_endpoint_after_dead_sample"] is True],
            "actors_with_unknown_history": [name for name, a in actors.items() if a["survival_history"]["sample_history_status"] == "unknown" or a["survival_history"]["unknown_alive_observations"]]},
        "reported_kill_confirmed": report.get("kill_confirmed"),
        "reported_infrastructure_passed": report.get("infrastructure_passed", outer.get("concurrency_passed")),
        "reported_restored": restoration.get("restored"),
        "cleanup_errors": report.get("cleanup_errors", []), "run_error": report.get("error", outer.get("error")),
        "evidence_gaps": gaps,
        "limits": ["Effects cover observed actor bodies; pet damage is not attributed to an owner.",
                   "A native effect and a timed-out request can coexist; aggregate effects do not resolve a particular request.",
                   "Actor windows can start and end at different game times; totals are not one synchronized raid meter.",
                   "Endpoint survival and sampled survival history are distinct; request outcomes describe retained probe attempts, which may extend past metric bounds.",
                   "Bounded survival, boss damage, restoration and a verified boss kill are separate outcomes.",
                   "Rates require a confirmed endpoint and consistent retained logs; visibility gaps can still omit effects."]}


def load_review(path, realm=None):
    path = Path(path)
    raw = path.read_bytes()
    result = review(json.loads(raw), realm)
    result["source"] = {"path": str(path.resolve()), "sha256": hashlib.sha256(raw).hexdigest()}
    return result


def compare(current, previous):
    if (current.get("encounter_entry") is None
            or current["encounter_entry"] != previous.get("encounter_entry")
            or set(current["actors"]) != set(previous["actors"])):
        raise ValueError("Comparison requires the same observed encounter and actor roster")
    values = {}
    new_sources = current.get("recorded_source_sha256", {})
    old_sources = previous.get("recorded_source_sha256", {})
    source_changes = {name: {"previous": old_sources.get(name), "current": new_sources.get(name)}
                      for name in sorted(set(old_sources) | set(new_sources))
                      if old_sources.get(name) != new_sources.get(name)}
    for name, actor in current["actors"].items():
        prior = previous["actors"][name]
        values[name] = {key + "_change": round(actor[key] - prior[key], 2)
                       if number(actor[key]) and number(prior[key]) else None for key in ("dps", "hps")}
    return {"previous_source": previous.get("source"), "actors": values,
            "recorded_source_changes": source_changes,
            "causal_improvement_proven": False,
            "limits": "Rates normalize by each actor's game seconds. Gear, talents, strategies, encounter phases and observation coverage may differ; a rate change alone does not establish its cause."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--realm")
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--compare-realm", help="realm in a multi-realm comparison report")
    args = parser.parse_args()
    try:
        result = load_review(args.report, args.realm)
        if args.compare:
            result["comparison"] = compare(result, load_review(args.compare, args.compare_realm))
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
