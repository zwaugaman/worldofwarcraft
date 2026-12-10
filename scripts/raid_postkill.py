"""Loot an earned boss corpse while the encounter's exact defensive workers remain owned."""
from __future__ import annotations
import time
import math
from raid_tactics import lua_value
from raid_concurrency import GameDeadline

CORPSE_LUA=r'''return function(corpse,boss,proof)
 local evidence={source="unit_object_cache",native_death=proof,observed=corpse}
 if type(corpse)~="table" or corpse.guid~=boss or type(corpse.position)~="table" then return false,evidence end
 for _,k in ipairs({"x","y","z"}) do
  local v=corpse.position[k]
  if type(v)~="number" or v~=v or math.abs(v)==math.huge then return false,evidence end
 end
 if corpse.health==0 then evidence.kind="observed_zero_health";return true,evidence end
 local flags=corpse.dynamic_flags
 local lootable=type(flags)=="number" and flags==flags and flags>=0 and flags<4294967296 and math.floor(flags)%2==1
 if corpse.health==nil and type(proof)=="table" and proof.guid==boss and proof.entry==corpse.entry and lootable
  and (proof.source=="recorded_native_party_kill" or proof.source=="recorded_native_kill") then
  evidence.kind="recorded_native_death_and_current_lootable_flag"
  evidence.health_observed=false;return true,evidence
 end
 return false,evidence
end'''

def native_corpse_proof(native_kill,boss):
    """Caller supplies its realm-bound native kill; unknown health stays unknown."""
    if native_kill is None:return None
    event=native_kill.get('event') if isinstance(native_kill,dict) else None
    data=event.get('data') if isinstance(event,dict) else None
    victim=data.get('victim') if isinstance(data,dict) else None
    stamp=event.get('t') if isinstance(event,dict) else None
    if (not isinstance(victim,dict) or event.get('type') not in ('kill','party_kill')
            or victim.get('guid')!=boss or type(victim.get('entry')) is not int or victim['entry']<=0
            or type(stamp) not in (int,float) or not math.isfinite(stamp) or stamp<=0):
        raise ValueError('Matching native boss kill identity and wall timestamp required')
    return {'guid':boss,'entry':victim['entry'],'source':'recorded_native_'+event['type'],
            'wall_ms':stamp,'game_ms':event.get('game_t'),'file':native_kill.get('file')}

def settle_extracted_survivors(raid,names,owner,*,hazard_spells=(),minimum_health_fraction=.95,game_seconds=35,wall_seconds=None):
    """Retain owned recovery workers after extraction; existing deaths stay explicit.

    Caller first enables its driver's recovery mode. This function only reads
    native state. It neither resurrects nor cancels effects, moves or stops tasks.
    An error is returned as evidence so it cannot replace the combat failure.
    """
    q=lua_value(owner);report={'owner':owner,'kind':'bounded native survivor settling after failed combat','samples':[]}
    try:
        start=time.monotonic();window=None;stable=None;initial_dead=None;wall_limit=math.inf if wall_seconds is None else wall_seconds
        while time.monotonic()-start<wall_limit:
            rows=raid.each(lambda a:raid.lua(a['Char'],'local c=raid_prepare_claim;if not c or c.owner~='+q+' then error("Extraction owner changed") end;return {alive=me.alive(),combat=me.in_combat(),health=me.health(),auras=me.auras(),now_ms=now(),speed=simulation_speed(),tasks=task.list(),owned_ids=c.task_ids}'))
            if set(rows)!=set(names):raise RuntimeError('Incomplete extracted roster')
            now=min(v['now_ms'] for v in rows.values());speed=next(iter(rows.values()))['speed']
            if window is None:
                window=GameDeadline(now,game_seconds,speed,'extracted survivors')
                if wall_seconds is None:wall_limit=max(15,game_seconds/max(.1,speed)*2+10)
            dead={n for n,v in rows.items() if v.get('alive') is False}
            if initial_dead is None:initial_dead=dead;report['initial_dead']=sorted(dead)
            report['new_deaths']=sorted(dead-initial_dead);report['all_dead']=len(dead)==len(names)
            survivors={n:v for n,v in rows.items() if n not in dead}
            issues=closing_issues(survivors,hazard_spells=hazard_spells,minimum_health_fraction=minimum_health_fraction)
            for n,row in survivors.items():
                ids=row.get('owned_ids') or [];tasks={t['id']:t for t in row.get('tasks') or []}
                if not ids or any(i not in tasks or tasks[i]['state'] in ('failed','done','stopped') for i in ids):
                    raise RuntimeError(n+': recovery worker ended')
            report['samples'].append({'now_ms':now,'alive':sorted(survivors),'issues':issues})
            report['samples']=report['samples'][-120:];report['endpoint']=rows
            if not issues:
                stable=now if stable is None else stable
                if now-stable>=1000:
                    report['settled']=True;report['passed']=not report['new_deaths'] and not report['all_dead'];return report
            else:stable=None
            if window.expired(now):raise TimeoutError('Extracted survivors did not settle within game budget')
            time.sleep(.2)
        raise TimeoutError('Extracted survivor wall deadline')
    except Exception as error:
        report['passed']=False;report['error']=repr(error);return report

LOOT_LUA=r'''local claim=raid_prepare_claim
if not claim or claim.owner~=OWNER then error('Post-kill owner mismatch') end
if claim.loot_task_id then return {id=claim.loot_task_id,reused=true} end
claim.loot_state={rolls={},pending=0}
local state=claim.loot_state
local id=task.spawn('guarded_earned_loot',function()
 local deadline=now()+65000;local seen={}
 if me.guid()==LEADER then
  local corpse=units.observe(BOSS)
  local inspect_corpse=(function()
CORPSE_MODULE
  end)()
  local supported,evidence=inspect_corpse(corpse,BOSS,NATIVE_DEATH)
  state.corpse_evidence=evidence
  if not supported then error('Exact dead boss not observed') end
  local at=me.position();local p=corpse.position
  if math.sqrt((at.x-p.x)^2+(at.y-p.y)^2+(at.z-p.z)^2)>4 then
   state.approach=act.approach{unit=BOSS,range=3,timeout=15}
   if not state.approach.ok then error('Corpse approach failed') end
  end
  state.loot=await(items.loot(BOSS),8);state.opened_ms=now()
  if not state.loot.ok then error('Native corpse loot failed') end
 end
 while now()<deadline do
  local pending=items.rolls() or {};state.pending=#pending
  for _,roll in ipairs(pending) do if not seen[roll.roll] then
   seen[roll.roll]=true;local choice='pass'
   for _,value in ipairs(roll.choices or {}) do if value=='greed' then choice='greed' end end
   local request=items.roll(roll.roll,choice)
   state.rolls[#state.rolls+1]={roll=roll.roll,item=roll.item,choice=choice,request_id=request.id,result=await(request,5)}
  end end
  state.scanned_ms=now();wait(.1)
 end
 state.done=true
end)
claim.loot_task_id=id;claim.task_ids[#claim.task_ids+1]=id
return {id=id}
'''
LOOT_LUA=LOOT_LUA.replace('CORPSE_MODULE',CORPSE_LUA)

def closing_issues(rows,*,hazard_spells=(),minimum_health_fraction=0):
    """Fresh own-player state, separate from NPC disappearance/combat flags."""
    if type(minimum_health_fraction) not in (int,float) or not math.isfinite(minimum_health_fraction) or not 0<=minimum_health_fraction<=1:
        raise ValueError('Closing health fraction must be finite in0..1')
    issues=[]
    for name,row in rows.items():
        if row.get('alive') is not True:issues.append({'character':name,'reason':'not_living'})
        if row.get('combat') is not False:issues.append({'character':name,'reason':'combat_or_unknown'})
        if hazard_spells:
            auras=row.get('auras')
            if auras=={}:auras=[]
            if not isinstance(auras,list):issues.append({'character':name,'reason':'auras_unknown'})
            else:
                for aura in auras:
                    if isinstance(aura,dict) and aura.get('spell') in hazard_spells:
                        issues.append({'character':name,'reason':'remaining_encounter_aura','spell':aura['spell']})
        if minimum_health_fraction:
            hp=row.get('health') or {};current,maximum=hp.get('current'),hp.get('max')
            if (type(current) not in (int,float) or type(maximum) not in (int,float)
                    or not math.isfinite(current) or not math.isfinite(maximum) or maximum<=0 or current>maximum or current/maximum<minimum_health_fraction):
                issues.append({'character':name,'reason':'health_not_ready','health':hp})
    return issues

def guarded_loot(raid,names,owner,boss,leader_guid,*,wall_seconds=75,hazard_spells=(),minimum_health_fraction=0,native_kill=None):
    """Caller retains encounter lock/ownership and must close safely before stopping guards."""
    q=lua_value(owner);report={'kind':'earned native loot with existing defensive workers active','owner':owner,'boss':boss,'starts':{},'states':{}}
    try:
        report['native_death']=native_corpse_proof(native_kill,boss)
        start=time.monotonic();stable=None
        def snapshot():
            return raid.each(lambda a:raid.lua(a['Char'],'local c=raid_prepare_claim;if not c or c.owner~='+q+' then error("Post-kill owner changed") end;return {alive=me.alive(),combat=me.in_combat(),now_ms=now(),health=me.health(),auras=me.auras(),loot=c.loot_state,tasks=task.list(),owned_ids=c.task_ids,loot_id=c.loot_task_id}'))
        if hazard_spells or minimum_health_fraction:
            report['preflight']=snapshot()
            report['preflight_issues']=closing_issues(report['preflight'],hazard_spells=hazard_spells,minimum_health_fraction=minimum_health_fraction)
            if report['preflight_issues']:raise RuntimeError('Closing hazards/health remain unresolved before loot')
        for name in [n for n in names if n!='Garwin']+['Garwin']:
            code=LOOT_LUA.replace('CORPSE_MODULE',CORPSE_LUA).replace('NATIVE_DEATH',lua_value(report['native_death'])).replace('OWNER',q).replace('BOSS',lua_value(boss)).replace('LEADER',lua_value(leader_guid))
            report['starts'][name]=raid.lua(name,code)
        while time.monotonic()-start<wall_seconds:
            report['states']=snapshot()
            if set(report['states'])!=set(names):raise RuntimeError('Incomplete owned closing roster')
            report['closing_issues']=closing_issues(report['states'],hazard_spells=hazard_spells,minimum_health_fraction=minimum_health_fraction)
            if report['closing_issues']:raise RuntimeError('Closing hazards/health or death during guarded loot')
            for name,row in report['states'].items():
                if not row['alive']:raise RuntimeError(name+': death during guarded loot')
                tasks={t['id']:t for t in row['tasks']}
                for id in row['owned_ids']:
                    t=tasks.get(id)
                    if not t or t['state'] in ('failed','stopped') or id!=row['loot_id'] and t['state']=='done':
                        raise RuntimeError(name+': required loot/defensive worker ended')
            opened=report['states']['Garwin']['loot'].get('opened_ms')
            ready=opened and report['states']['Garwin']['loot'].get('loot',{}).get('ok') is True
            ready=ready and all(row['loot'].get('scanned_ms',0)>=opened+3000 and row['loot'].get('pending')==0 and all(r['result'].get('ok') is True for r in row['loot'].get('rolls',[])) for row in report['states'].values())
            if ready:
                stable=stable or time.monotonic()
                if time.monotonic()-stable>=2:
                    report['passed']=True;return report
            else:stable=None
            time.sleep(.2)
        raise TimeoutError('Guarded loot did not settle within its bounded window')
    except BaseException as error:
        report['passed']=False;report['error']=repr(error)
        error.loot_evidence=report
        raise
