"""Owned, noncombat meeting-stone helper for stranded dungeon characters."""
import copy
import json
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import manage as m
from repair_return import summon


def helper(d):
    mode='scholomance-stone-helper2-e1e6'
    directory=m.lab.LAB/'scenarios'/mode
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/'plan.json'
    if not path.exists():
        plan=copy.deepcopy(d.plan)
        actor=copy.deepcopy(plan['scenario']['Agents'][0])
        actor.update(Name='stonescoute1e6',Char='Lethan')
        plan['scenario']['Agents']=[actor]
        m.lab.write_json(path,plan)
    h=m.base.scenario.Scenario(mode)
    h.client_executable=lambda:d.client_executable()
    return h


def prepare(d,record):
    h=helper(d)
    account='scstonescoute1e6'
    existing=m.lab.sql("SELECT id FROM acore_auth.account WHERE username='"+account.upper()+"';")
    owners=h.state.setdefault('accounts',{})
    if existing and owners.get(account)!=int(existing):raise RuntimeError('Helper account is not owned')
    if not existing:
        m.lab.run([m.lab.runtime_binary('azaccount'),'-user',account,'-password',account,'-gm','0'],capture_output=True)
        owners[account]=int(m.lab.sql("SELECT id FROM acore_auth.account WHERE username='"+account.upper()+"';"))
        h.state['chat_owner']=record['owner'];h.save()
    if not m.lab.sql("SELECT guid FROM acore_characters.characters WHERE name='Lethan';"):
        h.launch(duration=20)
        h.finish_bounded(20)
    assert h.offline()
    row=m.lab.sql("SELECT account,online FROM acore_characters.characters WHERE name='Lethan';").split('\t')
    assert row==[str(owners[account]),'0']
    # Fresh helper preparation only; it never enters the dungeon or fights.
    m.lab.sql("UPDATE acore_characters.characters SET level=60,xp=0,health=10000,map=0,instance_id=0,zone=28,position_x=1234.1,position_y=-2572.8,position_z=91,orientation=2.65 WHERE name='Lethan' AND online=0 AND account="+str(owners[account])+";")
    h.state['phase']='ready';h.save();h.launch()
    status=h.lua('Lethan','helper_owner='+json.dumps(record['owner'])+';return {p=me.position(),level=me.level(),alive=me.alive(),combat=me.in_combat()}')
    assert status['level']==60 and status['alive'] and not status['combat'] and status['p']['map']==0
    m.lab.write_json(d.directory/'temporary-stone-helper2.json',{'character':'Lethan','service':h.service,'process':m.lab.records()[h.service],'status':status,'purpose':'Only meeting-stone assistance outside the dungeon; original party temporarily swaps one member out and restores all five before combat.'})
    print(json.dumps({'helper_ready':True,'status':status}),flush=True)
    return h


class Combined:
    def __init__(self,d,h):self.d,self.h=d,h
    def lua(self,name,code):return (self.h if name=='Lethan' else self.d).lua(name,code)


def rescue(d,h,record):
    all_before=d.each(lambda n:d.lua(n,'return {alive=me.alive(),combat=me.in_combat(),owner=scholomance_owner,pos=me.position()}'))
    assert all(a['alive'] and not a['combat'] and a['owner']==record['owner'] for a in all_before.values())
    assert h.lua('Lethan','return helper_owner')==record['owner']
    d.lua('Torvald','group.leave();return true')
    time.sleep(.2)
    d.lua('Varron','group.invite("Lethan");return true')
    h.wait(lambda:h.lua('Lethan','return group.invited_by()'),8,'helper invitation')
    h.lua('Lethan','group.accept();return true')
    d.wait(lambda:any(x['name']=='Lethan' for x in d.lua('Varron','return group.info().members')),8,'helper membership')
    combined=Combined(d,h);receipts=[]
    for target,guid in [('Varron','3'),('Liora','4'),('Kestrel','1')]:
        d.lua(target,'scholomance_repair_accept_until=now()+1200000;return true')
        receipts.append(summon(combined,record,'Maelis','Lethan',target,guid))
    h.lua('Lethan','group.leave();return true')
    time.sleep(.2)
    d.lua('Varron','group.invite("Torvald");return true')
    d.wait(lambda:d.lua('Torvald','return group.invited_by()'),8,'paladin invitation')
    d.lua('Torvald','group.accept();scholomance_repair_accept_until=now()+1200000;return true')
    d.wait(lambda:any(x['name']=='Torvald' for x in d.lua('Varron','return group.info().members')),8,'original party restoration')
    receipts.append(summon(d,record,'Maelis','Varron','Torvald','5'))
    after=d.each(lambda n:d.lua(n,'scholomance_repair_accept_until=0;return {pos=me.position(),alive=me.alive(),combat=me.in_combat(),group=group.info()}'))
    assert all(a['alive'] and not a['combat'] and a['pos']['map']==0 and a['pos']['x']>1000 and len(a['group']['members'])==4 and not a['group']['raid'] for a in after.values())
    record.setdefault('native_stone_rescues',[]).append({'at':m.datetime.now(m.timezone.utc).isoformat(),'method':'Temporary noncombat outside summoning assistant; original five-player party restored before reentry','before':all_before,'summons':receipts,'after':after})
    m.lab.write_json(d.directory/'chat-run.json',record)
    m.lab.write_json(d.directory/'ras-native-stone-rescue-completed.json',{'before':all_before,'summons':receipts,'after':after})
    print('Original five recovered alive and reunited outside Scholomance.',flush=True)


if __name__=='__main__':
    m.lab.select_instance(m.INSTANCE);d=m.Dungeon();r=m.owner_state(d)
    h=prepare(d,r)
    rescue(d,h,r)
