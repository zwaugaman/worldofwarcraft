"""Read-only checks of the prepared Anub'Rekhan roster and its actual equipment.

Saved evidence: --prepared <prepared.json> --plan <plan.json>
Fresh observation: --instance <realm> [--output <audit.json>]
No preparation, movement, spell casts, equipment changes or cleanup are issued.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
# Item.slot is an inventory TYPE, not its current equipment position. The SDK
# exposes actual position as bag=255 / bag_slot, including bags at 19..22.
SLOTS = ("head", "neck", "shoulders", "shirt", "chest", "waist", "legs",
         "feet", "wrists", "hands", "finger1", "finger2", "trinket1",
         "trinket2", "back", "main_hand", "off_hand", "ranged", "tabard")
SLOT_INDEX = {name: index for index, name in enumerate(SLOTS)}
SLOT_INDEX["shoulder"] = 2
CORE_SLOTS = set(SLOTS[:16]) - {"shirt"}
BODY_SLOTS = {"head", "shoulders", "chest", "waist", "legs", "feet", "wrists", "hands"}
SPEC_ROLES = {"protwarrior": "Tank", "protpaladin": "Tank", "holy": "Healer",
              "holypaladin": "Healer", "restodruid": "Healer", "combat": "DPS",
              "frost": "DPS", "affliction": "DPS", "marksmanship": "DPS", "elemental": "DPS"}
SPEC_CLASSES = {"protwarrior": "warrior", "protpaladin": "paladin", "holy": "priest",
                "holypaladin": "paladin", "restodruid": "druid", "combat": "rogue",
                "frost": "mage", "affliction": "warlock", "marksmanship": "hunter", "elemental": "shaman"}
TERMINAL_TASKS = {"done", "failed", "stopped"}
# Required native ranks for this level-80 encounter policy. These IDs are
# present in data/dbc/Spell.dbc and the recorded native role rotations. Checking
# only spells.find(name) would accept a known low-rank heal as fully trained.
REQUIRED_SPELLS = {
    "protwarrior": {"Defensive Stance": 71, "Taunt": 355, "Shield Wall": 871,
                    "Shield Slam": 47488, "Devastate": 47498, "Thunder Clap": 47502},
    "protpaladin": {"Righteous Fury": 25780, "Hand of Reckoning": 62124, "Holy Shield": 48952,
                    "Hammer of the Righteous": 53595, "Shield of Righteousness": 61411, "Avenger's Shield": 48827},
    "holy": {"Greater Heal": 48063, "Flash Heal": 48071, "Renew": 48068,
             "Power Word: Shield": 48066, "Prayer of Mending": 48113, "Guardian Spirit": 47788},
    "holypaladin": {"Holy Light": 48782, "Holy Shock": 48825, "Beacon of Light": 53563, "Lay on Hands": 48788},
    "restodruid": {"Healing Touch": 48378, "Rejuvenation": 48441, "Regrowth": 48443,
                  "Lifebloom": 48451, "Nourish": 50464, "Tree of Life": 33891},
    "combat": {"Sinister Strike": 48638, "Eviscerate": 48668, "Slice and Dice": 6774, "Blade Flurry": 13877},
    "frost": {"Frostbolt": 42842, "Icy Veins": 12472, "Summon Water Elemental": 31687},
    "affliction": {"Corruption": 47813, "Unstable Affliction": 47843, "Haunt": 59164, "Shadow Bolt": 47809},
    "marksmanship": {"Auto Shot": 75, "Chimera Shot": 53209, "Aimed Shot": 49050,
                     "Serpent Sting": 49001, "Steady Shot": 49052},
    "elemental": {"Lightning Bolt": 49238, "Lava Burst": 60043, "Flame Shock": 49233, "Totem of Wrath": 57722},
}
OPTIONAL_SPELLS = {"restodruid": {"Rebirth": 48477}}
MAX_RAW_RATING = 2**32 - 1
TANK_DEFENSE_FLOOR_LABEL = "raw rating planning floor, conditional model; crit protection unverified"


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def validate_tank_defense_rating_floor(value):
    if value is not None and not (integer(value, 1) and value <= MAX_RAW_RATING):
        raise ValueError(f"min_tank_defense_rating must be an integer from 1 to {MAX_RAW_RATING}, or None")
    return value


def parse_tank_defense_rating_floor(value):
    try:
        return validate_tank_defense_rating_floor(int(value))
    except (ValueError, TypeError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def validate_item_durability_fraction(value):
    if not (type(value) in (int, float) and 0 < value <= 1 and math.isfinite(value)):
        raise ValueError("min_item_durability_fraction must be a finite number greater than 0 and at most 1")
    return value


def parse_item_durability_fraction(value):
    try:
        return validate_item_durability_fraction(float(value))
    except (ValueError, TypeError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def item_durability_check(item, durable_slot, minimum):
    # SDK uint32 fields use omitempty: absent current with max>0 means zero,
    # while max=0 is legitimate for jewelry and held-in-off-hand items.
    maximum, current = item.get("max_durability", 0), item.get("durability", 0)
    unknown = item.get("unknown") or {}
    valid = (integer(maximum) and integer(current) and current <= maximum and
             (maximum > 0 or not durable_slot) and
             not any(field in unknown for field in ("durability", "max_durability")))
    fraction = current / maximum if valid and maximum > 0 else None
    if not valid:
        status = "unknown"
    elif item.get("broken") is True or (maximum > 0 and current == 0):
        status = "broken"
    elif maximum == 0:
        status = "not_applicable"
    else:
        status = "meets_floor" if fraction >= minimum else "below_floor"
    return {"minimum_fraction": minimum, "current": current if integer(current) else None,
            "maximum": maximum if integer(maximum) else None, "fraction": fraction, "status": status,
            "current_source": "observed" if "durability" in item else "sdk_omitted_zero",
            "passed": status in ("meets_floor", "not_applicable")}


def tank_defense_rating_policy(actors, roles, observations, minimum):
    result = {"enabled": minimum is not None, "minimum": minimum, "label": TANK_DEFENSE_FLOOR_LABEL,
              "passed": True, "role_errors": [], "tanks": {}}
    if minimum is None:
        return result
    tank_actors = [a for a in actors if SPEC_ROLES.get(a["Spec"]) == "Tank"]
    expected = {a["Char"] for a in tank_actors}
    declared = {name for name, role in roles.items() if role == "Tank"}
    if (set(roles) != {a["Char"] for a in actors} or
            any(role not in ("Tank", "Healer", "DPS") for role in roles.values()) or
            Counter(a["Spec"] for a in tank_actors) != {"protwarrior": 1, "protpaladin": 1} or declared != expected):
        result["role_errors"].append("The floor requires exactly the two fixture tank specs with matching declared Tank roles.")
    for actor in actors:
        name = actor["Char"]
        if name not in (expected | declared):
            continue
        state = observations.get(name) or {}
        stats = state.get("stats") or {}
        value = stats.get("defense_rating")
        unknown = stats.get("unknown") or {}
        valid_value = integer(value) and value <= MAX_RAW_RATING
        if (name not in expected or name not in declared or
                SPEC_CLASSES.get(actor["Spec"]) != actor["Class"] or
                state.get("class") not in (None, actor["Class"])):
            status, reason = "invalid_role", "Tank role, spec or observed/planned class does not match this fixture."
        elif state.get("class") is None or not valid_value or "defense_rating" in unknown:
            status, reason = "unknown", unknown.get("defense_rating") or "Native class/raw defense rating is missing or not a valid uint32 observation."
        elif value < minimum:
            status, reason = "below_floor", f"Observed raw defense rating {value} is below the selected planning floor {minimum}."
        else:
            status, reason = "meets_floor", "Observed raw rating meets this selected planning floor; it does not verify crit protection."
        result["tanks"][name] = {"role": roles.get(name), "spec": actor["Spec"],
            "raw_defense_rating": value if valid_value else None, "status": status,
            "reason": reason, "passed": status == "meets_floor"}
    result["passed"] = not result["role_errors"] and len(result["tanks"]) == 2 and all(t["passed"] for t in result["tanks"].values())
    return result


def audit_actor(actor, role, state, policy, *, min_item_durability_fraction=1.0):
    issues = []

    def issue(area, code, message, severity="error", **details):
        issues.append(dict(area=area, code=code, message=message, severity=severity, **details))

    def require(condition, area, code, message, **details):
        if not condition:
            issue(area, code, message, **details)

    result = {"role": role, "spec": actor["Spec"], "issues": issues, "equipment": {}}
    if not isinstance(state, dict):
        issue("observation", "actor_not_observed", "No character snapshot was available.")
        return dict(result, equipment_passed=False, preparation_passed=False, role_stats_passed=False)
    spec = actor["Spec"]
    require(SPEC_ROLES.get(spec) == role and SPEC_CLASSES.get(spec) == actor["Class"],
            "preparation", "role_policy", "The planned class, spec and role do not agree.")
    require(state.get("level") == 80 and actor["Kit"].get("Level") == 80,
            "preparation", "level", "Both the kit and observed character must be level 80.")
    require(state.get("class") == actor["Class"], "preparation", "class", "Observed class differs from the plan.")
    require(state.get("alive") is True, "preparation", "alive", "Character is not confirmed alive.")
    require(state.get("combat") is False, "preparation", "combat", "Character is not confirmed out of combat.")
    position = state.get("position") or {}
    require(position.get("map") == 533, "preparation", "map", "Character is not observed in Naxxramas (map 533).")
    health = state.get("health") or {}
    require(integer(health.get("max"), 1) and health.get("current") == health.get("max"),
            "preparation", "health", "Full health was not observed.")
    power = state.get("power") or {}
    power_type = {"warrior": "rage", "rogue": "energy"}.get(actor["Class"], "mana")
    require(power.get("type") == power_type, "preparation", "power_type", "Expected power type was not observed.")
    if power_type == "mana":
        require(integer(power.get("max"), 1) and number(power.get("current")) and
                power["max"] * .98 <= power["current"] <= power["max"],
                "preparation", "mana", "At least 98% mana was not observed.")
    tasks = state.get("tasks")
    if not isinstance(tasks, list):
        issue("preparation", "tasks_unknown", "Task state was not observed.")
    else:
        active = [task for task in tasks if not isinstance(task, dict) or task.get("state") not in TERMINAL_TASKS]
        require(not active, "preparation", "tasks_active_or_unknown", "Active or unknown tasks prevent an idle pre-pull check.", tasks=active)

    talents = state.get("talents") or {}
    spent = {}
    valid = isinstance(talents.get("trees"), list)
    for tree in talents.get("trees", []) if valid else []:
        if not isinstance(tree, dict) or not isinstance(tree.get("talents"), list) or tree.get("name") in spent:
            valid = False
            break
        ranks = tree["talents"]
        if any(not isinstance(t, dict) or not integer(t.get("rank")) or not integer(t.get("max_rank"), 1)
               or t["rank"] > t["max_rank"] for t in ranks):
            valid = False
            break
        spent[tree.get("name")] = sum(t["rank"] for t in ranks)
    expected = {part["tree"]: part["points"] for part in policy} if policy else None
    result["talents"] = {"unspent": talents.get("points"), "allocated": sum(spent.values()) if valid else None,
                         "trees": spent, "expected_trees": expected, "rank_source": talents.get("rank_source")}
    require(talents.get("rank_source") == "server_talent_info", "preparation", "talent_rank_source",
            "Native active-spec talent allocations are required; spellbook inference can lose upgraded talent ranks.")
    require(valid and talents.get("points") == 0 and sum(spent.values()) == 71,
            "preparation", "talent_budget", "A complete observed 71-point allocation with zero unspent points is required.")
    require(expected is not None and {k: v for k, v in spent.items() if v} == expected,
            "preparation", "talent_build", "Observed tree allocations do not match the saved role build policy.")

    items = state.get("items")
    equipped = {}
    if not isinstance(items, list):
        issue("equipment", "items_unknown", "The carried/equipped item list was not observed.")
        items = []
    for item in items:
        if not isinstance(item, dict):
            issue("equipment", "item_invalid", "Invalid item observation.")
            continue
        index = item.get("bag_slot")
        if item.get("bag") != 255 or not integer(index) or index >= len(SLOTS):
            continue
        if item.get("equipped") is not True:
            issue("equipment", "equipment_state_unknown", "An equipment position lacks equipped=true.", slot=SLOTS[index])
            continue
        if index in equipped:
            issue("equipment", "duplicate_slot", "Multiple items claim one equipment position.", slot=SLOTS[index])
        equipped[index] = item

    planned = {}
    for slot, entry in actor["Kit"].get("Gear", {}).items():
        if slot not in SLOT_INDEX or not integer(entry, 1) or SLOT_INDEX[slot] in planned:
            issue("equipment", "kit_slot_invalid", "The kit contains an invalid or duplicate equipment slot.", slot=slot)
        else:
            planned[SLOT_INDEX[slot]] = entry
    required = {SLOT_INDEX[s] for s in CORE_SLOTS}
    if role == "Tank" or spec == "combat":
        required.add(16)
    if spec == "marksmanship":
        required.add(17)
    require(required <= planned.keys(), "equipment", "kit_incomplete", "The plan omits required combat slots.",
            missing=[SLOTS[i] for i in sorted(required - planned.keys())])

    for index in sorted(set(planned) | set(equipped)):
        if index in (3, 18) and index not in planned:  # starting shirts/tabards are cosmetic
            continue
        slot = SLOTS[index]
        item = equipped.get(index)
        if item is None:
            issue("equipment", "slot_missing", "Planned item is not equipped in its actual position.", slot=slot, expected_entry=planned[index])
            continue
        result["equipment"][slot] = {k: item[k] for k in ("entry", "name", "slot", "item_level", "quality",
            "usable", "durability", "max_durability", "stats") if k in item}
        require(planned.get(index) == item.get("entry"), "equipment", "kit_mismatch",
                "Equipped item differs from the saved fixture; review or update the plan before comparing attempts.",
                slot=slot, expected_entry=planned.get(index), observed_entry=item.get("entry"))
        require(bool(item.get("name")) and integer(item.get("item_level"), 1) and integer(item.get("required_level")),
                "equipment", "template_unknown", "Item metadata is incomplete; retry observation after native item queries settle.", slot=slot)
        require(item.get("usable") is True and integer(item.get("required_level")) and item["required_level"] <= 80,
                "equipment", "item_unusable", "The equipped item is not confirmed usable at level 80.", slot=slot)
        require(integer(item.get("item_level"), 1) and item["item_level"] <= 200 and
                item.get("quality") in ("uncommon", "rare"), "equipment", "item_limits",
                "Combat gear must fit the fixture's uncommon/rare and item-level-200 ceiling.", slot=slot)
        durable_slot = slot in BODY_SLOTS or (slot in ("main_hand", "off_hand") and item.get("slot") != "held_in_off_hand")
        durability = item_durability_check(item, durable_slot, min_item_durability_fraction)
        result["equipment"][slot]["durability_check"] = durability
        require(durability["status"] != "unknown", "equipment", "durability_unknown",
                "Durability metadata is missing, invalid or uncertain for this combat item.", slot=slot, **durability)
        require(durability["passed"] or durability["status"] == "unknown", "equipment", "repair_needed",
                "Equipment must be unbroken and meet the selected durability fraction.", slot=slot, **durability)
        if item.get("quality") == "uncommon":
            issue("equipment", "uncommon_gear", "This piece is green quality; the kit is not entirely blue gear.", "warning", slot=slot, entry=item.get("entry"))

    if role == "Tank":
        shield = equipped.get(16, {})
        require(shield.get("slot") == "shield", "equipment", "tank_shield", "This shield-tank build requires an equipped shield.")
        require(all(equipped.get(SLOT_INDEX[s], {}).get("subclass") == 4 for s in BODY_SLOTS),
                "equipment", "tank_plate", "The planned warrior/paladin tanks require plate in all body slots.")
    elif spec == "combat":
        require(all(equipped.get(i, {}).get("class") == "weapon" and equipped[i].get("slot") in ("one_hand", "main_hand", "off_hand")
                    for i in (15, 16)), "equipment", "dual_weapons", "Combat rogue requires two equipped one-handed weapons.")
    elif spec == "marksmanship":
        weapon = equipped.get(17, {})
        require(weapon.get("class") == "weapon" and weapon.get("subclass") in (2, 3, 18),
                "equipment", "ranged_weapon", "Hunter needs an equipped bow, gun or crossbow.")
        ammo_type = 3 if weapon.get("subclass") == 3 else 2
        ammo = sum(i.get("count", 0) for i in items if isinstance(i, dict) and i.get("class") == "projectile" and
                   i.get("subclass") == ammo_type and integer(i.get("count")) and i.get("usable") is True)
        result["compatible_ammunition_in_bags"] = ammo
        require(ammo > 0, "equipment", "ammunition", "No usable ammunition matching the hunter's equipped weapon was observed.")

    supplies = {}
    for item in items:
        if isinstance(item, dict) and integer(item.get("entry"), 1) and integer(item.get("count")):
            supplies[item["entry"]] = supplies.get(item["entry"], 0) + item["count"]
    result["supplies"] = []
    for planned_item in actor["Kit"].get("Items", []):
        entry = planned_item["Entry"]
        count = supplies.get(entry, 0)
        required = not (spec == "restodruid" and entry == 44614)
        result["supplies"].append({"entry": entry, "count": count, "initial_kit_count": planned_item["Count"], "required": required})
        if required:
            require(count > 0, "supplies", "supply_missing", "A planned consumable, ammunition or reagent is exhausted or unobserved.", entry=entry)

    spellbook = state.get("capabilities") or {}
    result["capabilities"] = {}
    for name, spell_id in REQUIRED_SPELLS.get(spec, {}).items():
        observed = spellbook.get(name) or {}
        result["capabilities"][name] = {"required_id": spell_id, **observed}
        require(observed.get("required_id") == spell_id and observed.get("known") is True,
                "capabilities", "required_spell", "Required level-80 role capability/rank is absent or unobserved.", name=name, spell=spell_id)
    if spec == "restodruid":
        observed = spellbook.get("Rebirth") or {}
        known = observed.get("known") if observed.get("required_id") == 48477 else None
        count = supplies.get(44614, 0) if isinstance(state.get("items"), list) else None
        result["battle_resurrection"] = {"spell": 48477, "known": known, "reagent": 44614, "count": count,
            "capable_and_supplied": (known is True and count > 0) if known is not None and count is not None else None,
            "scope": "training and inventory; cooldown and target eligibility are not checked"}
    if spec in ("affliction", "marksmanship"):
        pet = state.get("pet_info") or {}
        result["pet"] = pet
        hp = pet.get("health") or {}
        require(isinstance(pet.get("guid"), str) and pet["guid"] not in ("", "0") and pet.get("level") == 80 and
                integer(hp.get("max"), 1) and hp.get("current") == hp.get("max") and bool(pet.get("spells")),
                "pets", "pet_not_ready", "The planned permanent pet must be observed, level 80, fully healthy and have its ability bar.")

    stats = state.get("stats") or {}
    critical = (("armor", "defense_rating") if role == "Tank" else ("bonus_healing",) if role == "Healer"
                else ("ranged_attack_power", "ranged_dps") if spec == "marksmanship"
                else ("attack_power", "melee_dps") if spec == "combat" else ("spell_power",))
    fields = set(critical) | {"defense_rating", "defense_skill_base", "defense_skill_temporary_bonus",
        "defense_skill_permanent_bonus", "defense_skill_with_bonuses", "melee_hit_rating", "ranged_hit_rating", "spell_hit_rating"}
    unknown = stats.get("unknown") or {}
    result["role_stats"] = {"observed": {k: stats[k] for k in sorted(fields) if k in stats},
                            "unknown": {k: v for k, v in unknown.items() if k in fields or k == "effective_defense_skill"}}
    for field in critical:
        require(field not in unknown and number(stats.get(field)) and stats[field] > 0,
                "role_stats", "role_stat_unknown_or_zero", "A required role stat is missing, uncertain or zero.", field=field)
    if role == "Tank":
        issue("role_stats", "tank_survivability_unverified",
              "Defense rating and base defense skill are different units. Effective defense, resilience and aura effects are not fully observed; boss critical-hit protection is unverified.", "warning")
    for area in ("equipment", "preparation", "role_stats", "supplies", "capabilities", "pets"):
        result[area + "_passed"] = not any(i["severity"] == "error" and i["area"] == area for i in issues)
    return result


def audit(plan, observations, policies, *, require_battle_resurrection=False, min_tank_defense_rating=None,
          min_item_durability_fraction=1.0):
    minimum = validate_tank_defense_rating_floor(min_tank_defense_rating)
    durability_minimum = validate_item_durability_fraction(min_item_durability_fraction)
    if not isinstance(plan, dict) or not isinstance(observations, dict) or not isinstance(policies, dict):
        raise ValueError("Plan, actor observations and build policies must be JSON objects")
    context = observations if "actors" in observations else {}
    observations = context.get("actors", observations)
    actors = plan.get("scenario", {}).get("Agents")
    roles = plan.get("roles")
    if not isinstance(actors, list) or not isinstance(roles, dict) or any(
            not isinstance(a, dict) or not all(isinstance(a.get(k), str) and a[k] for k in ("Char", "Class", "Spec"))
            or not isinstance(a.get("Kit"), dict) for a in actors):
        raise ValueError("Plan must contain named scenario agents, classes, specs, kits and roles")
    names = [a["Char"] for a in actors]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate character names in plan")
    roster_errors = []
    if len(actors) != 10 or set(roles) != set(names) or Counter(roles.values()) != {"Tank": 2, "Healer": 3, "DPS": 5}:
        roster_errors.append("Expected exactly ten actors with two tanks, three healers and five DPS.")
    if set(observations) - set(names):
        roster_errors.append("Snapshot contains characters outside this saved roster: " + ", ".join(sorted(set(observations) - set(names))))
    results = {a["Char"]: audit_actor(a, roles.get(a["Char"]), observations.get(a["Char"]), policies.get(a["Spec"]),
                                    min_item_durability_fraction=durability_minimum) for a in actors}
    checks = {area + "_passed": not roster_errors and all(a.get(area + "_passed", False) for a in results.values())
              for area in ("equipment", "preparation", "role_stats", "supplies", "capabilities", "pets")}
    group_errors = group_checks(names, observations, context)
    checks["group_passed"] = not group_errors
    battle_resurrection_observed = any(a.get("battle_resurrection", {}).get("capable_and_supplied") is True for a in results.values())
    checks["battle_resurrection_passed"] = not require_battle_resurrection or battle_resurrection_observed
    defense_policy = tank_defense_rating_policy(actors, roles, observations, minimum)
    checks["tank_defense_rating_passed"] = defense_policy["passed"]
    for name, tank in defense_policy["tanks"].items():
        if not tank["passed"]:
            results[name]["issues"].append({"area": "tank_defense_rating", "code": "tank_defense_rating_" + tank["status"],
                "severity": "error", "message": tank["reason"], "minimum": minimum,
                "raw_defense_rating": tank["raw_defense_rating"], "label": TANK_DEFENSE_FLOOR_LABEL})
    return {"schema_version": 1, "scope": "observed_pre_pull_requirements", **checks,
            "passed": all(checks.values()) and not context.get("observation_errors"),
            "roster_errors": roster_errors, "group_errors": group_errors, "actors": results,
            "battle_resurrection_required": require_battle_resurrection,
            "battle_resurrection_observed": battle_resurrection_observed,
            "tank_defense_rating_policy": defense_policy,
            "min_item_durability_fraction": durability_minimum,
            "combat_suitability_verified": False,
            "limits": ["A matching kit and positive role stats do not prove sufficient boss survivability or throughput.",
                       "This audit does not independently verify gear-source provenance, active buffs, equipped ammunition selection or full boss critical-hit immunity.",
                       "Actor observations are separate samples, not an atomic pull gate. Saved evidence does not establish current readiness."]}


def group_checks(names, observations, context):
    errors = []
    realm = context.get("instance")
    guids = {name: (observations.get(name) or {}).get("guid") for name in names}
    if not isinstance(realm, str) or not realm or any(not isinstance(g, str) or not g.isdigit() or int(g) <= 0 for g in guids.values()):
        return ["Realm and native character GUIDs must be observed; names alone are insufficient."]
    if len(set(guids.values())) != len(names):
        errors.append("Native character GUIDs are not unique within this realm.")
    boss_guids = set()
    for name in names:
        actor = observations.get(name) or {}
        group = actor.get("group") or {}
        members = group.get("members") or []
        expected = set(guids.values()) - {guids[name]}
        seen = set(actor.get("visible_players") or [])
        actual = [m.get("guid") for m in members if isinstance(m, dict)]
        if actor.get("realm") != realm or group.get("raid") is not True or len(actual) != 9 or set(actual) != expected:
            errors.append(name + ": raid membership/GUIDs do not match this realm's ten-person roster.")
        if not expected <= seen:
            errors.append(name + ": not all nine peer GUIDs are mutually visible.")
        boss = actor.get("boss") or {}
        if boss.get("entry") != 15956 or boss.get("alive") is not True or boss.get("in_combat") is not False or not boss.get("guid"):
            errors.append(name + ": an idle living Anub'Rekhan is not observed.")
        else:
            boss_guids.add(boss["guid"])
    if len(boss_guids) != 1:
        errors.append("All actors must see the same native boss GUID, proving shared encounter visibility.")
    rows = context.get("group_database") or []
    if len(rows) != 10 or {r.get("name") for r in rows} != set(names) or any(
            r.get("guid") != guids.get(r.get("name")) or r.get("difficulty") != 0 or r.get("online") != 1 or not r.get("group_guid") for r in rows):
        errors.append("A realm-qualified database observation must confirm all ten GUIDs online in 10-player normal.")
    elif len({r["group_guid"] for r in rows}) != 1:
        errors.append("Database group GUIDs differ within the selected realm.")
    return errors


def group_database(raid):
    """Read immutable realm routing, without changing windows_lab's selection."""
    import windows_lab as lab
    names = [actor["Char"] for actor in raid.actors]
    if any(not re.fullmatch(r"[A-Za-z]{2,12}", name) for name in names):
        raise ValueError("Invalid native character name in plan")
    record = lab.read_json(raid.directory / "processes.json")["mysql"]
    if not lab.record_owned(record) or lab.listener_pid(raid.ports["mysql"]) != record["pid"]:
        raise RuntimeError("Owned realm database listener is unavailable")
    query = ("SELECT c.name,c.guid,g.guid,g.raidDifficulty,c.online FROM acore_characters.characters c "
             "LEFT JOIN acore_characters.group_member m ON m.memberGuid=c.guid "
             "LEFT JOIN acore_characters.groups g ON g.guid=m.guid WHERE c.name IN (" +
             ",".join("'" + name + "'" for name in names) + ") ORDER BY c.name;")
    env = lab.environment()
    env["MYSQL_PWD"] = "password"  # same local-only credential as windows_lab.sql
    command = [str(lab.MYSQL / "bin/mysql.exe"), "--no-defaults", "--host=127.0.0.1", "--protocol=tcp",
               f"--port={raid.ports['mysql']}", "--connect-timeout=5", "--user=root", "--batch", "--raw", "--skip-column-names"]
    with lab.deadline_scope(raid.io_deadline):
        completed = lab.run(command, input=query, text=True, capture_output=True, env=env,
                            timeout=lab.time_budget(10))
    rows = []
    for line in completed.stdout.splitlines():
        name, guid, group, difficulty, online = line.split("\t")
        rows.append({"name": name, "guid": guid, "group_guid": group if group != "NULL" else None,
                     "difficulty": int(difficulty) if difficulty != "NULL" else None, "online": int(online)})
    return rows


def boss_guid_for_capture(raid, values, snapshot):
    """Discover once on the encounter map; never scan the hub or each actor."""
    import windows_lab as lab
    leader = raid.actors[0]["Char"]
    if ((values.get(leader) or {}).get("position") or {}).get("map") != 533:
        snapshot["boss_observation"] = {"source": "leader_outside_encounter_map", "guid": None}
        return None

    def observe(code, query):
        try:
            return raid.lua(leader, code)
        except RuntimeError as error:
            if "context deadline exceeded" not in str(error):
                raise
            snapshot.setdefault("observation_retries", []).append({"character": leader,
                "query": query, "reason": "script_context_timeout", "attempts": 2, "first_error": str(error)})
            return raid.lua(leader, code)  # Only this static observation is retried.

    def identity(boss):
        guid = boss.get("guid") if isinstance(boss, dict) and boss.get("entry") == 15956 else None
        return guid if isinstance(guid, str) and re.fullmatch(r"[0-9]{1,20}", guid) and 0 < int(guid) < 2**64 else None

    cached = lab.read_json(raid.path / "state.json").get("boss_guid")
    # Validate the cache value before using it as a native identity. A stale
    # valid GUID is checked against the observed creature entry, then rediscovered.
    if isinstance(cached, str) and re.fullmatch(r"[0-9]{1,20}", cached) and 0 < int(cached) < 2**64:
        guid = identity(observe("return units.get(" + json.dumps(cached) + ")", "cached_boss"))
        if guid:
            snapshot["boss_observation"] = {"source": "scenario_state_cache", "guid": guid}
            return guid
    boss = observe("for _,u in ipairs(units.nearby(120)) do if u.entry==15956 then return {guid=u.guid,entry=u.entry} end end", "discover_boss")
    guid = identity(boss)
    snapshot["boss_observation"] = {"source": "leader_discovery" if guid else "not_observed", "guid": guid}
    return guid


def capture_raid(raid):
    """Observe an existing Raid object; never take ownership or alter its tasks."""
    import windows_lab as lab
    started = time.time()
    previous_deadline = raid.io_deadline
    raid.io_deadline = min(previous_deadline or float("inf"), time.monotonic() + 45)
    snapshot = {"schema_version": 1, "instance": raid.name, "actors": {}, "observation_errors": [],
                "rpc_port": raid.port, "mysql_port": raid.ports["mysql"], "capture_started_wall_ms": int(started * 1000)}
    def loadout(actor):
        required = {**REQUIRED_SPELLS.get(actor["Spec"], {}), **OPTIONAL_SPELLS.get(actor["Spec"], {})}
        checks = []
        for name, spell_id in required.items():
            literal = json.dumps(name)
            checks.append(f"do local s=spells.find({literal}); cap[{literal}]={{required_id={spell_id},known=spells.known({spell_id}),best=s and {{id=s.id,name=s.name,rank=s.rank}}}} end")
        code = ("local cap={} " + " ".join(checks) +
                "; return {guid=me.guid(),now_ms=now(),level=me.level(),class=me.class(),alive=me.alive(),combat=me.in_combat(),"
                "health=me.health(),power=me.power(),position=me.position(),talents=talents.list(),stats=me.stats(),"
                "items=items.list(),tasks=task.list(),capabilities=cap,pet_info=pet.info()}")
        return raid.lua(actor["Char"], code)
    try:
        before = lab.read_json(raid.directory / "processes.json")
        with raid.actor_workers():
            values, errors = raid.collect(loadout, "readiness_loadout")
            snapshot["actors"].update(values)
            snapshot["observation_errors"].extend(errors)
            try:
                guid = boss_guid_for_capture(raid, values, snapshot)
            except Exception as error:
                guid = None
                snapshot["observation_errors"].append({"stage": "readiness_boss_identity", "error_type": type(error).__name__, "error": str(error)})
            context_code = ("local visible={} for _,u in ipairs(units.players(120)) do visible[#visible+1]=u.guid end; "
                            "local u=" + ("units.get(" + json.dumps(guid) + ")" if guid else "nil") + "; "
                            "local boss=nil if u and u.entry==15956 then "
                            "boss={guid=u.guid,entry=u.entry,alive=u.alive,in_combat=u.in_combat,health=u.health,max_health=u.max_health} end; "
                            "return {guid=me.guid(),group=group.info(),visible_players=visible,boss=boss}")
            contexts, errors = raid.collect(lambda actor: raid.lua(actor["Char"], context_code), "readiness_group")
            snapshot["observation_errors"].extend(errors)
        for name, value in contexts.items():
            state = snapshot["actors"].setdefault(name, {})
            if state.get("guid") != value.get("guid"):
                snapshot["observation_errors"].append({"character": name, "stage": "identity", "error": "Character GUID changed between samples"})
            state.update(value, realm=raid.name)
        try:
            snapshot["group_database"] = group_database(raid)
        except Exception as error:
            snapshot["observation_errors"].append({"stage": "group_database", "error_type": type(error).__name__, "error": str(error)})
        after = lab.read_json(raid.directory / "processes.json")
        for service in ("mysql", "scenario-raid"):
            identity = {key: before[service].get(key) for key in ("pid", "exe", "created")}
            snapshot.setdefault("processes", {})[service] = identity
            if identity != {key: after[service].get(key) for key in identity}:
                snapshot["observation_errors"].append({"stage": "identity", "error": service + " changed during capture"})
    finally:
        snapshot["capture_finished_wall_ms"] = int(time.time() * 1000)
        raid.io_deadline = previous_deadline
    return snapshot


def capture(instance):
    from raid_concurrency import Raid
    raid = Raid(instance)
    return raid.plan, capture_raid(raid)


def check_raid(raid, policies=None, *, require_battle_resurrection=False, min_tank_defense_rating=None,
               min_item_durability_fraction=1.0):
    """Return (structured audit, raw snapshot) for an existing idle owned roster."""
    minimum = validate_tank_defense_rating_floor(min_tank_defense_rating)
    durability_minimum = validate_item_durability_fraction(min_item_durability_fraction)
    snapshot = capture_raid(raid)
    return audit(raid.plan, snapshot, policies or read(ROOT / "scripts/raid_builds.json"),
                 require_battle_resurrection=require_battle_resurrection, min_tank_defense_rating=minimum,
                 min_item_durability_fraction=durability_minimum), snapshot


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepared", type=Path, help="saved prepared.json or readiness snapshot; requires --plan")
    mode.add_argument("--instance", help="read existing native clients on this exact realm; never starts clients")
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--builds", type=Path, default=ROOT / "scripts/raid_builds.json")
    parser.add_argument("--output", type=Path, help="save audit plus its plan/build/snapshot inputs alongside it")
    parser.add_argument("--require-battle-resurrection", action="store_true", help="require at least one observed Rebirth 48477 plus Flintweed Seed 44614")
    parser.add_argument("--min-tank-defense-rating", type=parse_tank_defense_rating_floor,
                        help="opt-in raw rating planning floor (1..4294967295); conditional model, crit protection unverified")
    parser.add_argument("--min-item-durability-fraction", type=parse_item_durability_fraction, default=1.0,
                        help="minimum current/max durability fraction (0 < fraction <= 1, default 1); broken and unknown items still fail")
    args = parser.parse_args(argv)
    if bool(args.prepared) != bool(args.plan):
        parser.error("--prepared and --plan must be supplied together; --instance uses its own saved plan")
    try:
        policies = read(args.builds)
        if args.prepared:
            plan, snapshot = read(args.plan), read(args.prepared)
        else:
            plan, snapshot = capture(args.instance)
        report = audit(plan, snapshot, policies, require_battle_resurrection=args.require_battle_resurrection,
                       min_tank_defense_rating=args.min_tank_defense_rating,
                       min_item_durability_fraction=args.min_item_durability_fraction)
        report["source"] = {"kind": "saved_snapshot" if args.prepared else "live_read_only_rpc",
                            "recorded_at": datetime.now(timezone.utc).isoformat(),
                            "instance": snapshot.get("instance"), "plan_sha256": digest(plan),
                            "snapshot_sha256": digest(snapshot), "builds_sha256": digest(policies)}
        report["observation_errors"] = snapshot.get("observation_errors", []) if "actors" in snapshot else []
        if report["observation_errors"]:
            report["passed"] = False
        if args.output:
            import windows_lab as lab
            paths = [args.output, *(args.output.with_name(args.output.stem + "." + s + ".json") for s in ("snapshot", "plan", "builds"))]
            inputs = {path.resolve() for path in (args.prepared, args.plan, args.builds) if path is not None}
            if any(path.resolve() in inputs for path in paths):
                raise ValueError("Audit outputs must not overwrite their inputs")
            for suffix, value in (("snapshot", snapshot), ("plan", plan), ("builds", policies)):
                path = args.output.with_name(args.output.stem + "." + suffix + ".json")
                lab.write_json(path, value)
                report["source"][suffix + "_path"] = str(path.resolve())
            lab.write_json(args.output, report)
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0 if report["passed"] else 1
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        print(json.dumps({"passed": False, "error_type": type(error).__name__, "error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
