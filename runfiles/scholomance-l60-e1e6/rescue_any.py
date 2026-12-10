"""Ordinary two-player summoning recovery, with both assistants outside."""
import sys,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import manage as m
import stone_rescue as first
import stone_rescue_second as second
from repair_return import summon

class Combined:
    def __init__(self,d,h1,h2):self.d,self.h1,self.h2=d,h1,h2
    def lua(self,name,code):
        return (self.h1 if name=='Waylan' else self.h2 if name=='Lethan' else self.d).lua(name,code)

def run(d,record):
    h1=first.helper(d);h2=second.helper(d);c=Combined(d,h1,h2)
    before=d.each(lambda n:d.lua(n,'return {p=me.position(),alive=me.alive(),combat=me.in_combat(),owner=scholomance_owner}'))
    assert all(a['alive'] and not a['combat'] and a['owner']==record['owner'] for a in before.values())
    helper_guids=[]
    for h,n in [(h1,'Waylan'),(h2,'Lethan')]:
        a=h.lua(n,'return {owner=helper_owner,p=me.position(),alive=me.alive(),combat=me.in_combat(),guid=me.guid()}')
        assert a['owner']==record['owner'] and a['p']['map']==0 and a['alive'] and not a['combat']
        helper_guids.append(a['guid'])
    allowed='{'+','.join('['+json.dumps(g)+']=true' for g in helper_guids)+'}'
    for n in d.names:
        d.lua(n,'task.stop("scholomance_driver");task.stop("chat_cloud_avoidance");stone_rescue_helpers='+allowed+';stone_rescue_accept_until=now()+1200000;if not stone_rescue_accept_hook then stone_rescue_accept_hook=true;events.on("summon_request",function(e) if scholomance_owner=='+json.dumps(record['owner'])+' and now()<stone_rescue_accept_until and e.data.from and stone_rescue_helpers[e.data.from.guid] then task.spawn("owned_stone_return",function() repair_return=await(summon.accept(),20) end) end end) end;return true')
    for n in ['Maelis','Torvald']:d.lua(n,'group.leave();return true')
    time.sleep(.2)
    for h,n in [(h1,'Waylan'),(h2,'Lethan')]:
        d.lua('Varron','group.invite('+json.dumps(n)+');return true')
        h.wait(lambda:h.lua(n,'return group.invited_by()'),8,'outside helper invitation')
        h.lua(n,'group.accept();return true')
        d.wait(lambda:any(a['name']==n for a in d.lua('Varron','return group.info().members')),8,'outside helper membership')
    receipts=[]
    for n,g in [('Varron','3'),('Liora','4'),('Kestrel','1')]:receipts.append(summon(c,record,'Waylan','Lethan',n,g))
    h2.lua('Lethan','group.leave();return true');time.sleep(.2)
    d.lua('Varron','group.invite("Maelis");return true')
    d.wait(lambda:d.lua('Maelis','return group.invited_by()'),8,'mage reinvitation')
    d.lua('Maelis','group.accept();return true')
    d.wait(lambda:any(a['name']=='Maelis' for a in d.lua('Varron','return group.info().members')),8,'mage membership')
    receipts.append(summon(c,record,'Waylan','Varron','Maelis','2'))
    h1.lua('Waylan','group.leave();return true');time.sleep(.2)
    d.lua('Varron','group.invite("Torvald");return true')
    d.wait(lambda:d.lua('Torvald','return group.invited_by()'),8,'paladin reinvitation')
    d.lua('Torvald','group.accept();scholomance_repair_accept_until=now()+1200000;return true')
    d.wait(lambda:any(a['name']=='Torvald' for a in d.lua('Varron','return group.info().members')),8,'paladin membership')
    receipts.append(summon(d,record,'Maelis','Varron','Torvald','5'))
    after=d.each(lambda n:d.lua(n,'stone_rescue_accept_until=0;scholomance_repair_accept_until=0;return {p=me.position(),alive=me.alive(),combat=me.in_combat(),group=group.info()}'))
    assert all(a['alive'] and not a['combat'] and a['p']['map']==0 and a['p']['x']>1000 and len(a['group']['members'])==4 and not a['group']['raid'] for a in after.values())
    receipt={'at':m.datetime.now(m.timezone.utc).isoformat(),'method':'Two noncombat outside assistants; standard meeting-stone spells and original five-player party restored','before':before,'summons':receipts,'after':after}
    record.setdefault('native_stone_rescues',[]).append(receipt)
    m.lab.write_json(d.directory/('native-stone-rescue-'+str(len(record['native_stone_rescues']))+'.json'),receipt)
    m.lab.write_json(d.directory/'chat-run.json',record)
    print('Original five reunited through native meeting-stone summons.',flush=True)

if __name__=='__main__':
    m.lab.select_instance(m.INSTANCE);d=m.Dungeon();run(d,m.owner_state(d))
