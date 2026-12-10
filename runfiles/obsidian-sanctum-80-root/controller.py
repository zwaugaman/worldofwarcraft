"""Supervise only this owned raid, using game time and native checkpoint events."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
import uuid
import manage
from manage import lab, HERE, BOSSES
from deadmines_events import NativeKillIndex
from raid_life_state import combat_life


def ordinary_party(actors):
    return bool(actors) and all(combat_life(a)=='ordinary_living' for a in actors.values())


def ready_for_pull(actors):
    return ordinary_party(actors) and all(a['health']['current']/max(1,a['health']['max'])>=.95 and
        (a['power']['type']!='mana' or a['power']['current']/max(1,a['power']['max'])>=.90) and not a.get('casting') for a in actors.values())

POINTS={30449:{'x':3145.68,'y':520.71,'z':89.7},30452:{'x':3239.07,'y':657.235,'z':86.8775},30451:{'x':3363.06,'y':525.28,'z':98.362},28860:{'x':3246.57,'y':551.263,'z':58.6164}}
# Retain the longer-lived native composition while correcting the completed
# portal wait that withheld damage between trips.
PORTAL_TEAM=(1,4,6,7,9)


def approach_point(entry, position, record):
    point=POINTS.get(entry,position)
    if entry in (30449,30452) and not record.get('central_approach_reached'):
        center={'x':3228.6,'y':450.0,'z':59.63}
        if math.dist([position[k] for k in ('x','y','z')],list(center.values()))<6:
            record['central_approach_reached']=True
        else:return center
    if entry==30452 and not record.get('west_approach_reached'):
        if position['x']<3170 and position['y']>500 and position['z']>80:
            record['west_approach_reached']=True
        else:return POINTS[30449]
    return point


def lit(value): return manage.prep.lua_value(value)


def task_problems(actors):
    problems=[]
    for name,actor in actors.items():
        for role in ('sanctum_driver','sanctum_interrupts'):
            matching=[t for t in actor['tasks'] if t['name']==role]
            latest=max(matching,key=lambda t:t['id']) if matching else None
            if latest is None or latest['state'] not in ('new','running','waiting','paused'):
                problems.append({'character':name,'role':role,'latest':latest})
    return problems


def observed_tank_targets(actors,names,units):
    tanks={actors[n]['guid'] for n in names[:2]
           if combat_life(actors[n])=='ordinary_living' and actors[n]['combat'] and not actors[n].get('shifted_now')}
    return {u['guid']:u['target'] for u in units if u.get('target_observed')
            and u.get('target') in tanks and u.get('health',0)>0}


def sample(d):
    code=('local state={} for k,v in pairs(sanctum_state or {}) do if k~="attempts" then state[k]=v end end;'
          'return {guid=me.guid(),level=me.level(),alive=me.alive(),auras=units.auras(me.guid()),health=me.health(),power=me.power(),'
          'position=me.position(),combat=me.in_combat(),casting=me.casting(),moving=me.moving(),movement=me.movement(),shifted_now=units.has_aura(me.guid(),57620),'
          'now_ms=now(),speed=simulation_speed(),owner=sanctum_owner,driver=state,tasks=task.list()}')
    values=d.each(lambda n:d.observe_readonly(n,code)[0])
    lead=d.names[0]
    extra=d.lua(lead,'return {nearby=units.nearby(45),raw=units.scan(90),objects=objects.nearby(90)}')
    values[lead].update(extra)
    lab.write_json(d.directory/'sanctum-live.json',values)
    return values


def arm(d):
    source=(HERE/'party.lua').read_text()
    source_hash=hashlib.sha256(source.encode()).hexdigest()
    source_archive=HERE/'controller-sources';source_archive.mkdir(exist_ok=True)
    frozen=source_archive/(source_hash+'.lua')
    if frozen.exists() and hashlib.sha256(frozen.read_bytes()).hexdigest()!=source_hash:
        raise RuntimeError('Frozen controller evidence changed')
    if not frozen.exists():frozen.write_bytes(source.encode())
    current=d.status()
    if not current['live_verified']: raise RuntimeError('Ten living level80 raiders at8x must share the raid')
    path=d.directory/'sanctum-run.json'
    old=lab.read_json(path) if path.exists() else None
    claims=d.each(lambda n:d.lua(n,'return sanctum_owner'))
    owned_resume=bool(old and all(v==old['owner'] for v in claims.values()))
    campaign_resume=bool(old and old.get('names')==d.names and old.get('speed')==8)
    if owned_resume and old.get('source_sha256')==source_hash and not task_problems(current['characters']): return old
    if not owned_resume and any(v for v in claims.values()): raise RuntimeError('A different controller owns a raider')
    for n,a in current['characters'].items():
        active=[t for t in a['tasks'] if t['state'] in ('new','running','waiting','paused')]
        if active and (not owned_resume or a['combat'] or any(t['name'] not in ('sanctum_driver','sanctum_interrupts') for t in active)):
            raise RuntimeError(n+' has active tasks outside a quiet owned handoff')
    owner=old['owner'] if owned_resume else uuid.uuid4().hex
    roles={a['guid']:d.plan['roles'][n] for n,a in current['characters'].items()}
    record={'owner':owner,'started_at':datetime.now(timezone.utc).isoformat(),'started_wall_ms':time.time()*1000,
            'started_game_ms':current['characters'][d.names[0]]['now_ms'],'speed':8,'phase':'running','checkpoints':{},
            'source_sha256':source_hash,'source_path':str(frozen),'sdk_sha256':manage.SDK_HASH,
            'names':d.names,'before':current,'observations':[],'errors':[]}
    if old:
        lab.write_json(HERE/('previous-run-'+old['owner']+'-'+str(int(time.time()))+'.json'),old)
        if campaign_resume:
            record['started_wall_ms']=old['started_wall_ms'];record['started_game_ms']=old['started_game_ms'];record['started_at']=old['started_at']
            record['previous_windows']=old.get('previous_windows',[])+[{'window_end':old.get('window_end'),'source_sha256':old.get('source_sha256')}]
            record['checkpoints']=old.get('checkpoints',{})
            # A corpse run returns to the entrance. Route progress belongs to
            # the observed party position, not a prior controller window.
            if old.get('central_approach_reached') and current['characters'][d.names[0]]['position']['y']>=425:
                record['central_approach_reached']=True
    lab.write_json(path,record)
    for i,a in enumerate(d.agents):
        n=a['Char'];c={'owner':owner,'role':d.plan['roles'][n],'spec':a['Spec'],'index':i,'roles':roles,
            'main':i==0,'main_guid':current['characters'][d.names[0]]['guid'],'off_guid':current['characters'][d.names[1]]['guid'],
            'curse_primary_guid':current['characters']['Geraint']['guid'],
            'portal_team':i in PORTAL_TEAM,'portal_lead':i==1,'target':None,'boss':None,'boss_entry':None,'boss_engaged':False,'portal_release_guid':None,'portal_support_release_guid':None,'point':None,'advance':False,'hold':False,
            'observed_tank_targets':{},'end_at_ms':current['characters'][n]['now_ms']+24*3600000}
        d.lua(n,'if sanctum_owner and sanctum_owner~='+lit(owner)+' then error("already owned") end;task.stop("sanctum_driver");task.stop("sanctum_interrupts");sanctum_config='+lit(c)+';'+source+';return true')
    return record


def update(d,owner,values):
    body=';'.join('sanctum_config['+lit(k)+']='+lit(v) for k,v in values.items())
    return d.each(lambda n:d.lua(n,'if sanctum_owner~='+lit(owner)+' then error("owner changed") end;'+body+';return true'))


def brief(actors):
    return {n:{'alive':a['alive'],'combat_life':combat_life(a),'health':a['health'],'power':a['power'],'position':a['position'],'phase':a['driver'].get('phase'),'shifted':a['driver'].get('shifted'),'combat':a['combat'],
               'selected_target':a['driver'].get('selected_target'),'defensive_target_reason':a['driver'].get('defensive_target_reason'),
               'threat_observation':a['driver'].get('threat_observation'),'threat_victim':a['driver'].get('threat_victim'),
               'guardian_contact':a['driver'].get('guardian_contact'),
               'guardian_spacing':a['driver'].get('guardian_spacing'),'curse_request_count':len(a['driver'].get('curse_requests') or [])} for n,a in actors.items()}


def portal_barrier(actors,names,record):
    team=[names[i] for i in PORTAL_TEAM]
    if not all(combat_life(actors[n])=='ordinary_living' for n in team):
        record['portal_release_guid']=None;record['portal_support_release_guid']=None
        return {'portal_release_guid':None,'portal_support_release_guid':None}
    ready=[actors[n]['driver'].get('portal_ready') for n in team]
    if all(ready) and len({r['guid'] for r in ready})==1:
        if all(actors[n]['position']['map']==615 and math.dist([actors[n]['position'][k] for k in ('x','y','z')],[r['position'][k] for k in ('x','y','z')])<=4 for n,r in zip(team,ready)):
            guid=ready[0]['guid']
            if record.get('portal_release_guid')!=guid:
                record['portal_release_guid']=guid;record['portal_support_release_guid']=None
                record.setdefault('portal_barriers',[]).append({'guid':guid,'ready_game_ms':actors[names[0]]['now_ms'],'team':team})
    guid=record.get('portal_release_guid');tank=actors[names[1]]
    if guid and tank.get('shifted_now') and tank['driver'].get('portal_entering_guid')==guid:record['portal_support_release_guid']=guid
    return {'portal_release_guid':guid,'portal_support_release_guid':record.get('portal_support_release_guid')}


def run(d,seconds):
    from focus import choose_focus, next_pull, NativeKills
    record=arm(d);owner=record['owner'];ledger=NativeKills(d.event_directory(),record['started_wall_ms'],BOSSES)
    campaign_kills={int(entry):evidence for entry,evidence in record.get('checkpoints',{}).items() if int(entry) in BOSSES}
    record.pop('window_end',None);record['phase']='running'
    record['active_window']=uuid.uuid4().hex;record['window_started_wall_ms']=time.time()*1000
    target=None;seen=set();start=None;last_print=0
    wall_end=time.monotonic()+max(120,seconds/8*2+60)
    control_path=d.directory/'sanctum-control.json'
    reason='window';primary_error=None
    try:
        while time.monotonic()<wall_end:
            actors=sample(d);lead=actors[d.names[0]];now=lead['now_ms']
            if start is None: start=now;record['window_started_game_ms']=now
            if any(a['level']!=80 or a['speed']!=8 or a['owner']!=owner for a in actors.values()): raise RuntimeError('Roster, speed or ownership changed')
            failed=task_problems(actors)
            if failed: raise RuntimeError('Required native Lua controller task ended: '+repr(failed))
            dead=[n for n,a in actors.items() if not a['alive']]
            life={n:combat_life(a) for n,a in actors.items()}
            if not record.get('life_observations') or record['life_observations'][-1]['states']!=life:
                record.setdefault('life_observations',[]).append({'game_ms':now,'states':life,'native_alive':{n:a['alive'] for n,a in actors.items()}})
            if dead:
                if not record.get('death_observations') or record['death_observations'][-1]['names']!=dead: record.setdefault('death_observations',[]).append({'game_ms':now,'names':dead})
                if len(dead)==10: reason='full_wipe';break
            campaign_kills.update(ledger.poll());kills=campaign_kills;record['checkpoints']=kills
            entry=next((e for e in BOSSES if e not in kills),None)
            raw={u['guid']:u for u in lead.get('nearby',[]) if u.get('guid')}
            friend_guids={a['guid'] for a in actors.values()}
            engaged={g:u for g,u in raw.items() if u.get('alive') and u.get('target') in friend_guids}
            seen.update(engaged)
            if target:seen.add(target)
            target=choose_focus(target,raw,engaged,seen,ledger.guids)
            boss=next((u for u in lead.get('raw',[]) if u.get('entry')==entry and u.get('health',0)>0),None) if entry else None
            point=approach_point(entry,lead['position'],record)
            control=lab.read_json(control_path) if control_path.exists() else {}
            if control.get('hold_after_wall_ms') and time.time()*1000>=control['hold_after_wall_ms']:
                control={**control,'hold':True,'reason':'shared native window closing allowance'}
            if now-start>=seconds*1000:
                record.setdefault('progress_cap_reached_game_ms',now)
                control={**control,'hold':True,'reason':'game progress window closed to new pulls'}
            if control.get('point'):point=control['point']
            healthy=ready_for_pull(actors)
            together=all(math.dist([a['position'][k] for k in ('x','y','z')],[lead['position'][k] for k in ('x','y','z')])<27 and abs(a['position']['z']-lead['position']['z'])<4 for a in actors.values())
            if not target and not engaged and healthy and together and not lead['combat']:
                record['retreat_point']=dict(lead['position'])
            if not target and not engaged and healthy and together and now-start>10000 and not control.get('hold'):
                target,trash_approach=next_pull(raw,entry,lead['position']['z'])
                if trash_approach and (entry!=30449 or record.get('central_approach_reached')):point=trash_approach
                record['pull_policy']='clear_visible_same_floor_trash_before_dragon'
            quiet=not target and ordinary_party(actors) and all(not a['combat'] for a in actors.values())
            record.update(current_goal=BOSSES.get(entry,'complete'),latest=brief(actors),last_game_ms=now,last_observed_at=datetime.now(timezone.utc).isoformat())
            record['observations'].append({'game_ms':now,'goal':record['current_goal'],'target':target,'healthy':healthy,'together':together,'actors':brief(actors)})
            record['observations']=record['observations'][-320:]
            lab.write_json(d.directory/'sanctum-run.json',record)
            if not entry and quiet:record['phase']='bosses_cleared';reason='all_four_native_boss_kills';break
            if (now-start>=seconds*1000 or control.get('hold')) and quiet:reason='chat_hold' if control.get('hold') else 'window';break
            if now-last_print>15000:
                print(json.dumps({'game_elapsed':round((now-start)/1000,1),'goal':record['current_goal'],'kills':list(kills),'target':target,'healthy':healthy,'together':together,'party':{n:{'hp':a['health']['current'],'max':a['health']['max'],'phase':a['driver'].get('phase')} for n,a in actors.items()}}),flush=True);last_print=now
            advance=healthy and together and not target and not control.get('hold')
            portal_values=portal_barrier(actors,d.names,record)
            update(d,owner,{'target':target,'boss':boss['guid'] if boss else None,'boss_entry':entry,'boss_engaged':bool(boss and boss.get('target') in friend_guids),'observed_tank_targets':observed_tank_targets(actors,d.names,lead.get('raw',[])),'point':point,'retreat_point':record.get('retreat_point'),'hold':bool(control.get('hold')),'advance':advance,'advance_ready':advance,**portal_values})
            time.sleep(.25)
        else:raise TimeoutError('Owned raid wall watchdog expired')
    except Exception as e:
        primary_error=e
        record['errors'].append({'error':str(e),'at':datetime.now(timezone.utc).isoformat()});reason='error';raise
    finally:
        cleanup_error=None
        try:update(d,owner,{'target':None,'advance':False,'hold':True})
        except Exception as e:
            cleanup_error=e;record['errors'].append({'stage':'defensive_hold','error':str(e),'at':datetime.now(timezone.utc).isoformat()})
        record['window_end']=reason;lab.write_json(d.directory/'sanctum-run.json',record)
        print(json.dumps({'window_end':reason,'record':str(d.directory/'sanctum-run.json')}),flush=True)
        if cleanup_error is not None and primary_error is None:raise cleanup_error


def logout(d):
    r=lab.read_json(d.directory/'sanctum-run.json');a=sample(d)
    if not ordinary_party(a) or any(v['combat'] or v['owner']!=r['owner'] for v in a.values()): raise RuntimeError('Only the ordinary living quiet owned party may log out')
    lab.write_json(HERE/'final-native.json',a)
    d.each(lambda n:d.lua(n,'if sanctum_owner~='+lit(r['owner'])+' then error("owner changed") end;task.stop("sanctum_driver");combat.stop();spells.stop_casting();spells.stop_auto_repeat();return true'))
    d.stop()
    names=','.join("'"+n+"'" for n in d.names)
    r['saved_characters']=lab.sql('SELECT name,level,health,map,instance_id,online FROM acore_characters.characters WHERE name IN ('+names+');').splitlines()
    r['saved_achievements']=lab.sql('SELECT c.name,a.achievement FROM acore_characters.characters c JOIN acore_characters.character_achievement a ON a.guid=c.guid WHERE c.name IN ('+names+') AND a.achievement=1876;').splitlines()
    r['saved_instances']=lab.sql('SELECT id,map,difficulty,completedEncounters,data FROM acore_characters.instance WHERE map=615;').splitlines()
    from completion import saved_completion
    r['completion_evidence']=saved_completion(d.names,r['saved_characters'],r['saved_achievements'],r['saved_instances'],r['checkpoints'])
    r['logout_confirmed']=d.offline();r['phase']='complete' if r['logout_confirmed'] and r['completion_evidence']['passed'] else 'saved'
    lab.write_json(d.directory/'sanctum-run.json',r)
    print(json.dumps({'phase':r['phase'],'logout':r['logout_confirmed'],'achievements':r['saved_achievements']}))
