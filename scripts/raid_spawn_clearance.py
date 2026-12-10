"""Persisted clearance for an encounter's explicit forced-pull creature types."""
import math,time
from raid_saved_clearance import _query


def _scope(spawn_ids,bounds):
    ids=None
    if spawn_ids is not None:
        if not isinstance(spawn_ids,(list,tuple,set,frozenset)) or not spawn_ids or any(type(i) is not int or not 0<i<2**32 for i in spawn_ids):
            raise ValueError('Explicit positive native static spawn IDs required')
        ids=set(spawn_ids)
    if bounds is not None:
        if not isinstance(bounds,dict) or set(bounds)!={'x','y','z'}:raise ValueError('Complete x/y/z clearance bounds required')
        for pair in bounds.values():
            if not isinstance(pair,(list,tuple)) or len(pair)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in pair) or pair[0]>pair[1]:raise ValueError('Finite ordered clearance bounds required')
    return ids


def native_death_index(native_death_events,now_ms,entries,*,maximum_age_ms=300000):
    """Exact recent native deaths; caller must establish lifecycle/respawn scope."""
    if type(maximum_age_ms)not in(int,float)or not math.isfinite(maximum_age_ms)or not 0<maximum_age_ms<=3600000:raise ValueError('Positive bounded native death window required')
    expected=set(entries)
    deaths={}
    for row in native_death_events or []:
        event=row.get('event') if isinstance(row,dict) else None
        if not isinstance(event,dict) or event.get('type')not in('kill','party_kill'):continue
        data=event.get('data');victim=data.get('victim')if isinstance(data,dict)else None
        if not isinstance(victim,dict):continue
        stamp=event.get('game_t');guid=victim.get('guid')
        if not isinstance(guid,str)or not guid or type(stamp)not in(int,float)or not math.isfinite(stamp)or not 0<=now_ms-stamp<=maximum_age_ms:continue
        if victim.get('entry')not in expected:continue
        if guid not in deaths or stamp>deaths[guid]['event']['game_t']:deaths[guid]=row
    return deaths


def audit_spawn_clearance(rows,now_ms,entries,minimum_remaining_seconds=0,units=None,*,spawn_ids=None,bounds=None,native_death_events=None,native_death_window_seconds=300,minimum_respawn_delay_seconds=None):
    selected=_scope(spawn_ids,bounds)
    if type(now_ms) not in (int,float) or not math.isfinite(now_ms) or now_ms<0:
        raise ValueError('Observed native game clock required')
    if type(minimum_remaining_seconds) not in (int,float) or not math.isfinite(minimum_remaining_seconds) or minimum_remaining_seconds<0:
        raise ValueError('Finite nonnegative game horizon required')
    expected=set(entries);horizon=now_ms/1000+minimum_remaining_seconds
    if type(native_death_window_seconds)not in(int,float)or not math.isfinite(native_death_window_seconds)or not 0<native_death_window_seconds<=3600:raise ValueError('Positive bounded native death evidence window required')
    if native_death_window_seconds>300 and(type(minimum_respawn_delay_seconds)not in(int,float)or not math.isfinite(minimum_respawn_delay_seconds)or minimum_respawn_delay_seconds<=native_death_window_seconds):raise ValueError('Extended death evidence requires a strictly longer native minimum respawn delay')
    result={'passed':False,'clock':'observed_game_ms_after_sql','now_ms':now_ms,'minimum_remaining_seconds':minimum_remaining_seconds,'horizon_game_seconds':horizon,'entries':sorted(expected),'spawns':[],'contradictions':[],'native_corpse_witnesses':[],
            'qualification':'Persisted instance respawn gate plus current-cache contradictions; not complete live visibility'}
    seen=set();ids=set();valid=bool(rows);shape_valid=bool(rows)
    for raw in rows:
        try:
            spawn,entry=int(raw[0]),int(raw[1]);respawn=None if raw[2] in (None,'NULL','') else int(raw[2])
        except (TypeError,ValueError,IndexError):valid=False;shape_valid=False;continue
        if spawn<=0 or spawn in ids or entry not in expected or selected is not None and spawn not in selected:valid=False;shape_valid=False
        ids.add(spawn);seen.add(entry)
        row={'spawn_id':spawn,'entry':entry,'respawn_game_seconds':respawn,'remaining_game_seconds':None if respawn is None else respawn-now_ms/1000,'passed':respawn is not None and respawn>horizon}
        result['spawns'].append(row);valid=valid and row['passed']
    valid=valid and seen==expected
    if selected is not None:valid=valid and ids==selected
    complete=shape_valid and seen==expected and (selected is None or ids==selected) and all(r['respawn_game_seconds'] is not None for r in result['spawns'])
    result.update(required_remaining_game_seconds=minimum_remaining_seconds,
                  respawn_times_complete=bool(complete),
                  earliest_remaining_game_seconds=min(r['remaining_game_seconds'] for r in result['spawns']) if complete else None)
    result.update(selected_spawn_ids=None if selected is None else sorted(selected),contradiction_bounds=bounds)
    if not isinstance(units,list):result['scan_unknown']=True;valid=False
    result.update(native_death_window_seconds=native_death_window_seconds,minimum_respawn_delay_seconds=minimum_respawn_delay_seconds)
    deaths=native_death_index(native_death_events,now_ms,expected,maximum_age_ms=native_death_window_seconds*1000)
    for u in units or []:
        if not isinstance(u,dict) or u.get('entry') not in expected:continue
        if bounds is not None:
            p=u.get('position') or {}
            known=all(type(p.get(k)) in (int,float) and math.isfinite(p[k]) for k in bounds)
            if known and any(not low<=p[k]<=high for k,(low,high) in bounds.items()):continue
        health=u.get('health')
        witness=deaths.get(u.get('guid'))
        # A fresh exact native death plus future saved respawns can identify a
        # recreated corpse whose zero health word was omitted. Retain missing
        # health as missing, and never override observed positive/invalid life.
        if health is None and u.get('kind')=='creature'and witness and witness['event']['data']['victim'].get('entry')==u.get('entry'):
            result['native_corpse_witnesses'].append({'unit':u,'native_death':witness,'age_game_ms':now_ms-witness['event']['game_t']})
        elif type(health) not in (int,float) or not math.isfinite(health) or health!=0:
            result['contradictions'].append(u);valid=False
    result['passed']=bool(valid)
    return result


def require_spawn_clearance(raid,bound_instance,entries,minimum_remaining_seconds=0,*,spawn_ids=None,bounds=None,native_death_events=None,native_death_window_seconds=300):
    if type(native_death_window_seconds)not in(int,float)or not math.isfinite(native_death_window_seconds)or not 0<native_death_window_seconds<=3600:raise ValueError('Positive bounded native death evidence window required')
    selected=_scope(spawn_ids,bounds)
    entries=sorted(set(entries))
    if type(bound_instance) is not int or bound_instance<=0 or not entries or any(type(e) is not int or not 0<e<2**32 for e in entries):
        raise ValueError('Explicit instance and positive creature entry IDs required')
    previous=raid.io_deadline;raid.io_deadline=min(previous or float('inf'),time.monotonic()+20);provenance=[]
    try:
        sql=('SELECT c.guid,c.id,r.respawnTime FROM wowbench.creature_spawn c '
             'LEFT JOIN acore_characters.creature_respawn r ON r.guid=c.guid AND r.mapId=c.map AND r.instanceId='+str(bound_instance)+
             ' WHERE c.map=533 AND c.id IN ('+','.join(str(e) for e in entries)+')'+
             ('' if selected is None else ' AND c.guid IN ('+','.join(str(i) for i in sorted(selected))+')')+' ORDER BY c.guid')
        rows=_query(raid,sql,provenance)
        minimum_delay=None;delays=None
        if native_death_window_seconds>300:
            delays=_query(raid,'SELECT c.guid,c.spawntimesecs FROM acore_world.creature c JOIN wowbench.creature_spawn s ON s.guid=c.guid WHERE s.map=533 AND s.id IN ('+','.join(str(e)for e in entries)+')'+(''if selected is None else' AND c.guid IN ('+','.join(str(i)for i in sorted(selected))+')')+' ORDER BY c.guid',provenance)
            if {int(v[0])for v in delays}!={int(v[0])for v in rows}:raise RuntimeError('Complete installed respawn-delay scope required for extended corpse evidence')
            minimum_delay=min(int(v[1])for v in delays)
        native=raid.lua(raid.actors[0]['Char'],'local scan=units.scan(300);return {position=me.position(),scan=scan,now_ms=now()}')
        if native.get('position',{}).get('map')!=533:raise RuntimeError('Saved room clearance requires an observed map533 actor')
        report=audit_spawn_clearance(rows,native['now_ms'],entries,minimum_remaining_seconds,native.get('scan'),spawn_ids=selected,bounds=bounds,native_death_events=native_death_events,native_death_window_seconds=native_death_window_seconds,minimum_respawn_delay_seconds=minimum_delay)
        report.update(bound_instance=bound_instance,realm=raid.name,provenance=provenance,native_observation=native,query=sql,native_respawn_delay_rows=delays)
    finally:raid.io_deadline=previous
    if not report['passed']:
        error=RuntimeError('Forced-pull room clearance not verified for the encounter horizon')
        error.clearance_evidence=report;raise error
    return report
