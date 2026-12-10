import unittest
from pathlib import Path
import sys
from raid_clearance import targets_from_scan,clearance_source

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime


def clearance_startup_cases(controller_source=None):
    source=controller_source or clearance_source((ROOT/'scripts/anubrekhan_tactics.lua').read_text())
    start='    local boss=clearance_boss()'
    body=start+source.split(start,1)[1].split('    if c.main then',1)[0]
    rows=[]
    for complete,expected in [(True,0),(False,1)]:
        code='''
local s={};local startup_calls=0
function now() return 1000 end
function clearance_boss() s.clearance={complete=COMPLETE};return nil end
local function startup()
BODY
 startup_calls=startup_calls+1
end
startup()
assert(startup_calls==EXPECTED)
'''.replace('COMPLETE',str(complete).lower()).replace('BODY',body).replace('EXPECTED',str(expected))
        if complete:code+='assert(s.done==true and s.reason=="clearance_complete")'
        rows.append({'name':'AlreadyClearedSkipsTankStartup' if complete else 'UnclearedEntranceStillEntersStartup','source':code,'check':''})
    return rows


class ClearanceSelectionTests(unittest.TestCase):
    def test_actual_overlay_stops_before_tank_startup_when_already_complete(self):
        for case in clearance_startup_cases():
            with self.subTest(case=case['name']):LuaRuntime().execute(case['source'])
    def fixture(self):
        units=[{"entry":entry,"guid":str(entry),"health":100,"max_health":100,"distance":50,
                 "position":{"x":3194,"y":-3476,"z":287}} for entry in (15974,15975,15976)]
        units.append({**units[1],"guid":"second_spinner","position":{"x":3176.469,"y":-3478.354,"z":287}})
        return units

    def test_only_the_complete_observed_entrance_pack_is_selected(self):
        units=self.fixture()
        units.append({"entry":15956,"health":2231200})
        selected=targets_from_scan(units)
        self.assertEqual(selected[0]["entry"],15976)
        self.assertEqual({u["entry"] for u in selected},{15974,15975,15976})
        self.assertEqual(len(selected),4)

    def test_missing_second_spinner_cannot_count_as_complete_pack(self):
        with self.assertRaises(RuntimeError):targets_from_scan(self.fixture()[:3])

    def test_other_wing_creature_cannot_replace_the_missing_spinner(self):
        units=self.fixture();units[-1]['position']={'x':3213.8,'y':-3573.76,'z':287}
        with self.assertRaises(RuntimeError):targets_from_scan(units)

    def test_missing_dead_or_unobserved_creatures_never_count_as_cleared(self):
        for field,value in (("health",None),("max_health",None),("position",None),("health",0)):
            with self.subTest(field=field,value=value):
                units=self.fixture();units[0][field]=value
                with self.assertRaises(RuntimeError):targets_from_scan(units)
        with self.assertRaises(RuntimeError):targets_from_scan(None)

    def test_matching_native_kill_can_explain_omitted_zero_corpse_health(self):
        units=self.fixture();units[0].pop("health")
        proof={"15974":{"event":{"type":"party_kill","data":{"victim":{"guid":"15974","entry":15974}}}}}
        self.assertEqual(len(targets_from_scan(units,proof)),4)
        proof["15974"]["event"]["data"]["victim"]["guid"]="different"
        with self.assertRaises(RuntimeError):targets_from_scan(units,proof)

    def test_destroyed_corpse_requires_exact_prior_target_and_native_kill(self):
        units=self.fixture()[1:]
        proof={"15974":{"event":{"type":"party_kill","data":{"victim":{"guid":"15974","entry":15974}}}}}
        with self.assertRaises(RuntimeError):targets_from_scan(units,proof)
        self.assertEqual(len(targets_from_scan(units,proof,["15974"])),4)


if __name__=="__main__":unittest.main()
