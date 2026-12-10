"""Resume the owned normal Naxxramas raid without replacing saved progression."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
from pathlib import Path
import json,re

import windows_lab as lab
from scenario import Scenario
from raid_tactics import TacticalRaid,pin_sdk,prepare

# Encounter indices are the installed naxxramas.h save-format contract.
ENCOUNTERS=(
    ('patchwerk',0,'Patchwerk',(16028,)),('grobbulus',1,'Grobbulus',(15931,)),
    ('gluth',2,'Gluth',(15932,)),('noth',3,'Noth the Plaguebringer',(15954,)),
    ('heigan',4,'Heigan the Unclean',(15936,)),('loatheb',5,'Loatheb',(16011,)),
    ('anubrekhan',6,"Anub'Rekhan",(15956,)),('faerlina',7,'Grand Widow Faerlina',(15953,)),
    ('maexxna',8,'Maexxna',(15952,)),('thaddius',9,'Thaddius',(15928,)),
    ('razuvious',10,'Instructor Razuvious',(16061,)),('gothik',11,'Gothik the Harvester',(16060,)),
    ('horsemen',12,'The Four Horsemen',(30549,16063,16064,16065)),
    ('sapphiron',13,'Sapphiron',(15989,)),('kelthuzad',14,"Kel'Thuzad",(15990,)))
ORDER=('anubrekhan','faerlina','maexxna','noth','heigan','loatheb','patchwerk','grobbulus',
       'gluth','thaddius','razuvious','gothik','horsemen','sapphiron','kelthuzad')
DEFAULT_SDK=lab.ROOT/'var/local/compatibility/movement-heartbeat/candidate/azsdk.exe'

def parse_instance(data):
    fields=data.split()
    if fields[:3]!=['N','A','X'] or len(fields)<18:
        raise ValueError('Unknown or incomplete native Naxxramas save layout')
    try:values=[int(value) for value in fields[3:18]]
    except ValueError as error:raise ValueError('Invalid native encounter state') from error
    if any(value not in range(6) for value in values):raise ValueError('Unknown native encounter state')
    return {key:{'index':index,'name':name,'entries':list(entries),'state':values[index],'done':values[index]==3}
            for key,index,name,entries in ENCOUNTERS}

def audit_bindings(rows,actors,accounts):
    if len(rows)!=len(actors):raise RuntimeError('Every owned actor must have one permanent normal Naxxramas binding')
    by_name={row[1]:row for row in rows if len(row)==8}
    if set(by_name)!=set(actors) or len(by_name)!=len(rows):raise RuntimeError('Native binding identities are incomplete or duplicated')
    instances=set();saves=set();guids=set()
    for name in actors:
        guid,_,account,instance,permanent,map_id,difficulty,data=by_name[name]
        if not guid.isdecimal() or int(guid)==0 or account!=str(accounts[name]) or permanent!='1' or map_id!='533' or difficulty!='0':
            raise RuntimeError('Native actor ownership or normal-raid binding mismatch: '+name)
        if not instance.isdecimal() or int(instance)==0:raise RuntimeError('Invalid native instance identity')
        instances.add(int(instance));saves.add(' '.join(data.split()));guids.add(guid)
    if len(instances)!=1 or len(saves)!=1 or len(guids)!=len(actors):raise RuntimeError('The owned roster is not bound to one consistent saved instance')
    encounters=parse_instance(next(iter(saves)))
    return {'bound_instance':next(iter(instances)),'encounters':encounters,
            'completed':sum(row['done'] for row in encounters.values()),'total':15,
            'next':next((key for key in ORDER if not encounters[key]['done']),None),
            'guids':{name:by_name[name][0] for name in actors},'native_save':next(iter(saves))}

def saved_progress(scenario):
    if len(scenario.names)!=10 or any(not re.fullmatch('[A-Za-z]+',n) for n in scenario.names):
        raise RuntimeError('Normal progression requires the exact ten-character owned raid')
    accounts={a['Char']:scenario.state['accounts']['sc'+a['Name']] for a in scenario.agents}
    sql=('SELECT c.guid,c.name,c.account,b.instance,CAST(b.permanent AS UNSIGNED),i.map,i.difficulty,i.data '
         'FROM acore_characters.characters c JOIN acore_characters.character_instance b ON b.guid=c.guid '
         'JOIN acore_characters.instance i ON i.id=b.instance '
         'WHERE i.map=533 AND i.difficulty=0 AND b.permanent=1 AND c.name IN ('+
         ','.join("'"+name+"'" for name in scenario.names)+') ORDER BY c.guid;')
    rows=[line.split('\t') for line in lab.sql(sql).splitlines()]
    result=audit_bindings(rows,scenario.names,accounts)
    result.update(realm=lab.INSTANCE,source='realm-qualified read-only native saved instance and permanent character bindings',query=sql,
                  captured_at=datetime.now(timezone.utc).isoformat())
    return result

def idle_roster(scenario,progress):
    guids=set(progress['guids'].values())
    observed={}
    for name in scenario.names:
        code='return {guid=me.guid(),alive=me.alive(),combat=me.in_combat(),group=group.info(),tasks=task.list(),owner=concurrency_probe_owner,claim=raid_prepare_claim}'
        actor,_=scenario.observe_readonly(name,code)
        group=actor.get('group') or {}
        if (actor.get('guid')!=progress['guids'][name] or not actor.get('alive') or actor.get('combat') or
            actor.get('owner') or actor.get('claim') or
            any(t['state'] not in ('done','failed','stopped') for t in actor.get('tasks',[])) or
            not group.get('raid') or {m['guid'] for m in group.get('members',[])}!=guids-{actor['guid']}):
            error=RuntimeError(name+': owned living idle raid membership was not verified')
            error.actor_observation={'name':name,'observed':actor,'expected_guid':progress['guids'][name],
                                     'expected_other_member_guids':sorted(guids-{progress['guids'][name]})}
            raise error
        observed[name]=actor
    return observed

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('status','resume','enter','prepare'))
    parser.add_argument('--instance',default='default',type=lab.instance_name)
    parser.add_argument('--consumables',action='store_true',help='also consume the explicit normal level80 raid flask/food profile from existing bags')
    parser.add_argument('--sdk-binary',type=Path,default=DEFAULT_SDK)
    args=parser.parse_args();lab.select_instance(args.instance)
    scenario=Scenario('raid')
    directory=lab.LAB/'naxxramas'/datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    directory.mkdir(parents=True)
    report={'action':args.action,'native_game_actions':False}
    try:
        with lab.file_lock(lab.LAB/'.operation.lock',timeout=15),pin_sdk(args.sdk_binary):
            before=saved_progress(scenario);report['before']=before
            if args.action!='status':
                report['resume']=scenario.resume()
                report['roster']=idle_roster(scenario,before)
                if args.action=='enter':
                    if not before['encounters']['anubrekhan']['done']:
                        raise RuntimeError('Continuation entry requires the saved AnubRekhan checkpoint')
                    scenario.stage_raid()
                    report['native_game_actions']='administrative entry at the already-cleared Anub checkpoint, then ordinary verified staging movement'
                    report['roster_after_entry']=idle_roster(scenario,before)
                if args.action=='prepare':
                    from raid_supplies import require_ranged_supplies,require_level80_rebirth_supplies,require_level80_blessing_supplies,require_level80_preparation_reagents
                    report['ranged_supplies']=require_ranged_supplies(TacticalRaid(args.instance))
                    report['native_game_actions']='ordinary role preparation attempted; inspect phase evidence for completed actions'
                    raid=TacticalRaid(args.instance)
                    report['recovery_reagents']=require_level80_rebirth_supplies(raid)
                    report['blessing_reagents']=require_level80_blessing_supplies(raid)
                    report['preparation_reagents']=require_level80_preparation_reagents(raid)
                    raid.minimum_long_buff_seconds=1200
                    raid.include_shadow_protection=True
                    report["minimum_long_buff_seconds"]=1200
                    roster=prepare(raid,directory)
                    if args.consumables:
                        from raid_consumables import prepare_consumables
                        prepare_consumables(raid,directory,roster)
                    report['recovery_reagents_after']=require_level80_rebirth_supplies(raid)
                    from raid_companions import require_companion_placement
                    report['companion_placement']=require_companion_placement(raid)
                    report['native_game_actions']='ordinary role buffs, pets, food/drink; no encounter pull or position restoration'
            after=saved_progress(scenario);report['after']=after
            if before['native_save']!=after['native_save'] or before['bound_instance']!=after['bound_instance']:
                raise RuntimeError('Saved encounter progress changed during a noncombat operation')
            report['passed']=True
    except BaseException as error:
        report['passed']=False
        report['error']={'type':type(error).__name__,'message':str(error)}
        if hasattr(error,'actor_observation'):
            report['failed_roster_observation']=error.actor_observation
        if hasattr(error,'supply_evidence'):report['failed_supply_readiness']=error.supply_evidence
        if hasattr(error,'companion_evidence'):report['failed_companion_readiness']=error.companion_evidence
        raise
    finally:
        lab.write_json(directory/(args.action+'.json'),report)
    print(json.dumps({'passed':True,'completed':after['completed'],'total':15,'next':after['next'],
                      'evidence':str(directory)},indent=2))

if __name__=='__main__':main()
