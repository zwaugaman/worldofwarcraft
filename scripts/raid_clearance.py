"""Clear the confirmed Naxx entrance pack before using the western kite bridge.

Uses only the selected realm's already-running, owned raid. Native combat is
bounded, and closing requires observed party idleness. It never kills by GM.
"""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import hashlib
import json
import math
from pathlib import Path
import time

import windows_lab as lab
from raid_concurrency import Raid
from raid_tactics import prepare_phase,lua_value

ENTRIES={15974,15975,15976}
ALREADY_CLEARED_GUARD='''
    if s.clearance and s.clearance.complete then
        s.done=true;s.ended_ms=now();s.reason="clearance_complete";return
    end
'''

HELPER=r'''
    local clearance_cursor=events.seq()
    local clearance_dead=c.confirmed_kills or {}
    local clearance_stable
    local clearance_return
    local function clearance_idle()
        if not me.alive() or me.in_combat() then return false end
        for _,guid in ipairs(c.roster) do
            local member=unit(guid)
            if not member or not member.alive or member.in_combat~=false then return false end
        end
        return true
    end
    local function clearance_route()
        local candidates={c.anchor,c.regroup_fallback or {x=3245.79,y=-3476.99}}
        s.clearance_route_checks={}
        local function finite(n) return type(n)=="number" and n==n and math.abs(n)<math.huge end
        local function near(a,b)
            return a and b and finite(a.x) and finite(a.y) and finite(a.z) and
                finite(b.x) and finite(b.y) and finite(b.z) and
                (a.x-b.x)^2+(a.y-b.y)^2+(a.z-b.z)^2<=.25
        end
        for _,candidate in ipairs(candidates) do
            if deadline-now()<100 then break end
            local origin=me.position()
            local requested={x=candidate.x,y=candidate.y,z=c.floor_z,map=533}
            local request=world.route({requested},{map=533})
            local remaining=deadline-now()
            if remaining<100 then
                s.clearance_route_checks[#s.clearance_route_checks+1]={requested=requested,request=request,
                    accepted=false,reason="phase_deadline"}
                break
            end
            local outcome=await(request,math.min(10,remaining/1000))
            local data=outcome and outcome.data or {}
            local points=data.waypoints or {}
            local current=me.position()
            local valid=outcome and outcome.ok==true and data.status=="verified" and data.completed_legs==1 and
                #points>0 and #points<=8192 and origin.map==533 and data.from and data.from.map==533 and
                current.map==533 and near(origin,data.from) and near(origin,current) and now()<deadline and clearance_idle()
            for _,point in ipairs(points) do
                if point.map~=533 or not finite(point.x) or not finite(point.y) or not finite(point.z) or
                        math.abs(point.z-c.floor_z)>1.25 then valid=false end
            end
            local endpoint=points[#points]
            if not endpoint or not finite(endpoint.x) or not finite(endpoint.y) or not finite(endpoint.z) then valid=false
            elseif ((endpoint.x-requested.x)^2+(endpoint.y-requested.y)^2+(endpoint.z-requested.z)^2)>1.5625 then valid=false end
            s.clearance_route_checks[#s.clearance_route_checks+1]={requested=requested,outcome=outcome,accepted=valid==true}
            if valid then return {x=endpoint.x,y=endpoint.y,z=endpoint.z} end
        end
        error("No verified dry regroup route")
    end
    local function clearance_boss()
        while now()<deadline do
            local ceiling=events.seq()
            for _,event in ipairs(events.query{since=clearance_cursor,types={"kill","party_kill"},limit=50}) do
                local victim=(event.data or {}).victim
                if victim and victim.guid then clearance_dead[victim.guid]={source="native kill event",event=event} end
                clearance_cursor=math.max(clearance_cursor,event.seq)
            end
            clearance_cursor=math.max(clearance_cursor,ceiling)
            local encounter=unit(c.encounter_boss)
            if encounter and (encounter.health~=encounter.max_health or encounter.in_combat==true) then
                error("Anub changed during entrance clearance")
            elseif not encounter or encounter.in_combat==nil then
                s.clearance_encounter_unknown=(s.clearance_encounter_unknown or 0)+1
            end
            local unknown=false
            for _,guid in ipairs(c.targets) do
                local u=unit(guid)
                if u and u.alive then
                    clearance_dead[guid]=nil
                    c.boss=guid;clearance_stable=nil
                    return units.get(guid)
                elseif u and u.health==0 then clearance_dead[guid]=clearance_dead[guid] or {source="observed native zero health"}
                elseif not clearance_dead[guid] then unknown=true end
            end
            for _,u in ipairs(creatures(100)) do
                if u.alive and u.in_combat and c.additional_entries[tostring(u.entry)] then
                    c.boss=u.guid;clearance_stable=nil;return units.get(u.guid)
                end
            end
            local idle=clearance_idle()
            s.clearance={dead=clearance_dead,unknown=unknown,party_idle=idle,observed_ms=now()}
            if not unknown and idle then
                if not clearance_return then
                    local destination=clearance_route()
                    clearance_return={request=move.to(destination.x,destination.y,destination.z),started_ms=now(),destination=destination}
                    record({at_ms=now(),op="clearance_regroup_requested",request_id=clearance_return.request.id,
                        destination=destination})
                end
                local progress=result(clearance_return.request.id)
                local position=me.position()
                local destination=clearance_return.destination
                local arrived=progress and progress.ok and (position.x-destination.x)^2+(position.y-destination.y)^2<=16
                    and math.abs(position.z-c.floor_z)<=1.25 and not me.moving()
                s.clearance.regroup={outcome=progress,position=position,verified=arrived==true}
                if progress and progress.ok==false then error("Clearance regroup failed") end
                if arrived and encounter and encounter.in_combat==false and encounter.health==encounter.max_health then
                    clearance_stable=clearance_stable or now()
                    if now()-clearance_stable>=1000 then s.clearance.complete=true;return nil end
                else clearance_stable=nil end
            else clearance_stable=nil end
            -- Keep support alive while native combat flags settle; never stop
            -- defenders just because the last selected creature disappeared.
            if c.role=="Healer" and not me.moving() then
                local patient=lowest_friend()
                if patient and fraction(patient)<.85 then
                    cast(class=="paladin" and "Holy Light" or class=="priest" and "Flash Heal" or "Nourish",patient.guid)
                end
            end
            wait(.15)
        end
        error("entrance clearance ended without verified safe closing")
    end
'''


def clearance_source(source):
    marker='    s.initial={health=me.health()'
    if source.count(marker)!=1 or source.count('boss=boss_observation()')<3:
        raise ValueError('Controller source changed; clearance overlay requires review')
    source=source.replace('boss=boss_observation()','boss=clearance_boss()')
    initial='    local boss=clearance_boss()'
    if source.count(initial)!=1:
        raise ValueError('Controller initial observation changed; clearance requires review')
    source=source.replace(initial,initial+'\n'+ALREADY_CLEARED_GUARD,1)
    return source.replace(marker,HELPER+'\n'+marker)


def targets_from_scan(scan,confirmed_kills=None,prior_targets=()):
    if scan is None:raise RuntimeError('Creature origin is unknown')
    confirmed_kills=confirmed_kills or {}
    targets=[]
    for u in scan:
        if u.get('entry') not in ENTRIES:continue
        p=u.get('position')
        proof=confirmed_kills.get(u.get('guid')) or {}
        event=proof.get('event') or {};victim=(event.get('data') or {}).get('victim') or {}
        killed=event.get('type') in ('kill','party_kill') and victim.get('guid')==u.get('guid') and victim.get('entry')==u.get('entry')
        if (u.get('health') is None and not killed) or not p or not u.get('max_health'):raise RuntimeError('Entrance creature observation is incomplete')
        # The second Carrion Spinner patrols beyond 40yd from this anchor.
        # Include its observed western extent and require all four identities.
        if ((u.get('health') or 0)>0 or killed) and math.hypot(p['x']-3218.37,p['y']+3476.17)<50:targets.append(u)
    known={u['guid'] for u in targets}
    observed={u.get('guid') for u in scan}
    for guid in prior_targets:
        event=(confirmed_kills.get(guid) or {}).get('event') or {}
        victim=(event.get('data') or {}).get('victim') or {}
        if guid not in known and guid not in observed and event.get('type') in ('kill','party_kill') and victim.get('guid')==guid and victim.get('entry') in ENTRIES:
            targets.append({'guid':guid,'entry':victim['entry'],'distance':0,
                'observation':'native kill of exact prior owned target; object no longer cached'})
    if len({u['guid'] for u in targets})!=4 or {u['entry'] for u in targets}!=ENTRIES:
        raise RuntimeError('Expected all four entrance elites; partial/absent pack requires retained kill evidence')
    return sorted(targets,key=lambda u:(u['entry']!=15976,u['distance']))


def observe(raid):
    return raid.each(lambda a:raid.lua(a['Char'],
        'return {guid=me.guid(),alive=me.alive(),combat=me.in_combat(),health=me.health(),position=me.position(),tasks=task.list()}'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instance',default='default',type=lab.instance_name)
    args=parser.parse_args();lab.select_instance(args.instance)
    raid=Raid(args.instance)
    directory=lab.LAB/'raid-clearance'/datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S');directory.mkdir(parents=True)
    base=(lab.ROOT/'scripts/anubrekhan_tactics.lua').read_text()
    source=clearance_source(base)
    phase=(lab.ROOT/'scripts/anubrekhan_phases.lua').read_text()
    source='anubrekhan_phase_policy=(function() '+phase+' end)();'+source
    (directory/'controller.lua').write_text(source)
    driver=(lab.ROOT/'scripts/raid_entrance_clear.lua').read_text()
    control=(lab.ROOT/'scripts/raid_prepare_control.lua').read_text()
    (directory/'driver.lua').write_text(driver)
    (directory/'control.lua').write_text(control)
    raid.source_scripts={'raid_entrance_clear.lua':driver,'raid_prepare_control.lua':control}
    report={'instance':raid.name,'scope':'native pre-pull entrance clearance','controller_sha256':hashlib.sha256(source.encode()).hexdigest(),
        'boss_kill_claimed':False,'started_wall_ms':int(time.time()*1000)}
    with lab.file_lock(lab.LAB/'.operation.lock',timeout=15):
        try:
            before=observe(raid);report['before']=before
            if any(not v['alive'] or v['combat'] for v in before.values()):raise RuntimeError('Clearance requires idle living owned actors')
            lead=raid.actors[0]['Char'];off=raid.actors[1]['Char']
            boss=raid.lua(lead,'return units.observe('+lua_value(raid.state['boss_guid'])+')')
            report['encounter_before']=boss
            if not boss or boss.get('health')!=boss.get('max_health') or boss.get('unit_flags') is None or int(boss['unit_flags'])&0x80000:
                raise RuntimeError('Anub must remain fresh and out of combat')
            kills=raid.lua(lead,'return events.query{types={"kill","party_kill"},last=50}')
            confirmed={}
            for event in kills or []:
                victim=(event.get('data') or {}).get('victim') or {}
                if event.get('type') in ('kill','party_kill') and victim.get('entry') in ENTRIES and victim.get('guid'):
                    confirmed[victim['guid']]={'source':'native kill credit in this active SDK session','event':event}
            prior=raid.lua(lead,'return concurrency_probe_config and concurrency_probe_config.targets or {}')
            targets=targets_from_scan(raid.lua(lead,'return units.scan(140)'),confirmed,prior or ());report['targets']=targets
            report['prior_kill_evidence']=confirmed
            roster=[v['guid'] for v in before.values()]
            raw_checks=raid.each(lambda a:raid.lua(a['Char'],'local unknown={} for _,g in ipairs('+lua_value(roster)+') do '
                'local u=units.observe(g);if not u or u.health==nil or u.max_health==nil or not u.position or u.unit_flags==nil then '
                'unknown[#unknown+1]=g end end;return {unknown=unknown}'))
            report['raw_roster_checks']=raw_checks
            if any(v.get('unknown') for v in raw_checks.values()):raise RuntimeError('Party closing observations are incomplete before clearance')
            configs={}
            for index,a in enumerate(raid.actors):
                name=a['Char'];anchor={'x':3245.79+(index%2*2-1)*3,'y':-3476.99+(index//2-2)*3}
                configs[name]={'role':raid.roles[name],'main':name==lead,'go':True,'seconds':180,
                    'boss':targets[0]['guid'],'targets':[u['guid'] for u in targets],
                    'confirmed_kills':{u['guid']:confirmed[u['guid']] for u in targets if u['guid'] in confirmed and not u.get('health',0)},
                    'encounter_boss':raid.state['boss_guid'],'main_guid':before[lead]['guid'],'off_guid':before[off]['guid'],
                    'roster':roster,
                    'additional_entries':{'15974':True,'15975':True,'15976':True,'15966':True,'16486':True},
                    'anchor':anchor,'regroup_fallback':{'x':3245.79,'y':-3476.99},'tank_anchor':{'x':3245.79,'y':-3476.99},'floor_z':287.1,'kite':[anchor,anchor],
                    'melee_approach':3,'melee_hold':5,'offtank_assist':True,'controller_source':source}
            lab.write_json(directory/'preflight.json',report)
            states=prepare_phase(raid,configs,directory,'clearance-actions',game_seconds=195,driver='raid_entrance_clear.lua')
            after=observe(raid);report['after']=after
            report['encounter_after']=raid.lua(lead,'return units.observe('+lua_value(raid.state['boss_guid'])+')')
            complete=all(v.get('state',{}).get('clearance',{}).get('complete') for v in states.values())
            if not complete or any(not v['alive'] or v['combat'] for v in after.values()):raise RuntimeError('Native safe closing was not confirmed')
            b=report['encounter_after']
            if not b or b.get('health')!=boss['health'] or int(b.get('unit_flags',0))&0x80000:raise RuntimeError('Encounter changed during clearance')
            report['passed']=True
        except BaseException as error:
            report['passed']=False;report['error']=repr(error)
            # End the exact owned preparation before any slow diagnostics. A
            # different phase/controller is never adopted for extraction.
            ownership=directory/'clearance-actions-ownership.json'
            if ownership.exists():
                token=lab.read_json(ownership)['owner'];report['extraction']={}
                for a in raid.actors:
                    name=a['Char']
                    try:
                        guard=raid.lua(name,'local p=raid_prepare_claim or raid_prepare_last_cleanup; '
                            'if not p or p.owner~='+lua_value(token)+' then return false end; '
                            'for _,t in ipairs(task.list()) do if t.state~="done" and t.state~="failed" and t.state~="stopped" then return false end end;return true')
                        if guard:report['extraction'][name]=raid.soap('teleport name '+name+' Stormwind')
                        else:report['extraction'][name]={'skipped':'ownership or active-task guard'}
                    except Exception as e:report['extraction'][name]={'error':str(e)}
        finally:
            report['ended_wall_ms']=int(time.time()*1000);lab.write_json(directory/'report.json',report)
    print(json.dumps({'passed':report.get('passed'),'error':report.get('error'),'report':str(directory/'report.json')},indent=2),flush=True)
    if not report.get('passed'):raise SystemExit(1)


if __name__=='__main__':main()
