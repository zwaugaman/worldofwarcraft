"""Replace this chat's quiet drivers; retain native progress and old evidence."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import manage


def main():
    manage.lab.select_instance(manage.INSTANCE)
    sdk = manage.base.verified_sdk(manage.ROOT / "var/local/compatibility/unit-observation/candidate/azsdk.exe",
        "13782b3fbf7c5783bcae9610d3e3869d523b35861b241d4596e2c06d0db870bc")
    d = manage.Dungeon(sdk_binary=sdk)
    record = manage.owner_state(d)
    owner = record["owner"]
    guard = 'if razorfen_owner~=' + manage.literal(owner) + ' then error("ownership changed") end;'
    def settled():
        values = d.each(lambda n: d.lua(n, guard +
            'return me.alive() and not me.in_combat() and not me.casting() and not me.moving() and me.movement().state=="free" and #units.threats()==0'))
        return all(values.values())
    d.wait(settled, 40, "quiet native casting and movement before driver update")
    source = (HERE / "party.lua").read_text()
    support = (HERE / "interrupts.lua").read_text()
    receipt = {"at": datetime.now(timezone.utc).isoformat(), "owner": owner,
               "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
               "verification": "cast-baseline-result.json and cast-regression-result.json",
               "scope": "native driver update between pulls; no gear, health, quest, kill or position reset",
               "characters": {}}
    for a in d.agents:
        code = guard + 'if me.in_combat() or me.casting() or me.moving() or #units.threats()>0 then error("actor became busy") end;'
        code += 'task.stop("razorfen_driver");task.stop("chat_interrupts");rfd_previous_driver=razorfen_state;razorfen_config.resume=true;'
        code += source
        if a["Class"] in ("warrior", "rogue", "mage"):
            code += support
        code += ';return {owner=razorfen_owner,now_ms=now(),tasks=task.list()}'
        receipt["characters"][a["Char"]] = d.lua(a["Char"], code)
        manage.lab.write_json(HERE / "recovery-fix-adoption.json", receipt)
    record.setdefault("controller_adoptions", []).append(receipt)
    manage.lab.write_json(d.directory / "chat-run.json", record)
    (d.directory / "chat-control.json").unlink()
    print(json.dumps({"adopted": list(receipt["characters"]), "source_sha256": receipt["source_sha256"]}))


if __name__ == "__main__":
    main()
