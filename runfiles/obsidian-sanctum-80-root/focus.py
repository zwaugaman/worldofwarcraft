"""Focus survives loss of threat; only observed/native death releases it."""
import json


def caster_priority(unit):
    name=unit.get("name", "").lower()
    return 0 if unit.get("entry")==30681 or unit.get("casting") or any(n in name for n in ("necromancer","geomancer","cultist","shadowcaster","blaze mistress")) else 1


def choose_focus(current, observed, engaged, seen_engaged, killed=()):
    killed = set(killed)
    units = {**observed, **engaged}
    unit = units.get(current)
    if current in killed or (unit is not None and (not unit.get("alive") or unit.get("health") == 0)):
        current, unit = None, None
    def urgent(u):
        return bool(u.get("fleeing") or u.get("health", 99999) / max(1,u.get("max_health",1)) <= .20)
    runners = [u for g, u in units.items() if g in seen_engaged and g not in killed and u.get("alive") and urgent(u)]
    # A runner is urgent, and remains locked even when it drops its target/threat entry.
    if runners and not (unit and urgent(unit)):
        runner = min(runners, key=lambda u: (u.get("health", 99999), u.get("distance", 999)))
        return runner["guid"]
    dangerous=[u for u in engaged.values() if u.get("entry")==30681 and u.get("alive")]
    if dangerous and not (unit and urgent(unit)) and (not unit or unit.get("entry")!=30681):
        return min(dangerous,key=lambda u:u.get("health",999999))["guid"]
    # The main tank keeps the dragon through its separate boss assignment.
    # Finish engaged trash first instead of leaving its stuns/damage active
    # for the entire dragon fight.
    if unit and unit.get('entry') in (30449,30452,30451,28860) and not urgent(unit):
        adds=[u for u in engaged.values() if u.get('alive') and u.get('entry') not in (30449,30452,30451,28860,30616,30648,30641,31103)]
        if adds:return min(adds,key=lambda u:(caster_priority(u),u.get('health',999999)))['guid']
    if current:
        return current
    if engaged:
        return min(engaged.values(), key=lambda u: (caster_priority(u), u.get("health", 99999) / max(1, u.get("max_health", 1)), u.get("health", 99999)))["guid"]
    return None


def next_pull(observed, boss_entry, lead_z):
    """Clear visible same-floor trash before closing into dragon aggro range."""
    valid=[u for u in observed.values() if u.get('alive') and u.get('attackable') and u.get('reaction')=='hostile' and
           u.get('entry') not in (30616,30648,30641,31103) and
           (u.get('entry') not in (30449,30452,30451,28860) or u.get('entry')==boss_entry) and
           u.get('in_sight') is True and u.get('reachable') is True and abs(u['z']-lead_z)<8]
    trash=[u for u in valid if u.get('entry') not in (30449,30452,30451,28860) and
           u.get('distance',999)<(45 if u.get('entry')==30453 else 23)]
    if trash:
        unit=min(trash,key=lambda u:(caster_priority(u),u.get('path_distance',u['distance'])))
        return (unit['guid'],None) if unit['distance']<=(30 if unit.get('entry')==30453 else 23) else (None,{k:unit[k] for k in ('x','y','z')})
    bosses=[u for u in valid if u.get('entry')==boss_entry and u.get('distance',999)<23]
    return (min(bosses,key=lambda u:u['distance'])['guid'],None) if bosses else (None,None)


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
                    if b'"kill"' not in line and b'"party_kill"' not in line and b'\\u' not in line:
                        continue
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
