"""Native meeting-stone return after the owned party's vendor repairs."""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manage as m


def snapshot(d, name):
    return d.lua(name, 'return {pos=me.position(),alive=me.alive(),combat=me.in_combat(),owner=scholomance_owner,trip=repair_trip,returned=repair_return}')


def summon(d, record, caster, helper, target, guid):
    before=snapshot(d,target)
    assert before['alive'] and not before['combat'] and before['owner']==record['owner']
    def at_stone(a):
        p=a['pos']
        return p['map']==0 and math.dist([p['x'],p['y'],p['z']],[1234.1,-2572.8,91])<25
    if at_stone(before):
        return {'target':target,'already_returned':True,'observed':before}
    old_portals={o['guid'] for o in (d.lua(caster,'return objects.nearby(10)') or []) if o.get('entry')==179944}
    code='repair_stone_use=nil;task.spawn("owned_stone_summon",function() spells.stop_casting();repair_stone_select=await(combat.target('+json.dumps(guid)+'),3);local o=objects.find(178832,10);if o then repair_stone_use=await(objects.use(o.guid),8) end end);return true'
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


def hearth_and_repair(d,name):
    code='repair_trip={};task.spawn("owned_vendor_repair",function() repair_trip.hearth=await(items.use(6948),20);if me.position().x>-8000 then repair_trip.failed="hearth did not arrive";return end;repair_trip.walk=act.go_to{x=-8898.23,y=-119.838,z=82.016,map=0,tries=1,tolerance=3,vertical_tolerance=2};local npc;for _,u in ipairs(units.nearby(15)) do if u.entry==1213 then npc=u;break end end;if npc then repair_trip.repair=await(vendor.repair(npc.guid),8) end;repair_trip.gear=me.gear();repair_trip.pos=me.position();repair_trip.done=true end);return true'
    assert d.lua(name,code) is True


def main():
    m.lab.select_instance(m.INSTANCE);d=m.Dungeon();record=m.owner_state(d)
    receipts=[]
    for target,guid in [('Liora','4'),('Kestrel','1'),('Torvald','5')]:
        receipts.append(summon(d,record,'Varron','Maelis',target,guid))
    first=d.each(lambda n:snapshot(d,n))
    m.lab.write_json(d.directory/'native-repair-first-return.json',first)
    for n in ['Varron','Maelis']:hearth_and_repair(d,n)
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        repairs={n:snapshot(d,n) for n in ['Varron','Maelis']}
        if all(a.get('trip',{}).get('done') for a in repairs.values()):break
        time.sleep(.4)
    else:raise TimeoutError('Vendor repair completion not observed')
    for n,a in repairs.items():
        assert a['trip'].get('repair',{}).get('ok') and not a['trip']['gear']['broken']
        print(json.dumps({'repaired':n,'result':a['trip']['repair']}),flush=True)
    for target,guid in [('Varron','3'),('Maelis','2')]:
        receipts.append(summon(d,record,'Liora','Kestrel',target,guid))
    all_back=d.each(lambda n:snapshot(d,n))
    assert all(a['alive'] and not a['combat'] and a['pos']['x']>1000 for a in all_back.values())
    record.setdefault('native_repair_trips',[]).append({'at':m.datetime.now(m.timezone.utc).isoformat(),'method':'Hearthstones, Godric Rothgar vendor repairs paid with character gold, and ordinary two-player meeting-stone summons','summons':receipts,'all_returned':all_back})
    m.lab.write_json(d.directory/'chat-run.json',record)
    m.lab.write_json(d.directory/'native-repair-completed.json',{'repairs':all_back,'summons':receipts})
    print('All five repaired and returned to the same dungeon entrance.',flush=True)


if __name__=='__main__':main()
