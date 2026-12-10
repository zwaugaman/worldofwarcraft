"""Focus survives loss of threat; only observed/native death releases it."""
import json
import math


def prison_combat_scope(record,prison_phase,quiet,position):
    if quiet:
        record['combat_anchor']=None;record['conservative_encounter']=False
    elif prison_phase or record.get('conservative_encounter'):
        record['conservative_encounter']=True
        if not record.get('combat_anchor'):record['combat_anchor']=dict(position)
    return bool(prison_phase or record.get('conservative_encounter')),record.get('combat_anchor')


def anchored_melee_focus(current, observed, engaged, anchor, leash=15):
    """Choose only the declared pull or an already engaged enemy inside its area."""
    if not anchor:return None
    units={**observed,**engaged}
    allowed={g:u for g,u in units.items() if (g in engaged or g==current) and u.get('alive') and u.get('attackable') is not False and all(k in u for k in ('x','y','z')) and math.dist([u[k] for k in ('x','y','z')],[anchor[k] for k in ('x','y','z')])<=leash}
    if current in allowed:return current
    return min(allowed,key=lambda g:(caster_priority(allowed[g]),allowed[g].get('health',99999),allowed[g].get('distance',999))) if allowed else None


def caster_priority(unit):
    name=unit.get("name", "").lower()
    return 0 if unit.get("casting") or any(n in name for n in ("necromancer","geomancer","cultist","shadowcaster","witch doctor","shadowhunter","blood drinker","shadowpriest")) else 1


def choose_focus(current, observed, engaged, seen_engaged, killed=()):
    units = {**observed, **engaged}
    # A normal instance reset can reuse a creature GUID. A fresh living
    # observation takes precedence over a kill from the previous instance.
    killed = set(killed) - {g for g, u in units.items() if u.get("alive") and u.get("health", 1) > 0}
    unit = units.get(current)
    if current in killed or (unit is not None and (not unit.get("alive") or unit.get("health") == 0 or unit.get("attackable") is False or (unit.get("reachable") is False and unit.get("in_sight") is False))):
        current, unit = None, None
    def urgent(u):
        return bool(u.get("fleeing") or u.get("health", 99999) / max(1,u.get("max_health",1)) <= .20)
    runners = [u for g, u in units.items() if g in seen_engaged and g not in killed and u.get("alive") and urgent(u)]
    # A runner is urgent, and remains locked even when it drops its target/threat entry.
    if runners and not (unit and urgent(unit)):
        runner = min(runners, key=lambda u: (u.get("health", 99999), u.get("distance", 999)))
        return runner["guid"]
    if current:
        return current
    engaged={g:u for g,u in engaged.items() if u.get("alive") and u.get("attackable") is not False and not (u.get("reachable") is False and u.get("in_sight") is False)}
    if engaged:
        return min(engaged.values(), key=lambda u: (caster_priority(u), u.get("health", 99999) / max(1, u.get("max_health", 1)), u.get("health", 99999)))["guid"]
    return None


class NativeKills:
    def __init__(self, directory, since_ms, boss_names):
        self.directory, self.since_ms, self.boss_names = directory, since_ms, boss_names
        self.offsets, self.guids, self.bosses = {}, set(), {}

    def poll(self):
        for path in self.directory.glob("*.events.jsonl"):
            with path.open("rb") as stream:
                stream.seek(self.offsets.get(str(path), 0))
                while True:
                    start = stream.tell()
                    line = stream.readline()
                    if not line or not line.endswith(b"\n"):
                        self.offsets[str(path)] = start
                        break
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if not isinstance(event, dict) or event.get("type") not in ("kill", "party_kill"):
                        continue
                    at = event.get("t")
                    data = event.get("data")
                    if not isinstance(at, (int, float)) or at < self.since_ms or not isinstance(data, dict):
                        continue
                    victim = data.get("victim")
                    if not isinstance(victim, dict):
                        continue
                    if victim.get("guid") is not None:
                        self.guids.add(str(victim["guid"]))
                    entry = victim.get("entry")
                    if entry in self.boss_names:
                        self.bosses.setdefault(entry, {"name": self.boss_names[entry], "file": str(path), "event": event})
        return self.bosses
