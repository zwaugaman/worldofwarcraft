"""Native meeting-stone return after the owned party's vendor repairs."""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manage as m


def snapshot(d, name):
    return d.lua(name, 'return {pos=me.position(),alive=me.alive(),combat=me.in_combat(),owner=upperblackrock_owner,trip=repair_trip,returned=repair_return}')


def summon(d, record, caster, helper, target, guid, allow_target_combat=False):
    before=snapshot(d,target)
    assert before['alive'] and (allow_target_combat or not before['combat']) and before['owner']==record['owner']
    def at_stone(a):
        p=a['pos']
        return p['map']==0 and abs(p['z']-260.681)<4 and math.dist([p['x'],p['y'],p['z']],[-7590.69,-1139.77,260.681])<25
    if at_stone(before):
        return {'target':target,'already_returned':True,'observed':before}
    d.lua(target,'repair_return=nil;task.spawn("native_summon_accept",function() local deadline=now()+90000;while now()<deadline do local p=me.position();if p.map==0 and math.abs(p.x+7590.69)<25 and math.abs(p.y+1139.77)<25 and math.abs(p.z-260.681)<4 then break end;repair_return=await(summon.accept(),3);wait(.25) end end);return true')
    for actor in (caster,helper):d.lua(actor,'task.spawn("reset_stone_channel",function() await(spells.stop_casting(),3);wait(1) end);return true')
    time.sleep(.4)
    old_portals={o['guid'] for o in (d.lua(caster,'return objects.nearby(10)') or []) if o.get('entry')==179944}
    code='repair_stone_use=nil;task.spawn("owned_stone_summon",function() spells.stop_casting();repair_stone_select=await(combat.target('+json.dumps(guid)+'),3);local o=objects.find(179584,10);if o then repair_stone_use=await(objects.use(o.guid),8) end end);return true'
    assert d.lua(caster,code) is True
    deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        portal=next((o for o in (d.lua(caster,'return objects.nearby(10)') or []) if o.get('entry')==179944 and o['guid'] not in old_portals),None)
        if portal:break
        time.sleep(.15)
    else:raise TimeoutError('Meeting-stone portal not observed')
    code='repair_assist=nil;task.spawn("owned_stone_assist",function() repair_assist=await(objects.use('+json.dumps(portal['guid'])+'),8) end);return true'
    assert d.lua(helper,code) is True
    deadline=time.monotonic()+18
    while time.monotonic()<deadline:
        after=snapshot(d,target)
        if at_stone(after):
            receipt={'target':target,'caster':caster,'helper':helper,'before':before,'after':after,'native_accept':after.get('returned')}
            assert after['alive'] and after['owner']==record['owner']
            print(json.dumps({'summoned_back':target,'position':after['pos']}),flush=True)
            return receipt
        time.sleep(.25)
    raise TimeoutError('Native summon return not observed for '+target)

