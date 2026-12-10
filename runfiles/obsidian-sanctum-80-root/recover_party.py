"""Owned native portal recovery, with an explicit logged ghost-floor workaround."""
import argparse
import json
import time
import manage

p=argparse.ArgumentParser();p.add_argument('--label',required=True);args=p.parse_args()
if not args.label.replace('-','').isalnum():raise ValueError('Invalid evidence label')
d=manage.initialize();owner=manage.lab.read_json(d.directory/'sanctum-run.json')['owner']
code='''if sanctum_owner and sanctum_owner~=OWNER then error("owner changed") end;sanctum_owner=OWNER
task.stop("sanctum_driver");task.stop("sanctum_interrupts");task.stop("sanctum_portal_run")
sanctum_portal_recovery={started_ms=now()}
task.spawn("sanctum_portal_run",function()
 local s=sanctum_portal_recovery
 local life_limit=now()+20000
 while me.alive() and units.has_aura(me.guid(),27827) and now()<life_limit do s.phase="waiting_for_spirit_expiry";wait(.2) end
 if me.alive() and units.has_aura(me.guid(),27827) then s.error="spirit_expiry_unconfirmed";s.done=true;return end
 if me.alive() and not me.ghost() then s.already_alive=true;s.done=true;return end
 if not me.ghost() then s.release=await(death.release(),120) end
 local limit=now()+40000
 while not me.ghost() and not me.alive() and now()<limit do wait(.25) end
 if not me.ghost() then s.error="release_unconfirmed";s.done=true;return end
 s.before=me.position()
 local route=await(world.path(3442.63,260.951,-110),240)
 local data=route.data;local points=data and data.waypoints;local endpoint=points and points[#points]
 s.route={ok=route.ok,error=route.error,endpoint=endpoint,gap=data and data.gap,distance=data and data.distance}
 local inside=false
 for _,q in ipairs(points or {}) do
  local ax,ay=q.x-3442.6298828125,q.y-260.95098876953125
  local x=ax*math.cos(.08093)+ay*math.sin(.08093)
  local y=-ax*math.sin(.08093)+ay*math.cos(.08093)
  if math.abs(x)<1.5 and math.abs(y)<7.5 and math.abs(q.z+100)<12.5 then inside=true end
 end
 if not endpoint or not inside then s.error="native_trigger_box_not_on_route";s.done=true;return end
 local transfer=death._portal_begin(615,600);move._expect_transfer(610)
 s.walk=await(move.to(endpoint.x,endpoint.y,endpoint.z),600)
 local limit=now()+30000
 repeat
  s.alive=me.alive();s.ghost=me.ghost();s.position=me.position();s.ready=death._portal_ready(transfer)
  if s.alive and not s.ghost and s.position.map==615 and s.ready then s.success=true;break end
  wait(.25)
 until now()>=limit
 s.done=true;s.ended_ms=now()
end);return true'''.replace('OWNER',manage.prep.lua_value(owner))
read='return {alive=me.alive(),auras=units.auras(me.guid()),ghost=me.ghost(),position=me.position(),combat=me.in_combat(),moving=me.moving(),health=me.health(),recovery=sanctum_portal_recovery}'
report={'sdk_sha256':manage.SDK_HASH,'owner':owner,'attempts':[],'assisted_floor_repairs':[],'start_intents':[],'observation_errors':[]}

def attempt(names):
    for n in names:
        intent={'character':n,'owner':owner,'started_wall_ms':time.time()*1000,'mutation_attempts':1};report['start_intents'].append(intent)
        manage.lab.write_json(manage.HERE/(args.label+'-recovery.json'),report)
        intent['acknowledged']=d.lua(n,code)
    deadline=time.monotonic()+150
    missing_since=None
    while time.monotonic()<deadline:
        try:
            result=d.each(lambda n:d.observe_readonly(n,read)[0]);missing_since=None
        except manage.RPCPreflightError as error:
            report['observation_errors'].append({'wall_ms':time.time()*1000,'error':str(error),'scope':'read-only observation retry; no recovery action repeated'})
            if missing_since is None:missing_since=time.monotonic()
            if time.monotonic()-missing_since>=2:raise
            time.sleep(.1);continue
        if all((result[n].get('recovery') or {}).get('done') for n in names):return result
        time.sleep(.5)
    raise TimeoutError('Owned native recovery wall deadline')

try:
    result=attempt(d.names);report['attempts'].append(result)
    stuck=[n for n,v in result.items() if v['ghost'] and not v['alive'] and not v['moving'] and not v['combat'] and
           v['position']['map']==571 and abs(v['position']['x']-3538.17)<3 and abs(v['position']['y']-275.51)<3 and
           36<v['position']['z']<39 and v['recovery'].get('error')=='native_trigger_box_not_on_route']
    if stuck:
        # Temporary administrative correction of a known disconnected floor.
        # Never resurrect, restore health, alter bosses or move living actors.
        repair={'kind':'assisted_ghost_floor_repair','names':stuck,'before':{n:result[n] for n in stuck},'commands':{}}
        for n in stuck:repair['commands'][n]=manage.lab.soap('teleport name '+n+' RootSanctumGhostFloor')
        time.sleep(.5)
        after=d.each(lambda n:d.lua(n,read));repair['after']={n:after[n] for n in stuck}
        report['assisted_floor_repairs'].append(repair)
        if not all(after[n]['ghost'] and not after[n]['alive'] and after[n]['health']==result[n]['health'] and abs(after[n]['position']['z']-52.2524)<3 for n in stuck):
            raise RuntimeError('Ghost floor correction did not preserve the expected state')
        result=attempt(stuck);report['attempts'].append(result)
    report['success']=all(manage.combat_life(v)=='ordinary_living' and not v['ghost'] and v['position']['map']==615 for v in result.values())
    print(json.dumps({'success':report['success'],'assisted_floor_repairs':len(report['assisted_floor_repairs']),
                      'party':{n:{'alive':v['alive'],'map':v['position']['map'],'error':v['recovery'].get('error')} for n,v in result.items()}}),flush=True)
    if not report['success']:raise RuntimeError('Native instance recovery remains incomplete')
finally:
    manage.lab.write_json(manage.HERE/(args.label+'-recovery.json'),report)
