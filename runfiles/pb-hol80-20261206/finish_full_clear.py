"""Verify the actual four-boss clear, then normally save and close only this realm."""
from datetime import datetime, timezone
from run import *

BOSSES = [('General Bjarngrim', 28586, 0), ('Volkhan', 28587, 3),
          ('Ionar', 28546, 1), ('Loken', 28923, 2)]


def saved_actors():
    raw = lab.sql("""SELECT JSON_OBJECT(
      'guid',CAST(guid AS CHAR),'name',name,'account',account,'level',level,
      'health',health,'online',online,'map',map,'instance',instance_id,
      'x',position_x,'y',position_y,'z',position_z,'player_flags',playerFlags)
      FROM acore_characters.characters WHERE account=4 ORDER BY guid;""", timeout=10)
    return [json.loads(line) for line in raw.splitlines()]


def safe_snapshot():
    snapshot = actors()
    return snapshot if all(v['alive'] and not v['combat'] for v in snapshot.values()) else None


def main():
    select()
    state = lab.read_json(HERE/'native-clear-state.json')
    raw = lab.sql('SELECT data FROM acore_characters.instance WHERE id=1 AND map=602;', timeout=10)
    if not state.get('completed') or raw != 'H O L 3 3 3 3':
        raise RuntimeError('Full native encounter completion has not been verified')
    for _, entry, _ in BOSSES:
        event = state['boss_kills'].get(str(entry), {})
        if event.get('kind') != 'kill' or event.get('dst', {}).get('entry') != entry:
            raise RuntimeError('Missing genuine boss kill witness: '+str(entry))
    state.pop('reason', None)  # Historical observer failures remain in their original logs.
    save(HERE/'native-clear-state.json', state)

    party = Party()
    for name in NAMES:
        party.lua('chat.whisper('+json.dumps(name)+',"stay");return true')
    settled = wait(safe_snapshot, 180, 'five living out-of-combat native actors')
    save(HERE/'full-clear-final-live-actors.json', settled)
    print(lab.soap('saveall'), flush=True)
    save(HERE/'full-clear-before-shutdown-characters.json', saved_actors())
    save(HERE/'full-clear-before-shutdown-instance.json', {'map':602, 'instance':1, 'data':raw})
    print(lab.soap('server shutdown 2'), flush=True)
    wait(lambda: not lab.owned('world'), 75, 'normal owned world shutdown')
    saved = saved_actors()
    final_raw = lab.sql('SELECT data FROM acore_characters.instance WHERE id=1 AND map=602;', timeout=10)
    save(HERE/'full-clear-saved-characters.json', saved)
    save(HERE/'full-clear-saved-instance.json', {'map':602, 'instance':1, 'data':final_raw})
    assert len(saved) == 5 and {a['name'] for a in saved} == set(NAMES)
    assert all(a['account'] == 4 and a['online'] == 0 and a['health'] > 1 and
               not (a['player_flags'] & 16) and a['map'] == 602 and a['instance'] == 1 for a in saved)
    assert final_raw == 'H O L 3 3 3 3'
    lab.stop()
    processes = {name: {'pid':record['pid'], 'owned_alive':lab.owned(name)}
                 for name, record in lab.records().items()}
    save(HERE/'full-clear-process-check.json', processes)
    assert not any(p['owned_alive'] for p in processes.values())

    bosses = []
    for name, entry, index in BOSSES:
        event = state['boss_kills'][str(entry)]
        bosses.append({'name':name, 'entry':entry, 'save_index':index, 'saved_state':3,
                       'kill_witness':event,
                       'killed_utc':datetime.fromtimestamp(event['t']/1000, timezone.utc).isoformat()})
    report = {'result':'full_dungeon_clear', 'bosses_defeated':4, 'bosses_total':4,
              'dungeon':'Halls of Lightning', 'difficulty':'normal', 'map':602,
              'instance':1, 'realm':INSTANCE, 'party':NAMES, 'level':80,
              'native_save':final_raw, 'bosses':bosses,
              'all_five_saved_alive_offline':True, 'all_owned_services_stopped':True,
              'native_movement_and_combat_on_final_continuation':True,
              'administrative_recovery_used':True,
              'recovery_details':'Between attempts: fixture resurrection/repair and travel correction to the already-defeated Bjarngrim platform; three companion revives on final startup.',
              'bosses_administratively_killed':False, 'encounter_stats_changed':False,
              'client_repairs':['Map 602 floor fallback', 'Owned native observer disables competing SDK gravity'],
              'native_navigation':'Playerbots.DisableMoveSplinePath=2, core generated paths',
              'game_time_speed':1, 'paid_model_calls':0, 'graphical_windows':False,
              'previous_attempt_report':'run-report.md',
              'completed_epoch':state['completed_epoch'], 'saved_epoch':time.time()}
    save(HERE/'full-clear-report.json', report)
    lines = ['# Halls of Lightning — full clear', '',
             '**All four bosses were defeated on normal difficulty. All five level-80 characters are saved alive and offline.**', '',
             '| Boss | Result | Kill witnessed (UTC) |', '| --- | --- | --- |']
    lines += [f"| {b['name']} | Defeated | {b['killed_utc']} |" for b in bosses]
    lines += ['', 'The same dungeon lockout now stores `H O L 3 3 3 3`. Each boss has a matching combat-log kill event. General Bjarngrim was defeated in the earlier phase; Volkhan, Ionar, and Loken were defeated during this continuation.', '',
              'This clear required recovery and movement repairs. Between attempts, administrative resurrection/repair and travel correction returned the party to the defeated Bjarngrim checkpoint. Three companions were revived on final startup. No boss was administratively killed, and encounter health, damage, and completion flags were not altered.', '',
              'On the successful continuation, native Playerbots controlled movement, combat, healing, and boss responses on all five actors. The SDK observed combat, selected targets, and issued native chat commands. The owned client disabled competing SDK gravity on map 602; native navigation used core generated paths. Earlier floor repair and focused native-observer tests are recorded in this directory.', '',
              'The party was Holtank (protection warrior), Holpriest (holy priest), Holrogue (combat rogue), Holmage (frost mage), and Holshaman (elemental shaman), with authored nonraid gear at item level 200 or lower. The realm ran at real-time 1x, with no graphical game window or paid model calls.', '',
              'The owned realm shut down normally after saving. All owned services are stopped; other worlds and actors were not controlled.', '',
              'Evidence: [structured report](full-clear-report.json), [saved encounter](full-clear-saved-instance.json), [saved characters](full-clear-saved-characters.json), [native final actors](full-clear-final-live-actors.json), [process verification](full-clear-process-check.json), [native controller state](native-clear-state.json), [earlier failed attempt](run-report.md).', '']
    (HERE/'full-clear-report.md').write_text('\n'.join(lines), encoding='utf-8')
    claim_path = MAIN/'var/local/workstreams/claims'/f'{INSTANCE}.json'
    claim = lab.read_json(claim_path)
    claim.update(state='full_dungeon_clear_saved_and_stopped', updated_epoch=time.time(),
                 native_or_compiler_active=False, completion_report=str(HERE/'full-clear-report.json'),
                 bosses_defeated=4, bosses_total=4, all_owned_services_stopped=True,
                 saved_state='five living offline characters; same full-clear dungeon lockout')
    save(claim_path, claim)
    print(json.dumps({'result':report['result'], 'bosses':4, 'alive_saved':5, 'owned_services_stopped':True}), flush=True)


if __name__ == '__main__':
    main()
