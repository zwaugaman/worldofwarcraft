"""Recover this saved party with an ordinary, server-offered meeting-stone summon.

No realm is launched here. --run requires an active owned runtime watchdog.
The stone and ritual come from native data/observations; no teleport or item grant
is issued. A pending summon from one of the owned participants is mandatory.
"""
import argparse
from datetime import datetime, timezone
import math
import time

import manage as m
from recovery import restart_drivers

RECIPIENT = 'Selene'
REFERENCE = {'map': 1, 'x': -3747.96, 'y': 1249.18, 'z': 160.217}


def distance(a, b):
    return math.dist([a[k] for k in ('x', 'y', 'z')], [b[k] for k in ('x', 'y', 'z')])


def require_party(actors, checkpoint, quiet=True):
    if set(actors) != set(checkpoint['characters']):
        raise RuntimeError('The saved five-player roster does not match')
    for name, actor in actors.items():
        if (actor.get('owner') != checkpoint['owner']
                or actor.get('guid') != checkpoint['characters'][name]['guid']
                or actor.get('level') != 60 or not actor.get('alive')
                or actor.get('ghost') or (quiet and actor.get('combat'))):
            raise RuntimeError('Rescue requires the living quiet owned roster: ' + name)


def choose_stone(rows):
    candidates = [row for row in rows
                  if row.get('type') == 23 and row.get('map') == 1
                  and 0 <= row.get('min_level', 999) <= 60
                  and all(math.isfinite(row.get(k, math.nan)) for k in ('x', 'y', 'z'))
                  and distance(row, REFERENCE) <= 1800]
    if not candidates:
        raise RuntimeError('No level-appropriate native Dire Maul meeting stone was found')
    return min(candidates, key=lambda row: distance(row, REFERENCE))


def choose_ritual(objects, previous_guids, ritual_entries, stone):
    candidates = [obj for obj in objects
                  if obj.get('guid') not in previous_guids
                  and obj.get('entry') in ritual_entries
                  and all(math.isfinite(obj.get(k, math.nan)) for k in ('x', 'y', 'z'))
                  and distance(obj, stone) < 18]
    return min(candidates, key=lambda obj: distance(obj, stone)) if candidates else None


def owned_offer(events, since, participant_guids):
    return next((event for event in reversed(events)
                 if event.get('seq', 0) > since and event.get('type') == 'summon_request'
                 and (event.get('data') or {}).get('from', {}).get('guid') in participant_guids
                 and (event.get('data') or {}).get('seconds_left', 0) > 0), None)


def run(d):
    window = m.lab.read_json(m.HERE/'runtime-window.json')
    now = datetime.now(timezone.utc)
    if (not window.get('state', '').startswith(('running', 'admitting'))
            or now >= datetime.fromisoformat(window['safe_closure_at'])):
        raise RuntimeError('An active owned runtime watchdog is required')
    record = m.owner_state(d)
    checkpoint = m.lab.read_json(d.directory/'native-client-checkpoint.json')
    if record.get('supervisor_active') or record['owner'] != checkpoint['owner']:
        raise RuntimeError('Rescue requires the inactive supervisor and preserved owner')
    if not m.lab.owned(d.service) or not m.lab.owned('world'):
        raise RuntimeError('Only the already-running owned client and world may be used')
    deadline = min(time.monotonic()+180,
                   time.monotonic()+(datetime.fromisoformat(window['safe_closure_at'])-now).total_seconds()-20)
    if deadline-time.monotonic() < 60:
        raise RuntimeError('Insufficient active time for bounded native rescue')
    proof = {'started_at': now.isoformat(), 'owner': record['owner'], 'recipient': RECIPIENT,
             'actions': [], 'ordinary_gameobject_summon_only': True}
    sequence = 0

    def snapshot():
        return d.each(lambda n: d.lua(n, 'return {guid=me.guid(),level=me.level(),owner=diremaul_owner,'
                                     'alive=me.alive(),ghost=me.ghost(),combat=me.in_combat(),'
                                     'p=me.position(),hp=me.health(),mp=me.power()}'))

    def remaining(cap=30):
        budget = min(cap, deadline-time.monotonic())
        if budget <= 0:
            raise TimeoutError('Native rescue real-time budget expired')
        return budget

    def begin(name, expression, cap=30):
        nonlocal sequence
        remaining(cap); sequence += 1
        key = 'owned_stone_result_' + str(sequence)
        code = ('if diremaul_owner~='+m.literal(record['owner'])+' then error("owner changed") end;'
                +key+'=nil;task.spawn('+m.literal(key)+',function() '+key+'=await('
                +expression+','+str(cap*4)+') end);return true')
        d.lua(name, code)
        return key

    def result(name, key, cap=30):
        return d.wait(lambda: d.lua(name, 'return '+key), remaining(cap), 'native stone action')

    def action(name, expression, cap=15):
        answer = result(name, begin(name, expression, cap), cap)
        proof['actions'].append({'actor': name, 'expression': expression, 'result': answer})
        return answer

    def objects():
        return d.lua(d.names[0], 'return objects.nearby(45)')

    def offers():
        return d.lua(RECIPIENT, 'return events.query{since='+str(since)+',types={"summon_request"},last=12}')

    try:
        before = snapshot(); require_party(before, checkpoint); proof['before'] = before
        rows = m.lab.sql('SELECT g.guid,g.id,t.name,t.type,g.map,g.position_x,g.position_y,g.position_z,t.data0 '
                        'FROM acore_world.gameobject g JOIN acore_world.gameobject_template t ON t.entry=g.id '
                        'WHERE g.map=1 AND t.type=23 AND g.position_x BETWEEN -5000 AND -3000 '
                        'AND g.position_y BETWEEN 0 AND 2500;').splitlines()
        stones = []
        for line in rows:
            guid, entry, name, kind, map_id, x, y, z, minimum = line.split('\t')
            stones.append(dict(spawn_guid=guid, entry=int(entry), name=name, type=int(kind),
                               map=int(map_id), x=float(x), y=float(y), z=float(z), min_level=int(minimum)))
        stone = choose_stone(stones); proof['native_stone'] = stone
        ritual_entries = {int(line.split('\t')[0]) for line in m.lab.sql(
            'SELECT entry FROM acore_world.gameobject_template WHERE type=18;').splitlines()}
        participants = [n for n in d.names if n != RECIPIENT]
        participant_guids = {before[n]['guid'] for n in participants}
        # All following movement has explicit targets; clear stale prison-only
        # runtime assignments before the group changes maps.
        m.update(d, record['owner'], {'target': None, 'advance': False, 'interaction': None,
                                     'conservative_pull': False, 'combat_anchor': None,
                                     'melee_focus': None, 'melee_hold': False, 'held_boss': None, 'held_add': None})
        trigger = m.lab.read_json(m.HERE/'static/portal-triggers.json')['3191']
        inside=[]
        for name in participants:
            actor = before[name]
            if actor['p']['map']==1:
                if not (-5000<actor['p']['x']<-3000 and 0<actor['p']['y']<2500):
                    raise RuntimeError('Participant is outside the Dire Maul courtyard: '+name)
                continue
            if actor['p']['map'] != trigger['map'] or distance(actor['p'], trigger) > 35:
                raise RuntimeError('Participant is not at the saved West exit: '+name)
            inside.append(name)
            d.lua(name, 'task.stop("diremaul_driver");return true')
        transfers = {n: begin(n, 'act.go_to{'+','.join(k+'='+m.literal(trigger[k]) for k in ('x','y','z','map'))
                             +',tries=1,tolerance=1,vertical_tolerance=2}', 25) for n in inside}
        def outside():
            a = snapshot(); require_party(a, checkpoint)
            return a if all(v['p']['map']==1
                            for n,v in a.items() if n in participants) else None
        proof['four_native_exit_arrivals'] = d.wait(outside, remaining(30), 'four ordinary West exit arrivals')
        proof['exit_results'] = {n: d.lua(n, 'return '+key) for n,key in transfers.items()}
        restart_drivers(d, record, resume=True)
        # A checked position just before the stone keeps arrivals in ordinary
        # interaction range without requesting the solid model's centre.
        delta = {k: REFERENCE[k]-stone[k] for k in ('x','y')}
        length = math.hypot(delta['x'],delta['y']) or 1
        stand = dict(x=stone['x']+delta['x']/length*3,
                     y=stone['y']+delta['y']/length*3,z=stone['z'])
        walk_expression = ('act.go_to{'+','.join(k+'='+m.literal(v) for k,v in stand.items())
                           +',tries=1,tolerance=2,vertical_tolerance=2,on_attacked=function() '
                           'return act.fail("stone_walk","interrupted","combat started") end}')
        # Explicit group walks temporarily own movement; the normal follow
        # driver would otherwise compete for each follower's movement lease.
        for n in participants:d.lua(n,'task.stop("diremaul_driver");return true')
        walks = {n: begin(n,walk_expression,45) for n in participants}
        def at_stone():
            a=snapshot();require_party(a,checkpoint,quiet=False)
            if any(v['combat'] for v in a.values()):
                raise RuntimeError('Incidental combat interrupted the stone walk; ordinary defense resumed')
            if all(v['p']['map']==1 and distance(v['p'],stone)<8
                   for n,v in a.items() if n in participants):return a
            # Settle an incidental native courtyard fight with the ordinary
            # drivers, then resume only walks explicitly interrupted by it.
            for n,key in list(walks.items()):
                answer=d.lua(n,'return '+key)
                if not answer:continue
                if answer.get('ok'):continue
                proof['actions'].append({'actor':n,'expression':walk_expression,'result':answer})
                if answer.get('error',{}).get('code')!='interrupted':
                    raise RuntimeError('Supported meeting-stone walk failed: '+str(answer))
                walks[n]=begin(n,walk_expression,45)
            return None
        proof['native_stone_arrivals']=d.wait(at_stone,remaining(130),'four supported stone approaches')
        proof['walk_results']={n:d.lua(n,'return '+key) for n,key in walks.items()}
        seen=objects(); proof['observed_objects_before']=seen
        visible=next((obj for obj in seen if obj.get('entry')==stone['entry']
                      and distance(obj,stone)<12),None)
        if not visible:raise RuntimeError('Native meeting stone not observed at its saved spawn')
        since=d.lua(RECIPIENT,'return events.seq()')
        for name in participants:d.lua(name,'task.stop("diremaul_driver");return true')
        selected=action(d.names[0],'combat.target('+m.literal(before[RECIPIENT]['guid'])+')')
        if not selected['ok']:raise RuntimeError('Native party target selection failed')
        action(d.names[0],'objects.use('+m.literal(visible['guid'])+')')
        prior={obj['guid'] for obj in seen}
        pending=owned_offer(offers(),since,participant_guids)
        if not pending:
            ritual=d.wait(lambda:choose_ritual(objects(),prior,ritual_entries,stone),
                          remaining(10),'new native summoning ritual')
            proof['native_ritual']=ritual
            for helper in participants[1:]:
                action(helper,'objects.use('+m.literal(ritual['guid'])+')')
                try:
                    pending=d.wait(lambda:owned_offer(offers(),since,participant_guids),
                                   remaining(4),'server offered owned summon')
                except TimeoutError:
                    pending=None
                if pending:break
        if not pending:raise RuntimeError('No fresh owned server summon request; nothing accepted')
        proof['native_summon_offer']=pending
        require_party(snapshot(),checkpoint)
        proof['accept_result']=action(RECIPIENT,'summon.accept()',20)
        def reunited():
            a=snapshot();require_party(a,checkpoint)
            return a if all(v['p']['map']==1 and distance(v['p'],stone)<35 for v in a.values()) else None
        proof['native_reunited_party']=d.wait(reunited,remaining(20),'native five-player reunion')
        proof['passed']=True
    except Exception as error:
        proof['passed']=False;proof['error']=str(error)
        raise
    finally:
        proof['ended_at']=datetime.now(timezone.utc).isoformat()
        try:
            for name in d.names:
                d.lua(name,'for _,t in ipairs(task.list()) do if string.sub(t.name,1,12)=="owned_stone_" then task.stop(t.name) end end;return true')
            restart_drivers(d,record,resume=True)
        except Exception as cleanup_error:
            proof['cleanup_error']=str(cleanup_error)
        m.lab.write_json(d.directory/'native-meeting-stone-rescue.json',proof)
    return proof


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true');args=parser.parse_args()
    if not args.run:
        print('Prepared ordinary meeting-stone rescue; requires this owned realm running. No world/actor action performed.')
    else:
        m.lab.select_instance(m.INSTANCE)
        print(run(m.Dungeon()))
