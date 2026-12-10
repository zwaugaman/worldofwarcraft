from pathlib import Path
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime
MODULE=(ROOT/'scripts/raid_observation.lua').read_text()
BASE='''local config={owner="owner",roles={friend="Healer"},roster_frames={}}
local current={map=533,x=100,y=0,z=259}
function now() return 5000 end
me={guid=function() return "self" end,position=function() return current end,
 health=function() return {current=90,max=100} end,alive=function() return true end}
units={observe=function(id) if id=="unknown" then return nil end
 return {guid=id,position={x=105,y=0,z=259},health=100,max_health=100,distance=999} end}
'''
def observation_cases():
 rows=[]
 def add(name,setup,check):rows.append({'name':name,'source':BASE+setup+'\nlocal observe=(function()\n'+MODULE+'\nend)()\n'+check,'check':''})
 add('SelfUsesOwnedPose','', 'local u=observe("self",config);assert(u.distance==0 and u.position.x==100 and u.health==90 and u.pose_source=="owned_player")')
 add('NPCDistanceUsesCurrentOwnedOrigin','', 'local u=observe("npc",config);assert(u.distance==5 and u.pose_source=="unit_object_cache")')
 frame='config.roster_frames.friend={guid="friend",owner="owner",now_ms=4500,position={map=533,x=102,y=0,z=259},health={current=50,max=100},alive=true,combat=true}'
 add('FreshTypedFriendPoseOverridesCache',frame,'local u=observe("friend",config);assert(u.distance==2 and u.health==50 and u.in_combat and u.pose_source=="typed_roster_snapshot")')
 for name,change in [('StaleFrame','now_ms=2000'),('FutureFrame','now_ms=5001'),('WrongOwner','owner="other"'),('WrongGUID','guid="other"'),('WrongMap','position={map=0,x=102,y=0,z=259}')]:
  add(name,frame+';config.roster_frames.friend.'+change, 'local u=observe("friend",config);assert(u.distance==5 and u.health==100 and u.pose_source=="unit_object_cache")')
 add('MissingUnitStaysUnknown','', 'assert(observe("unknown",config)==nil)')
 return rows
class ObservationCases(unittest.TestCase):
 def test_actual_consumer_observation_contract(self):
  for r in observation_cases():
   with self.subTest(r['name']):LuaRuntime().execute(r['source'])
if __name__=='__main__':unittest.main()
