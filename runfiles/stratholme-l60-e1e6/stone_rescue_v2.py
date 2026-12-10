"""Owned, noncombat helpers for ordinary Stratholme meeting-stone summons."""
import copy,json,time
import manage as m
from repair_return import summon

HELPERS=['Orlan','Tavin']

def helper(d):
    mode='stratholme-stone-helpers2-e1e6'
    path=m.lab.LAB/'scenarios'/mode/'plan.json'
    if not path.exists():
        p=copy.deepcopy(d.plan);p['scenario']['Agents']=[];p['roles']={}
        for i,n in enumerate(HELPERS):
            a=copy.deepcopy(d.agents[0]);a.update(Name=['stratthreee1e6','stratfoure1e6'][i],Char=n)
            p['scenario']['Agents'].append(a);p['roles'][n]='noncombat helper'
        m.lab.write_json(path,p)
    h=m.base.scenario.Scenario(mode);h.client_executable=lambda:d.client_executable()
    return h

def prepare(d,r):
    h=helper(d)
    for a in h.agents:
        account='sc'+a['Name'];found=m.lab.sql("SELECT id FROM acore_auth.account WHERE username='"+account.upper()+"';")
        owners=h.state.setdefault('accounts',{})
        if found and owners.get(account)!=int(found):raise RuntimeError('Helper account is not owned')
        if not found:
            m.lab.run([m.lab.runtime_binary('azaccount'),'-user',account,'-password',account,'-gm','0'],capture_output=True)
            owners[account]=int(m.lab.sql("SELECT id FROM acore_auth.account WHERE username='"+account.upper()+"';"));h.save()
    h.state['chat_owner']=r['owner'];h.save()
    if not all(m.lab.sql("SELECT guid FROM acore_characters.characters WHERE name='"+n+"';") for n in HELPERS):
        h.launch(duration=20);h.finish_bounded(20)
    if m.lab.owned(h.service):return h
    assert h.offline()
    for i,n in enumerate(HELPERS):
        account='sc'+h.agents[i]['Name']
        row=m.lab.sql("SELECT account,online FROM acore_characters.characters WHERE name='"+n+"';").split('\t')
        assert row==[str(h.state['accounts'][account]),'0']
        m.lab.sql("UPDATE acore_characters.characters SET level=60,xp=0,health=10000,map=0,instance_id=0,zone=139,position_x="+str(3374+i)+",position_y=-3379,position_z=145.16,orientation=0 WHERE name='"+n+"' AND online=0 AND account="+str(row[0])+";")
    h.state['phase']='ready';h.save();h.launch()
    observations={n:h.lua(n,'helper_owner='+json.dumps(r['owner'])+';return {p=me.position(),level=me.level(),alive=me.alive(),combat=me.in_combat()}') for n in HELPERS}
    assert all(a['level']==60 and a['alive'] and not a['combat'] and a['p']['map']==0 for a in observations.values())
    m.lab.write_json(d.directory/'temporary-stone-helpers2.json',{'purpose':'Noncombat outside meeting-stone assistance only','observations':observations,'service':h.service,'process':m.lab.records()[h.service]})
    print(json.dumps({'helpers_ready':observations}),flush=True)
    return h

class Combined:
    def __init__(self,d,h):self.d,self.h=d,h
    def lua(self,n,code):return (self.h if n in HELPERS else self.d).lua(n,code)

def invite(d,leader,other_client,name):
    if any(x['name']==name for x in (d.lua(leader,'return group.info()') or {}).get('members',[])):return
    d.lua(leader,'group.invite('+json.dumps(name)+');return true')
    other_client.wait(lambda:other_client.lua(name,'return group.invited_by()'),10,'native invitation '+name)
    other_client.lua(name,'group.accept();return true')
    d.wait(lambda:any(x['name']==name for x in d.lua(leader,'return group.info().members')),10,'native membership '+name)

def rescue(d,h,r):
    before=d.each(lambda n:d.lua(n,'return {alive=me.alive(),combat=me.in_combat(),owner=stratholme_owner,pos=me.position(),guid=me.guid()}'))
    assert all(a['alive'] and not a['combat'] and a['owner']==r['owner'] for a in before.values())
    for n in ['Rook','Corvin']:d.lua(n,'group.leave();return true')
    for n in HELPERS:invite(d,'Darian',h,n)
    both=Combined(d,h);receipts=[]
    for n in ['Darian','Elowen','Avelis']:
        receipts.append(summon(both,r,'Orlan','Tavin',n,before[n]['guid']))
    for n in HELPERS:h.lua(n,'group.leave();return true')
    for n in ['Rook','Corvin']:invite(d,'Darian',d,n)
    for n in ['Rook','Corvin']:
        receipts.append(summon(d,r,'Darian','Elowen',n,before[n]['guid']))
    after=d.each(lambda n:d.lua(n,'return {alive=me.alive(),combat=me.in_combat(),owner=stratholme_owner,pos=me.position(),group=group.info()}'))
    assert all(a['alive'] and not a['combat'] and a['pos']['map']==0 and abs(a['pos']['x']-3372.45)<25 and len(a['group']['members'])==4 for a in after.values())
    r.setdefault('native_stone_rescues',[]).append({'at':m.datetime.now(m.timezone.utc).isoformat(),'before':before,'summons':receipts,'after':after})
    m.lab.write_json(d.directory/'chat-run.json',r)
    m.lab.write_json(d.directory/'native-stone-rescue-completed.json',{'before':before,'summons':receipts,'after':after})
    print('All five original characters reunited alive outside Stratholme.',flush=True)

if __name__=='__main__':
    m.lab.select_instance(m.INSTANCE);d=m.Dungeon();r=m.owner_state(d)
    h=prepare(d,r);rescue(d,h,r)
