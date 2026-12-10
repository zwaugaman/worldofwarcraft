import unittest,sys
from pathlib import Path
from raid_postkill import CORPSE_LUA,native_corpse_proof
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime

def corpse_cases():
    base='''local corpse={guid="123",entry=16060,position={x=10,y=20,z=267},dynamic_flags=13};local proof={guid="123",entry=16060,source="recorded_native_party_kill"};local inspect=(function()\n'''+CORPSE_LUA+'\nend)()\n'
    cases=[]
    for name,setup,check in [
        ('native_kill_and_lootable_missing_health','','assert(ok and evidence.kind=="recorded_native_death_and_current_lootable_flag" and evidence.health_observed==false and corpse.health==nil)'),
        ('positive_health_rejects_old_kill','corpse.health=100','assert(not ok)'),
        ('missing_native_proof_keeps_health_unknown','proof=nil','assert(not ok)'),
        ('wrong_native_guid','proof.guid="124"','assert(not ok)'),
        ('wrong_native_entry','proof.entry=15954','assert(not ok)'),
        ('wrong_native_source','proof.source="health_guess"','assert(not ok)'),
        ('not_lootable','corpse.dynamic_flags=12','assert(not ok)'),
        ('unknown_flags','corpse.dynamic_flags=nil','assert(not ok)'),
        ('malformed_flags','corpse.dynamic_flags=true','assert(not ok)'),
        ('unknown_position','corpse.position=nil','assert(not ok)'),
        ('nonfinite_position','corpse.position.x=0/0','assert(not ok)'),
        ('wrong_observed_guid','corpse.guid="124"','assert(not ok)'),
        ('observed_zero_needs_no_ledger','corpse.health=0;proof=nil;corpse.dynamic_flags=nil','assert(ok and evidence.kind=="observed_zero_health")'),
    ]:
        cases.append({'name':name,'source':base+setup+'\nlocal ok,evidence=inspect(corpse,"123",proof);'+check})
    return cases

class CorpseTests(unittest.TestCase):
    def test_actual_lua_predicate(self):
        for row in corpse_cases():
            with self.subTest(row['name']):LuaRuntime().execute(row['source'])
    def test_native_evidence_identity_validation(self):
        event={'type':'party_kill','t':1000,'data':{'victim':{'guid':'123','entry':16060}}}
        self.assertEqual(native_corpse_proof({'file':'actor.events.jsonl','event':event},'123')['source'],'recorded_native_party_kill')
        for change in ({'type':'damage'},{'t':True},{'t':float('nan')},{'data':[]},{'data':{'victim':{'guid':'124','entry':16060}}}):
            with self.subTest(change),self.assertRaises(ValueError):native_corpse_proof({'event':{**event,**change}},'123')
        self.assertIsNone(native_corpse_proof(None,'123'))

if __name__=='__main__':unittest.main()
