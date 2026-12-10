"""Recover the missed Crescent Key with an ordinary outside instance reset."""
import argparse
from datetime import datetime, timezone
import json
import time

import manage as m
from focus import NativeKills
from travel import cross, walk


def reset_reply(packet):
    """Require the server's reset reply, including the exact Dire Maul map."""
    opcode=packet.get('opcode')
    if opcode in (0x31f,'SMSG_INSTANCE_RESET_FAILED','0x031F','0x031f'):
        raise RuntimeError('The server refused the normal instance reset: '+json.dumps(packet))
    if opcode not in (0x31e,'SMSG_INSTANCE_RESET','0x031E','0x031e'):
        return False
    body=bytes.fromhex(packet.get('hex',''))
    return len(body)>=4 and int.from_bytes(body[:4],'little')==429


def snapshot(d):
    actors=d.each(lambda n:d.lua(n,'return {owner=diremaul_owner,alive=me.alive(),combat=me.in_combat(),p=me.position(),client_key_count=items.count(18249),group=group.info()}'))
    keys=m.native_key_counts(d,refresh=True)
    for name,a in actors.items():a['key_count']=keys[name]['crescent_key']
    return actors


def leave_and_reset(d):
    record=m.owner_state(d)
    if record.get('supervisor_active'):
        raise RuntimeError('Stop the owned supervisor at a quiet checkpoint first')
    if '11492' not in record['checkpoints']:
        raise RuntimeError('Finish Alzzin and preserve the native east-wing criterion before resetting')
    party=snapshot(d)
    if party[d.names[0]]['key_count']>0:
        print('The leader already carries the Crescent Key; no reset is needed',flush=True)
        return
    if any(a['p']['map']==429 for a in party.values()):
        if not all(a['p']['map']==429 for a in party.values()):
            raise RuntimeError('Resolve the split party before resetting')
        walk(d,'Key recovery east exit',[(121.374,-278.801,-55.8569),(-56.59,-269.12,-57.87),(86.1935,-197.888,-4.05657),(44.4499,-154.822,-2.71201)])
        cross(d,3194)
    party=snapshot(d)
    if not all(a['owner']==record['owner'] and a['alive'] and not a['combat'] and a['p']['map']==1 for a in party.values()):
        raise RuntimeError('A normal reset requires all five living owned actors outside the dungeon')
    if not party[d.names[0]]['group']['me_leader']:
        raise RuntimeError('Only the native party leader can reset the instance')
    record=m.owner_state(d)
    if record.get('key_recovery_reset',{}).get('confirmed'):
        raise RuntimeError('A reset was already confirmed; enter that instance instead of resetting again')
    requested=time.time()*1000
    result=d.lua(d.names[0],'client.watch(0x031e,true);client.watch(0x031f,true);local old=client.packets();local err=client.call("ResetInstances");return {error=err,previous_packets=old}')
    if result.get('error'):
        raise RuntimeError('The reset call failed before confirmation: '+json.dumps(result))
    packets=[]
    def confirmed():
        fresh=d.lua(d.names[0],'return client.packets()')
        packets.extend(fresh)
        return any(reset_reply(p) for p in fresh)
    try:
        d.wait(confirmed,15,'native Dire Maul instance reset reply')
    finally:
        d.lua(d.names[0],'client.watch(0x031e,false);client.watch(0x031f,false);return true')
        try:
            accepted=any(reset_reply(p) for p in packets)
            refusal=None
        except RuntimeError as error:
            accepted=False;refusal=str(error)
        record['key_recovery_reset']={'requested_wall_ms':requested,'at':datetime.now(timezone.utc).isoformat(),'outside_party':party,'call_result':result,'packets':packets,'confirmed':accepted,'refusal':refusal}
        m.lab.write_json(d.directory/'chat-run.json',record)
        m.lab.write_json(d.directory/'key-recovery-reset.json',record['key_recovery_reset'])
    print('Native server confirmed an ordinary outside Dire Maul reset',flush=True)


def chase(d):
    record=m.owner_state(d)
    reset=record.get('key_recovery_reset',{})
    if not reset.get('confirmed'):
        raise RuntimeError('A new Pusillin chase requires the confirmed normal reset')
    party=snapshot(d)
    if all(a['p']['map']==1 for a in party.values()):
        cross(d,3183)
        visible=d.wait(lambda:d.lua(d.names[0],'for _,u in ipairs(units.nearby(90)) do if u.entry==14354 and u.alive then return u end end;return nil'),15,'fresh living Pusillin after the reset')
        record=m.owner_state(d);record['key_recovery_reset']['fresh_pusillin']=visible
        m.lab.write_json(d.directory/'chat-run.json',record)
    elif not all(a['p']['map']==429 for a in party.values()):
        raise RuntimeError('Resolve the party map split before chasing Pusillin')
    layout=m.lab.read_json(m.HERE/'layout-key-recovery.json')
    m.lab.write_json(m.HERE/'layout.json',layout)
    m.lab.write_json(d.directory/'chat-control.json',{})
    m.loop(d,7200)
    record=m.owner_state(d);party=snapshot(d)
    if party[d.names[0]]['key_count']<=0:
        print('Pusillin key recovery is checkpointed but unfinished',flush=True)
        return
    ledger=NativeKills(d.directory/'events',reset['requested_wall_ms'],m.base.BOSSES)
    kills=ledger.poll()
    if 14354 not in kills:
        raise RuntimeError('Key observed, but the new native Pusillin kill still needs verification')
    record['key_recovery_complete']={'at':datetime.now(timezone.utc).isoformat(),'party':party,'new_native_pusillin_kill':kills[14354],'reset':record['key_recovery_reset'],'ordinary_gameplay_only':True}
    m.lab.write_json(d.directory/'chat-run.json',record)
    m.lab.write_json(d.directory/'key-recovery-complete.json',record['key_recovery_complete'])
    print('Crescent Key observed after the new native Pusillin kill',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['exit-reset','chase']);args=parser.parse_args()
    m.lab.select_instance(m.INSTANCE);d=m.Dungeon()
    (leave_and_reset if args.action=='exit-reset' else chase)(d)
