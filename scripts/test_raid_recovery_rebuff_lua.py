"""Offline Lua5.1 recovery-buff policy checks; no SDK or game is started."""
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"var/local/tools/raid-lua-check"))
from lupa.lua51 import LuaRuntime


def recovery_cases():
    path=os.environ.get("LEEROY_RECOVERY_LUA_SOURCE")
    if path:
        helper=Path(path).read_text()
    else:
        source=(ROOT/"scripts/anubrekhan_tactics.lua").read_text()
        helper=source.split("-- BEGIN owned recovery rebuff",1)[1].split("-- END owned recovery rebuff",1)[0]
    base=(ROOT/"scripts/raidpolicy/fixtures/recovery_rebuff_base.lua").read_text()
    rows=json.loads((ROOT/"scripts/raidpolicy/fixtures/recovery_rebuff.json").read_text())
    wrapper="\nfunction recovery_tick() return recovery_rebuff(swarm,own_hp) end\n"
    return helper,[{**r,"source":base+"\n"+helper+wrapper+r["setup"]+"\n"+r["run"]+"\n"+r["check"]} for r in rows]


class RecoveryLuaPolicyTests(unittest.TestCase):
    def test_saved_policy_cases(self):
        helper,cases=recovery_cases()
        for row in cases:
            with self.subTest(case=row["name"]):
                LuaRuntime().execute(row["source"])


if __name__=="__main__":unittest.main()
