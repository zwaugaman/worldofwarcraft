"""Normal owned parking/resumption if an aligned window ends before completion."""
import argparse,sys,hashlib
from datetime import datetime,timezone
import manage as m
from recovery import restart_drivers,recover_owned_party


def park(d):
    record=m.owner_state(d)
    if not record:raise RuntimeError('No armed party is available for this checkpoint')
    m.lab.write_json(d.directory/'chat-control.json',{'hold':True})
    if record.get('supervisor_active') and m.lab.record_owned(record.get('supervisor_process')):
        d.wait(lambda:not m.owner_state(d).get('supervisor_active'),120,'quiet supervisor handback')
    record=m.owner_state(d)
    def live():return d.each(lambda n:d.lua(n,'return {guid=me.guid(),owner=diremaul_owner,config=diremaul_config,alive=me.alive(),combat=me.in_combat(),p=me.position(),hp=me.health(),mp=me.power(),now_ms=now(),rest=checkpoint_rest}'))
    before=live()
    if not all(a['owner']==record['owner'] for a in before.values()):raise RuntimeError('Party owner changed')
    if any(a['combat'] for a in before.values()):raise RuntimeError('Finish the active fight before parking')
    if not all(a['alive'] for a in before.values()):recover_owned_party(d,record)
    for n in d.names:d.lua(n,'checkpoint_rest=nil;task.spawn("owned_checkpoint_rest",function() checkpoint_rest=act.rest{hp=1,mana=1,max_s=120} end);return true')
    def full():
        a=live()
        return a if all(v.get('rest') is not None and v['alive'] and not v['combat'] and v['hp']['current']==v['hp']['max'] and (v['mp']['type']!='mana' or v['mp']['current']==v['mp']['max']) for v in a.values()) else None
    saved=d.wait(full,55,'living full-health checkpoint')
    checkpoint={'owner':record['owner'],'instance':m.INSTANCE,'at':datetime.now(timezone.utc).isoformat(),'characters':saved,'layout':m.lab.read_json(m.HERE/'layout.json'),'clock':m.lab.clock_state(),'completed':record.get('phase')=='complete','resume_required':record.get('phase')!='complete'}
    m.lab.write_json(d.directory/'native-client-checkpoint.json',checkpoint)
    for n in d.names:d.lua(n,'for _,t in ipairs(task.list()) do if t.name=="diremaul_driver" or string.sub(t.name,1,5)=="chat_" then task.stop(t.name) end end;combat.stop();spells.stop_casting();return true')
    d.disconnect_party(record['owner'])
    assert d.offline()
    record['phase']='checkpointed_for_continuation' if checkpoint['resume_required'] else 'complete'
    record['checkpoint_saved_at']=checkpoint['at'];record['logout_confirmed']=True
    names=','.join("'"+n+"'" for n in d.names)
    record['checkpoint_saved_rows']=m.lab.sql('SELECT name,guid,level,health,map,instance_id,position_x,position_y,position_z,online FROM acore_characters.characters WHERE name IN ('+names+');').splitlines()
    assert len(record['checkpoint_saved_rows'])==5 and all(a.split('\t')[-1]=='0' for a in record['checkpoint_saved_rows'])
    m.lab.write_json(d.directory/'chat-run.json',record)
    m.lab.run([sys.executable,m.lab.ROOT/'scripts/windows_lab.py','stop','--instance',m.INSTANCE,'--json'],timeout=100)
    assert not any(m.lab.owned(n) for n in m.lab.records())
    print('Owned party normally saved and realm parked; unfinished continuation retained',flush=True)


def resume(d):
    record=m.owner_state(d);checkpoint=m.lab.read_json(d.directory/'native-client-checkpoint.json')
    assert checkpoint['instance']==m.INSTANCE and checkpoint['owner']==record['owner']
    assert checkpoint['resume_required'] and not checkpoint['completed']
    d.launch()
    observed=d.each(lambda n:d.lua(n,'return {guid=me.guid(),level=me.level(),alive=me.alive(),owner=diremaul_owner,p=me.position(),party=group.info()}'))
    assert all(a['guid']==checkpoint['characters'][n]['guid'] and a['level']==60 and a['alive'] and a.get('owner') in (None,record['owner']) and len(a['party']['members'])==4 and not a['party']['raid'] for n,a in observed.items())
    for n in d.names:
        config=checkpoint['characters'][n]['config'];config.update(advance=False,target=None,interaction=None,ending=False,hold=False,resume=True)
        d.lua(n,'diremaul_owner='+m.literal(record['owner'])+';diremaul_config='+m.literal(config)+';diremaul_config.end_at_ms=now()+28800000;return true')
    restart_drivers(d,record,resume=True)
    layout=checkpoint['layout']
    prepared=m.HERE/('layout-'+layout.get('wing','')+'.json')
    if layout.get('wing')=='east_key_recovery':prepared=m.HERE/'layout-key-recovery.json'
    if prepared.exists():layout=m.lab.read_json(prepared)
    m.lab.write_json(m.HERE/'layout.json',layout)
    m.lab.write_json(d.directory/'chat-control.json',{})
    record['phase']='running';record['logout_confirmed']=False
    record.setdefault('native_checkpoint_resumes',[]).append({'at':datetime.now(timezone.utc).isoformat(),'observed':observed,'checkpoint_at':checkpoint['at'],'layout':layout,'controller_source_sha256':{name:hashlib.sha256((m.HERE/name).read_bytes()).hexdigest() for name in ['party.lua','manage.py','focus.py','key_recovery.py']}})
    m.lab.write_json(d.directory/'chat-run.json',record)
    print('Owned actors resumed from native saved positions; no preparation teleport issued',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['park','resume']);args=p.parse_args()
    m.lab.select_instance(m.INSTANCE);d=m.Dungeon()
    (park if args.action=='park' else resume)(d)
