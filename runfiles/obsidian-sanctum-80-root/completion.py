"""Read saved native evidence without treating old achievements as a new clear."""


def saved_progress(names, character_rows, instance_rows, checkpoints):
    """Refuse to skip a retained kill when the native saved encounter disagrees."""
    expected = set(names)
    characters = [line.split('\t') for line in character_rows]
    result = {'passed': False, 'scope': 'saved normal Sanctum instance and retained native kill ledger'}
    if len(expected) != 10 or len(characters) != 10 or any(len(row) != 6 for row in characters) or {row[0] for row in characters} != expected:
        result['reason'] = 'saved roster does not match'
        return result
    if any(row[1] != '80' or int(row[2]) <= 0 or row[3] != '615' for row in characters):
        result['reason'] = 'saved roster is not alive and level80 inside Sanctum'
        return result
    ids = {row[4] for row in characters}
    if len(ids) != 1 or next(iter(ids)) == '0':
        result['reason'] = 'saved actors do not share one instance'
        return result
    ident = next(iter(ids))
    rows = [line.split('\t', 4) for line in instance_rows]
    matching = [row for row in rows if len(row) == 5 and row[:3] == [ident, '615', '0']]
    if len(matching) != 1:
        result['reason'] = 'matching normal instance save is missing'
        return result
    save = matching[0][4].split()
    result.update(instance_id=int(ident), native_save=save)
    slots = {28860: 2, 30452: 3, 30449: 4, 30451: 5}
    if len(save) < 6 or save[:2] != ['O', 'S']:
        result['reason'] = 'native encounter serialization is unrecognized'
        return result
    try:
        retained = {int(entry) for entry in checkpoints}
    except (TypeError, ValueError):
        retained = {None}
    if not retained <= set(slots):
        result['reason'] = 'kill ledger has an unrecognized encounter'
        return result
    missing = sorted(entry for entry in retained if save[slots[entry]] != '3')
    if missing:
        result.update(reason='native save does not retain the recorded kill', missing_done=missing)
        return result
    result.update(passed=True, retained_native_kills=sorted(retained))
    return result


def saved_completion(names, character_rows, achievement_rows, instance_rows, checkpoints):
    expected=set(names)
    characters=[line.split('\t') for line in character_rows]
    achievements=[line.split('\t') for line in achievement_rows]
    instances=[line.split('\t',4) for line in instance_rows]
    result={'passed':False,'scope':'same saved 10-player Sanctum instance, all four native boss states, current kill ledger and ten achievements'}
    if len(characters)!=10 or len(expected)!=10 or {row[0] for row in characters}!=expected or any(len(row)!=6 for row in characters):
        result['reason']='saved roster does not match';return result
    if any(row[1]!='80' or int(row[2])<=0 or row[3]!='615' or row[5]!='0' for row in characters):
        result['reason']='roster is not saved alive, level80 and offline inside Sanctum';return result
    ids={row[4] for row in characters}
    if len(ids)!=1 or next(iter(ids))=='0':
        result['reason']='saved actors do not share one instance';return result
    ident=next(iter(ids));result['instance_id']=int(ident)
    matching=[row for row in instances if len(row)==5 and row[0]==ident and row[1]=='615' and row[2]=='0']
    if len(matching)!=1:
        result['reason']='matching normal 10-player native instance save is missing';return result
    save=matching[0][4].split();result['native_save']=save
    # Native DataHeader OS is serialized as separate O/S tokens. Encounter
    # order: Sartharion, Tenebron, Vesperon, Shadron; DONE is enum value3.
    if len(save)<6 or save[:6]!=['O','S','3','3','3','3']:
        result['reason']='current native save does not mark all four encounters DONE';return result
    if len(achievements)!=10 or {tuple(row) for row in achievements}!={(n,'1876') for n in expected}:
        result['reason']='ten matching native achievements are missing';return result
    if {int(entry) for entry in checkpoints}!={30449,30452,30451,28860}:
        result['reason']='campaign native kill events are incomplete';return result
    result['passed']=True
    return result
