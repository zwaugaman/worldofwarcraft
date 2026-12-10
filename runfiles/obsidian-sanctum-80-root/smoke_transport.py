"""Read-only native acceptance. Never launches a world or issues game actions."""
import json
import time
import manage

d=manage.initialize();report={'sdk_sha256':manage.SDK_HASH,'scope':'read-only HTTP reuse and self identity; no movement/cache-pose parity claim'}
code='return {guid=me.guid(),level=me.level(),alive=me.alive(),health=me.health(),position=me.position(),speed=simulation_speed(),now_ms=now()}'
try:
    baseline=d.each(lambda n:d.lua(n,code));report['before']=baseline
    if not all(v['alive'] and v['level']==80 and v['position']['map']==615 and v['speed']==8 for v in baseline.values()):
        raise RuntimeError('Native transport smoke requires the saved living owned roster at 8x')
    d.enable_transport();samples=[];started=time.monotonic()
    for _ in range(4):
        current=d.each(lambda n:d.lua(n,code));samples.append(current)
        if any(v['guid']!=baseline[n]['guid'] or v['level']!=80 or not v['alive'] or v['speed']!=8 or v['health']['max']<=0 for n,v in current.items()):
            raise RuntimeError('Native identity or self-state changed during read-only acceptance')
    for _ in range(5):d.rpc('sessions.list')
    report['wall_seconds']=time.monotonic()-started;report['samples']=samples;report['transport']=d._transport.evidence()
    stats=report['transport']
    if stats['requests']!=45 or stats['responses']!=45 or stats['connections_created']>11 or stats['transport_errors'] or stats['server_closes']:
        raise RuntimeError('Native HTTP reuse did not meet its read-only acceptance contract')
    report['passed']=True
    manage.lab.write_json(manage.HERE/'transport-policy.json',{'enabled':True,'instance':manage.INSTANCE,'port':d.state['rpc_port'],'sdk_sha256':manage.SDK_HASH,'evidence':'native-transport-smoke.json'})
    print(json.dumps({'passed':True,'requests':stats['requests'],'connections_created':stats['connections_created'],'wall_seconds':report['wall_seconds']}),flush=True)
finally:
    d.close_transport();manage.lab.write_json(manage.HERE/'native-transport-smoke.json',report)
