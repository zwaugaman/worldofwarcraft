"""Read-only companion placement evidence; a raw cache pose is not server truth."""
import math,time

OBSERVE='''local id=me.pet();return {guid=me.guid(),alive=me.alive(),combat=me.in_combat(),position=me.position(),pet_guid=id,pet=pet.info(),unit=id and units.observe(id),now_ms=now(),speed=simulation_speed(),claim_owner=raid_prepare_claim and raid_prepare_claim.owner,config_owner=naxx_config and naxx_config.owner}'''


def audit_companion_placement(observations, *, maximum_distance=20, maximum_vertical_gap=3):
    for value in (maximum_distance,maximum_vertical_gap):
        if type(value) not in (int,float) or not math.isfinite(value) or value<=0:
            raise ValueError('Positive finite companion placement limits required')
    report={'passed':True,'source':'typed owner pose plus raw observed pet object; no independent server-pose claim',
            'maximum_distance':maximum_distance,'maximum_vertical_gap':maximum_vertical_gap,'characters':{}}
    def point(value):
        return isinstance(value,dict) and all(type(value.get(k)) in (int,float) and math.isfinite(value[k]) for k in 'xyz')
    for name,observation in observations.items():
        row={'passed':False,'observation':observation};report['characters'][name]=row
        if not isinstance(observation,dict):row['reason']='observation_unknown';continue
        owner=observation.get('position');pet=observation.get('pet');unit=observation.get('unit')
        if not isinstance(pet,dict) or not isinstance(unit,dict) or not pet.get('guid') or unit.get('guid')!=pet['guid']:
            row['reason']='companion_identity_unknown';continue
        health=pet.get('health') or {}
        if type(health.get('current')) not in (int,float) or not math.isfinite(health['current']) or health['current']<=0:
            row['reason']='living_companion_unknown';continue
        pose=unit.get('position')
        if not point(owner) or not point(pose):row['reason']='companion_pose_unknown';continue
        row['distance']=math.dist([owner[k] for k in 'xyz'],[pose[k] for k in 'xyz'])
        row['vertical_gap']=abs(owner['z']-pose['z'])
        row['passed']=row['distance']<=maximum_distance and row['vertical_gap']<=maximum_vertical_gap
        row['reason']='within_observed_placement_limits' if row['passed'] else 'observed_placement_mismatch'
    report['passed']=all(row['passed'] for row in report['characters'].values())
    return report


def settle_companion_placement(raid,owner,*,game_seconds=20,include_mage_pet=False):
    """Observe an already-following same-floor pet; never reposition or resummon."""
    from raid_concurrency import GameDeadline
    if not isinstance(owner,str)or not owner or type(game_seconds)not in(int,float)or not math.isfinite(game_seconds)or not 0<game_seconds<=30:
        raise ValueError('Exact owner and positive bounded game-time settling budget required')
    history=[];identities={};window=None;previous=raid.io_deadline;last_progress=None;best=None
    try:
        while True:
            try:report=require_companion_placement(raid,include_mage_pet=include_mage_pet)
            except RuntimeError as error:
                if not hasattr(error,'companion_evidence'):raise
                report=error.companion_evidence
            history.append(report)
            observed={n:r['observation']for n,r in report['characters'].items()}
            observed.update({n:r['observation']for n,r in report.get('optional_companions',{}).items()})
            if not observed:raise RuntimeError('No companion observations to settle')
            for name,row in observed.items():
                if not isinstance(row,dict)or row.get('claim_owner')!=owner or row.get('config_owner')!=owner or row.get('alive')is not True or row.get('combat')is not False:
                    raise RuntimeError('Companion settling actor/owner/quiet state changed: '+name)
            first=next(iter(observed.values()));now=max(r['now_ms']for r in observed.values())
            if window is None:
                window=GameDeadline(now,game_seconds,first['speed'],'native companion following')
                raid.io_deadline=min(previous or float('inf'),window.wall_deadline);last_progress=now
            for name,row in report['characters'].items():
                pet=row['observation'].get('pet')or{};identity=pet.get('guid')
                if name in identities and identities[name]!=identity:raise RuntimeError('Companion identity changed while settling: '+name)
                identities[name]=identity
                if not row['passed']and(row.get('reason')!='observed_placement_mismatch'or row.get('vertical_gap',math.inf)>3 or row.get('distance',math.inf)>120 or pet.get('command')!='follow'):
                    raise RuntimeError('Companion is not an observed same-floor follower: '+name)
            if window.expired(now):raise TimeoutError('Native companion following did not settle within its game budget')
            if report['passed']:
                return {**report,'settling_observations':history,'settled':len(history)>1,'movement_requested':False}
            worst=max(r.get('distance',0)for r in report['characters'].values())
            if best is None or worst<best-1:best=worst;last_progress=now
            if now-last_progress>4000:raise RuntimeError('No observed progress from following companions')
            time.sleep(min(.25,.25/window.speed))
    except BaseException as error:
        error.companion_evidence={'passed':False,'settling_observations':history,'error':str(error),'movement_requested':False}
        raise
    finally:raid.io_deadline=previous


def require_companion_placement(raid, *, maximum_distance=20, maximum_vertical_gap=3, include_mage_pet=False):
    # Permanent hunter/warlock companions are the caller's existing prepared pets.
    names=[a['Char'] for a in raid.actors if a['Class'] in ('hunter','warlock') or include_mage_pet and a['Class']=='mage']
    observations={name:raid.lua(name,OBSERVE) for name in names}
    optional={}
    if include_mage_pet:
        for actor in raid.actors:
            name=actor['Char'];row=observations.get(name)
            if actor['Class']=='mage' and isinstance(row,dict) and not row.get('pet_guid') and not row.get('pet'):
                optional[name]={'status':'optional_companion_not_observed','observation':observations.pop(name)}
    report=audit_companion_placement(observations,maximum_distance=maximum_distance,maximum_vertical_gap=maximum_vertical_gap)
    report['optional_companions']=optional
    if not report['passed']:
        error=RuntimeError('Companion placement readiness failed; inspect cached-pose evidence before any recovery')
        error.companion_evidence=report
        raise error
    return report
