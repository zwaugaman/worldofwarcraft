"""Read-only native observation of focus and kills for fleeing enemies."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import manage
from focus import NativeKills

p = manage.ROOT / "var/local/instances" / manage.INSTANCE / "scenarios/deadmines"
start = time.monotonic()
samples = []
seen = set()
last = None
while time.monotonic() - start < 75:
    try:
        actors = json.loads((p / "chat-live.json").read_text(encoding="utf-8"))
        report = json.loads((p / "chat-run.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        time.sleep(.2)
        continue
    tank = actors["Gilwin"]
    if tank["now_ms"] != last:
        last = tank["now_ms"]
        runners = [{k: u.get(k) for k in ("guid", "name", "health", "max_health", "distance", "fleeing")}
                   for u in tank["nearby"] if u.get("alive") and u.get("fleeing")]
        if runners:
            seen.update(u["guid"] for u in runners)
            samples.append({"game_ms": last, "runners": runners, "coordinator_focus": report["observations"][-1]["target"],
                            "driver_targets": {n: a.get("driver", {}).get("target") for n, a in actors.items() if n != "Havelock"}})
    time.sleep(.2)
ledger = NativeKills(p / "events", report["started_wall_ms"], {})
ledger.poll()
result = {"observed_at": datetime.now(timezone.utc).isoformat(), "real_seconds": time.monotonic() - start,
          "samples": samples, "observed_runner_guids": sorted(seen), "native_kill_confirmed": sorted(seen & ledger.guids),
          "unconfirmed": sorted(seen - ledger.guids)}
dest = p / ("runner-audit-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + ".json")
dest.write_text(json.dumps(result, indent=2), encoding="utf-8")
print(json.dumps({"observed_runners": len(seen), "native_kills": len(seen & ledger.guids), "unconfirmed": len(seen - ledger.guids), "path": str(dest)}))
