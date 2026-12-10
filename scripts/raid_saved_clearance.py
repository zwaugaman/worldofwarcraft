"""Read-only saved entrance-clearance proof for the normal Anub'Rekhan fixture.

This verifies persisted respawn state after reconnect. It never kills, moves,
restores or starts actors, and does not replace the separate readiness gate.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import re
import time


MAP = 533
DIFFICULTY = 0
SPAWNS = {127838: 15974, 127855: 15975, 127856: 15975, 127869: 15976}
ENTRIES = frozenset(SPAWNS.values())
CENTER = (3218.37, -3476.17, 287.077)
ENTRANCE_RADIUS = 45
SCAN_RADIUS = 140
OBSERVATION_SECONDS = 45
ACTOR_QUERY = ("return {guid=me.guid(),alive=me.alive(),combat=me.in_combat(),"
               "position=me.position(),now_ms=now()}")
SCAN_QUERY = ("local units=units.scan(140); local result={guid=me.guid(),alive=me.alive(),combat=me.in_combat(),"
              "position=me.position(),units=units}; result.now_ms=now(); return result")
CORE_CONTRACT = {
    "file": "server/azerothcore/src/server/game/Entities/Creature/Creature.cpp",
    "function": "Creature::LoadCreatureFromDB", "lines": [1755, 1758],
    "meaning": "A recorded creature respawn time loads the spawn as DeathState::Dead; this check requires the time still beyond the observed game-clock horizon.",
}


def _number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value < 2**64


def _guid(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value) is not None and 0 < int(value) < 2**64


def _position(value):
    return isinstance(value, dict) and all(_number(value.get(k)) for k in ("x", "y", "z"))


def _minimum(value):
    if not _number(value) or value < 0:
        raise ValueError("minimum_remaining_seconds must be a finite nonnegative number, not bool")
    return value


def _bound_instance(names, actors, rows):
    if not isinstance(rows, list) or len(rows) != 10 or any(not isinstance(r, dict) for r in rows):
        return None
    if any(not isinstance(r.get("name"), str) for r in rows) or {r["name"] for r in rows} != set(names):
        return None
    instances = set()
    for row in rows:
        native = actors.get(row.get("name")) or {}
        instance = row.get("character_instance")
        if (not isinstance(native, dict) or not _guid(row.get("guid")) or row["guid"] != native.get("guid") or
                not _integer(row.get("character_map")) or row["character_map"] != MAP or
                not _integer(row.get("online")) or row["online"] != 1 or
                not _integer(instance, 1) or row.get("bound_instance") != instance or
                not _integer(row.get("bound_instance"), 1) or not _integer(row.get("instance_map")) or
                row["instance_map"] != MAP or not _integer(row.get("difficulty")) or row["difficulty"] != DIFFICULTY):
            return None
        instances.add(instance)
    return instances.pop() if len(instances) == 1 else None


def audit_saved_clearance(snapshot, minimum_remaining_seconds=0):
    """Pure replay of a capture; saved evidence never establishes current state."""
    minimum = _minimum(minimum_remaining_seconds)
    if not isinstance(snapshot, dict):
        raise ValueError("Saved-clearance observations must be a JSON object")
    errors = []

    def fail(area, code, message, **details):
        errors.append(dict(area=area, code=code, message=message, **details))

    realm, names = snapshot.get("realm"), snapshot.get("names")
    actors = snapshot.get("native_actors")
    if not isinstance(actors, dict):
        actors = {}
    roster_valid = (isinstance(realm, str) and bool(realm) and isinstance(names, list) and len(names) == 10 and
                    all(isinstance(n, str) and re.fullmatch(r"[A-Za-z]{2,12}", n) for n in names) and
                    len(set(names)) == 10)
    if not roster_valid:
        fail("actors", "roster_unknown", "A realm-qualified ten-character roster is required.")
        names = []
    if set(actors) != set(names):
        fail("actors", "actor_set", "All and only the ten roster actors must be observed.")
    clocks, guids = [], []
    for name in names:
        actor = actors.get(name)
        if not isinstance(actor, dict):
            fail("actors", "actor_unknown", "Native character state is missing.", character=name)
            continue
        if (not _guid(actor.get("guid")) or actor.get("realm", realm) != realm or
                actor.get("alive") is not True or actor.get("combat") is not False or
                not _position(actor.get("position")) or actor["position"].get("map") != MAP):
            fail("actors", "actor_state", "Character GUID, realm, living out-of-combat state or map is unknown/mismatched.", character=name)
        guids.append(actor.get("guid"))
        if not _number(actor.get("now_ms")) or actor["now_ms"] <= 0:
            fail("clock", "actor_clock_unknown", "Native game milliseconds must be observed.", character=name)
        else:
            clocks.append(actor["now_ms"])
    if len(set(g for g in guids if isinstance(g, str))) != 10:
        fail("actors", "guid_identity", "Native GUIDs must be unique within this realm.")

    bound = _bound_instance(names, actors, snapshot.get("bindings")) if roster_valid else None
    if bound is None:
        fail("bindings", "binding_unknown_or_mismatched", "All ten native GUIDs must match online database characters in one bound normal map-533 instance.")

    scan = snapshot.get("scan")
    if not isinstance(scan, dict):
        scan = {}
    leader = names[0] if names else None
    leader_state = actors.get(leader) or {}
    if not isinstance(leader_state, dict):
        leader_state = {}
    position = scan.get("position")
    if (scan.get("actor") != leader or scan.get("realm", realm) != realm or scan.get("guid") != leader_state.get("guid") or
            not _guid(scan.get("guid")) or scan.get("alive") is not True or scan.get("combat") is not False or
            not _position(position) or position.get("map") != MAP):
        fail("scan", "scan_identity", "The scan must come from the same living idle map-533 leader.")
    elif math.dist([position[k] for k in ("x", "y", "z")], CENTER) + ENTRANCE_RADIUS > SCAN_RADIUS:
        fail("scan", "scan_coverage", "The bounded leader scan does not cover the entrance region.")
    anchor = scan.get("now_ms")
    if (not _number(anchor) or anchor <= 0 or len(clocks) != 10 or anchor < max(clocks, default=0)):
        fail("clock", "clock_stale_or_unknown", "A final scan game timestamp at or after all actor samples is required.")
        anchor = None
    game_seconds = anchor / 1000 if anchor is not None else None
    horizon = game_seconds + minimum if game_seconds is not None else None
    if horizon is not None and not _number(horizon):
        fail("clock", "horizon_invalid", "The requested game-clock horizon is not finite.")
        horizon = None

    rows = snapshot.get("spawns")
    if not isinstance(rows, list):
        rows = []
    valid_rows = [r for r in rows if isinstance(r, dict) and _integer(r.get("spawn_id"), 1)]
    if len(valid_rows) != 4 or {r["spawn_id"] for r in valid_rows} != set(SPAWNS) or len(rows) != 4:
        fail("spawns", "static_spawn_set", "Exactly the four known static entrance spawns must be present, once each.")
    spawn_results = []
    for row in valid_rows:
        spawn_id, respawn = row["spawn_id"], row.get("respawn_time")
        if (not _integer(row.get("entry"), 1) or row["entry"] != SPAWNS.get(spawn_id) or
                not _integer(row.get("map")) or row["map"] != MAP or not _position(row) or
                math.hypot(row.get("x", 0) - CENTER[0], row.get("y", 0) - CENTER[1]) >= ENTRANCE_RADIUS):
            fail("spawns", "static_spawn_identity", "Static spawn entry, map or entrance position is unknown/mismatched.", spawn_id=spawn_id)
        if (bound is None or not _integer(row.get("respawn_map")) or row["respawn_map"] != MAP or
                not _integer(row.get("respawn_instance"), 1) or row["respawn_instance"] != bound):
            fail("spawns", "respawn_binding", "Respawn row is missing or belongs to a different map/instance.", spawn_id=spawn_id)
        future = _integer(respawn, 1) and horizon is not None and respawn > horizon
        if not future:
            fail("spawns", "respawn_horizon", "A future respawn strictly beyond the selected game-clock horizon is required.", spawn_id=spawn_id)
        spawn_results.append({**row, "remaining_game_seconds": respawn - game_seconds if _integer(respawn, 1) and game_seconds is not None else None,
                              "beyond_horizon": future})

    units = scan.get("units")
    contradictions, health_unknown, health_zero = [], [], []
    if not isinstance(units, list):
        fail("scan", "scan_unknown", "A native creature scan result is required; a missing result is not an empty scan.")
        units = []
    for unit in units:
        if not isinstance(unit, dict):
            fail("scan", "unit_unknown", "Invalid native scan row.")
            continue
        if not _integer(unit.get("entry"), 1):
            fail("scan", "creature_entry_unknown", "Native scan creature entry is unknown.", guid=unit.get("guid"))
            continue
        if unit["entry"] not in ENTRIES:
            continue
        p = unit.get("position")
        if not _position(p):
            fail("scan", "creature_position_unknown", "An entrance-species creature cannot be scoped without its position.", guid=unit.get("guid"))
            continue
        if math.hypot(p["x"] - CENTER[0], p["y"] - CENTER[1]) >= ENTRANCE_RADIUS:
            continue
        if p.get("map", MAP) != MAP:
            fail("scan", "creature_map", "A scanned entrance creature reports a different map.", guid=unit.get("guid"))
        health = unit.get("health")
        identity = {"guid": unit.get("guid"), "entry": unit.get("entry"), "position": p, "health": health}
        if not _number(health) or health < 0:
            health_unknown.append(identity)
            fail("scan", "creature_health_unknown", "Missing/invalid creature health is unknown, never zero.", guid=unit.get("guid"))
        elif health > 0:
            contradictions.append(identity)
            fail("scan", "living_contradiction", "A positive-health entrance creature contradicts saved clearance.", guid=unit.get("guid"))
        else:
            health_zero.append(identity)

    if not isinstance(snapshot.get("observation_errors"), list) or snapshot["observation_errors"]:
        fail("observation", "capture_errors", "Read failures or changed process identity make the proof incomplete.")
    provenance = snapshot.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("realm") != realm:
        fail("observation", "provenance_realm", "Observation provenance must identify this same realm.")
    checks = {area + "_passed": not any(e["area"] == area for e in errors)
              for area in ("actors", "bindings", "clock", "spawns", "scan", "observation")}
    return {"schema_version": 1, "scope": "saved_entrance_respawn_continuation", "passed": all(checks.values()),
            **checks, "realm": realm, "bound_instance": bound, "errors": errors,
            "clock": {"source": "native now() game milliseconds; no wall-clock substitution", "anchor_ms": anchor,
                      "minimum_remaining_seconds": minimum, "horizon_game_seconds": horizon,
                      "comparison": "each respawn_time must be strictly greater than horizon_game_seconds"},
            "identities": [{"realm": realm, "guid": actors[n].get("guid") if isinstance(actors.get(n), dict) else None, "name": n} for n in names],
            "spawns": spawn_results, "scan": {"living_contradictions": contradictions, "health_unknown": health_unknown,
                                                "health_observed_zero": health_zero},
            "source": {"kind": "saved_snapshot", "provenance": snapshot.get("provenance", {}), "core_contract": CORE_CONTRACT},
            "limits": ["Separate sequential observations, not an atomic or permanent clearance guarantee.",
                       "This proves saved respawn state, not new kills or local kill-history continuity.",
                       "Use raid readiness separately for tasks, gear, health, group visibility and boss state.",
                       "Offline replay uses the recorded game clock and does not establish current readiness."]}


def _query(raid, sql, provenance):
    """Use the existing immutable realm port and its owned MySQL listener."""
    import windows_lab as lab
    if not sql.startswith("SELECT ") or ";" in sql:
        raise ValueError("Only the verifier's single read-only SELECT is allowed")
    record = lab.read_json(raid.directory / "processes.json")["mysql"]
    port = raid.ports["mysql"]
    if not lab.record_owned(record) or lab.listener_pid(port) != record["pid"]:
        raise RuntimeError("Owned realm database listener is unavailable")
    provenance.append({"mysql_port": port, "owner": {k: record.get(k) for k in ("pid", "exe", "created")}, "sql": sql})
    env = lab.environment()
    env["MYSQL_PWD"] = "password"
    command = [str(lab.MYSQL / "bin/mysql.exe"), "--no-defaults", "--host=127.0.0.1", "--protocol=tcp",
               f"--port={port}", "--connect-timeout=5", "--user=root", "--batch", "--raw", "--skip-column-names"]
    with lab.deadline_scope(raid.io_deadline):
        result = lab.run(command, input=sql, text=True, capture_output=True, env=env, timeout=lab.time_budget(10))
    return [line.split("\t") for line in result.stdout.splitlines()]


def _int_column(value):
    return int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,20}", value) else None


def _float_column(value):
    try:
        result = float(value)
        return result if _number(result) else None
    except (ValueError, TypeError):
        return None


def capture_saved_clearance(raid):
    """Read an existing roster only. No realm selection, actors or SQL writes."""
    import windows_lab as lab
    names = [a["Char"] for a in raid.actors]
    if len(names) != 10 or len(set(names)) != 10 or any(not re.fullmatch(r"[A-Za-z]{2,12}", n) for n in names):
        raise ValueError("Expected ten unique native character names")
    previous = raid.io_deadline
    raid.io_deadline = min(previous or float("inf"), time.monotonic() + OBSERVATION_SECONDS)
    snapshot = {"schema_version": 1, "realm": raid.name, "names": names, "native_actors": {}, "bindings": [], "spawns": [],
                "observation_errors": [], "provenance": {"realm": raid.name, "rpc_port": raid.port,
                "mysql_port": raid.ports["mysql"], "directory": str(raid.directory), "queries": [],
                "capture_started_wall_ms": int(time.time() * 1000), "checker_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}}

    def error(stage, exception):
        snapshot["observation_errors"].append({"stage": stage, "error_type": type(exception).__name__, "error": str(exception)})

    try:
        before = lab.read_json(raid.directory / "processes.json")
        services = ("mysql", "scenario-raid", "world")
        for service in services:
            if not lab.record_owned(before.get(service)):
                raise RuntimeError("Owned realm service is unavailable: " + service)
        with raid.actor_workers():
            values, errors = raid.collect(lambda a: raid.lua(a["Char"], ACTOR_QUERY), "saved_clearance_actors")
        snapshot["native_actors"].update(values)
        snapshot["observation_errors"].extend(errors)
        bind_sql = ("SELECT c.name,c.guid,c.map,c.instance_id,c.online,b.instance,i.map,i.difficulty FROM acore_characters.characters c "
                    "LEFT JOIN acore_characters.character_instance b ON b.guid=c.guid AND b.instance=c.instance_id "
                    "LEFT JOIN acore_characters.instance i ON i.id=b.instance WHERE c.name IN (" +
                    ",".join("'" + n + "'" for n in names) + ") ORDER BY c.name")
        try:
            rows = _query(raid, bind_sql, snapshot["provenance"]["queries"])
            for row in rows:
                if len(row) != 8:
                    raise ValueError("Invalid character-binding query row")
                snapshot["bindings"].append(dict(zip(("name", "guid", "character_map", "character_instance", "online", "bound_instance", "instance_map", "difficulty"),
                                                      row[:2] + [_int_column(v) for v in row[2:]])))
        except Exception as exception:
            error("bindings", exception)
        bound = _bound_instance(names, values, snapshot["bindings"])
        if bound is not None:
            spawn_sql = ("SELECT c.guid,c.id,c.map,c.x,c.y,c.z,r.mapId,r.instanceId,r.respawnTime FROM wowbench.creature_spawn c "
                         "LEFT JOIN acore_characters.creature_respawn r ON r.guid=c.guid AND r.mapId=c.map AND r.instanceId=" + str(bound) +
                         " WHERE c.guid IN (" + ",".join(str(s) for s in sorted(SPAWNS)) + ") ORDER BY c.guid")
            try:
                rows = _query(raid, spawn_sql, snapshot["provenance"]["queries"])
                for row in rows:
                    if len(row) != 9:
                        raise ValueError("Invalid static-spawn/respawn query row")
                    snapshot["spawns"].append(dict(zip(("spawn_id", "entry", "map", "x", "y", "z", "respawn_map", "respawn_instance", "respawn_time"),
                                                        [_int_column(v) for v in row[:3]] + [_float_column(v) for v in row[3:6]] + [_int_column(v) for v in row[6:]])))
            except Exception as exception:
                error("spawns", exception)
        try:
            scan = raid.lua(names[0], SCAN_QUERY)
            snapshot["scan"] = {**scan, "actor": names[0]} if isinstance(scan, dict) else None
        except Exception as exception:
            error("scan", exception)
        after = lab.read_json(raid.directory / "processes.json")
        for service in services:
            identity = {k: before[service].get(k) for k in ("pid", "exe", "created")}
            snapshot["provenance"].setdefault("processes", {})[service] = identity
            if not lab.record_owned(after.get(service)) or identity != {k: (after.get(service) or {}).get(k) for k in identity}:
                error("identity", RuntimeError(service + " changed during capture"))
    except Exception as exception:
        error("capture", exception)
    finally:
        snapshot["provenance"]["capture_finished_wall_ms"] = int(time.time() * 1000)
        raid.io_deadline = previous
    return snapshot


def verify_saved_clearance(raid, minimum_remaining_seconds=0):
    """Return structured checks with replayable observations for an owned roster."""
    minimum = _minimum(minimum_remaining_seconds)
    snapshot = capture_saved_clearance(raid)
    report = audit_saved_clearance(snapshot, minimum)
    report["source"]["kind"] = "live_read_only"
    report["source"]["recorded_at"] = datetime.now(timezone.utc).isoformat()
    report["observations"] = snapshot
    return report
