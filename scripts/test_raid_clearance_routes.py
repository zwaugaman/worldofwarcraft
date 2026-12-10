"""Closing must plan a dry route before walking; no native game processes."""
from pathlib import Path
import sys,unittest
from raid_clearance import HELPER
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'var/local/tools/raid-lua-check'))
from lupa.lua51 import LuaRuntime,LuaError

BASE='''
local c={roster={"self"},targets={"corpse"},confirmed_kills={},encounter_boss="boss",role="DPS",
 anchor={x=3248.79,y=-3473.99},regroup_fallback={x=3245.79,y=-3476.99},floor_z=287.1}
local s={};local clock=1000;local deadline=20000;local moves={};local queries={};local is_combat=false
local pose={map=533,x=3234.3,y=-3473.2,z=287.1};local move_outcome={ok=true}
function now() return clock end
function wait(seconds) clock=clock+seconds*1000 end
me={alive=function() return true end,in_combat=function() return is_combat end,
 position=function() return pose end,moving=function() return false end}
function unit(guid)
 if guid=="corpse" then return {health=0,alive=false} end
 return {health=100,max_health=100,alive=true,in_combat=false}
end
function creatures() return {} end
events={seq=function() return 0 end,query=function() return {} end}
local function verified(point)
 return {ok=true,data={status="verified",completed_legs=1,from={map=pose.map,x=pose.x,y=pose.y,z=pose.z},
  waypoints={{map=533,x=pose.x,y=pose.y,z=pose.z},point}}}
end
local function partial(point)
 return {ok=false,error={code="route_unreachable"},data={status="partial",completed_legs=0,
  from=pose,waypoints={{map=533,x=point.x,y=point.y-3.3,z=285.3}}}}
end
local plan=function(point,index) return index==1 and partial(point) or verified(point) end
world={route=function(points,opts)
 assert(#points==1 and opts.map==533);queries[#queries+1]=points[1]
 return plan(points[1],#queries)
end}
function await(value,seconds) assert(seconds>0 and seconds<=10);return value end
move={to=function(x,y,z)
 moves[#moves+1]={x=x,y=y,z=z}
 if x==c.anchor.x and y==c.anchor.y and refuse_original then move_outcome={ok=false,error={code="route_unreachable"}}
 else pose={map=533,x=x,y=y,z=z} end
 return {id=1}
end}
function result() return move_outcome end
function record() end
'''

def closing_route_cases(helper=HELPER):
    rows=[]
    def add(name,setup,check):rows.append({'name':name,'source':BASE+setup+'\n'+helper+'\n'+check,'check':''})
    add('UnreachablePointUsesVerifiedDryAlternative','refuse_original=true',
        'assert(clearance_boss()==nil and s.clearance.complete);assert(#moves==1 and #queries==2 and moves[1].x==c.regroup_fallback.x)')
    add('FirstVerifiedPointNeedsNoAlternative','plan=function(point) return verified(point) end',
        'assert(clearance_boss()==nil and s.clearance.complete and #moves==1 and #queries==1)')
    for name,setup in [
        ('PartialRoutesNeverStartMovement','plan=function(point) return partial(point) end'),
        ('MissingFloorCannotAuthorizeMovement','plan=function(point) local r=verified(point);r.data.waypoints[1].z=nil;return r end'),
        ('LowIntermediateFloorCannotAuthorizeMovement','plan=function(point) local r=verified(point);r.data.waypoints[1].z=285.3;return r end'),
        ('MissingNativeOriginCannotAuthorizeMovement','plan=function(point) local r=verified(point);r.data.from=nil;return r end'),
        ('DifferentMapCannotAuthorizeMovement','plan=function(point) local r=verified(point);r.data.from.map=0;return r end'),
        ('EndpointGapCannotAuthorizeMovement','plan=function(point) local r=verified(point);r.data.waypoints[2]={map=533,x=point.x+3,y=point.y,z=point.z};return r end'),
        ('NewCombatCannotAuthorizeMovement','plan=function(point) local r=verified(point);is_combat=true;return r end'),
        ('MovedOriginInvalidatesProof','plan=function(point) local r=verified(point);pose={map=533,x=pose.x+2,y=pose.y,z=pose.z};return r end'),
        ('ExpiredPhaseCannotStartMovement','plan=function(point) clock=deadline;return verified(point) end')]:
        add(name,setup,'local ok,err=pcall(clearance_boss);assert(not ok and string.find(err,"No verified dry regroup route",1,true));assert(#moves==0 and #queries<=2)')
    add('NativeMoveRefusalIsRetainedWithoutBlindRetry','move_outcome={ok=false,error={code="stuck"}}',
        'local ok,err=pcall(clearance_boss);assert(not ok and string.find(err,"Clearance regroup failed",1,true) and #moves==1)')
    return rows

class ClearanceRouteTests(unittest.TestCase):
    def test_live_closing_policy(self):
        for case in closing_route_cases():
            with self.subTest(case=case['name']):LuaRuntime().execute(case['source'])

    def test_recorded_previous_controller_fails_before_fix(self):
        path=ROOT/'var/local/raid-clearance/20261206-201423/controller.lua'
        if not path.exists():self.skipTest('retained native source snapshot is not installed')
        source=path.read_text()
        helper='    local clearance_cursor=events.seq()'+source.split('    local clearance_cursor=events.seq()',1)[1].split('    s.initial={health=me.health()',1)[0]
        with self.assertRaises(LuaError):LuaRuntime().execute(closing_route_cases(helper)[0]['source'])

if __name__=='__main__':unittest.main()
