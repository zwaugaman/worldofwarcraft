"""Phase completion is an event, rather than the latest idle observation."""
from pathlib import Path
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime

def phase_completion_cases(path=None):
    phase=Path(path or ROOT/'scripts/anubrekhan_phases.lua').read_text()
    prefix='local p=(function()\n'+phase+'\nend)();local s={}\n'
    first='''
p.locust(s,1000,true,false,false,1000,true)
p.locust(s,4000,false,true,false,nil,true)
p.locust(s,21000,false,false,false,nil,true)
p.locust(s,22000,false,false,false,nil,true)
assert(s.complete and s.ended_ms==22000)
'''
    return [
      {'name':'IdleObservationsCannotExtendCompletion','source':prefix+first+'''
for at=23000,60000,1000 do p.locust(s,at,false,false,false,nil,true) end
assert(s.ended_ms==22000 and s.cycles==1 and not s.active)
assert(60000-s.ended_ms>6000)
''','check':''},
      {'name':'NextNativeCycleClearsPriorCompletion','source':prefix+first+'''
p.locust(s,91000,true,false,false,91000,true)
assert(not s.complete and s.ended_ms==nil and s.cycles==2)
p.locust(s,94000,false,true,false,nil,true)
p.locust(s,111000,false,false,false,nil,true)
p.locust(s,112000,false,false,false,nil,true)
assert(s.complete and s.ended_ms==112000)
''','check':''},
      {'name':'LateExposureKeepsObservedProtectionWithoutMovingEnd','source':prefix+first+'''
assert(p.locust(s,26000,false,false,true,nil,true))
p.locust(s,30000,false,false,false,nil,true)
assert(not s.active and s.ended_ms==22000 and s.cycles==1)
''','check':''}]

class PhaseCompletionTests(unittest.TestCase):
    def test_actual_phase_source(self):
        for case in phase_completion_cases():
            with self.subTest(case=case['name']):LuaRuntime().execute(case['source'])

if __name__=='__main__':unittest.main()
