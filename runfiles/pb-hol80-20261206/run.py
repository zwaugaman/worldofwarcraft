"""One owned high-level dungeon run. Helpers and executables are pinned locally."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
SOURCE = Path(r'C:/Users/zwaug/.codex/worktrees/leeroy-playerbots/worldofwarcraft')
MAIN = Path(r'C:/Users/zwaug/Documents/Repos/worldofwarcraft')
INSTANCE = 'pb-hol80-1206r1'
NAMES = ['Holtank', 'Holpriest', 'Holrogue', 'Holmage', 'Holshaman']
RUNTIME = SOURCE / 'var/playerbots/campaign-runtime/20261206-223838'
sys.path.insert(0, str(HERE / 'scripts'))
import windows_lab as lab
from playerbots_party import Party
from playerbots_runtime.native import Native
from playerbots_mission import lua_table


def save(path, value):
    lab.write_json(path, value)


def select():
    lab.select_instance(INSTANCE)


def wait(fn, seconds, label):
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        try:
            value = fn()
            if value:
                return value
        except (OSError, ValueError, RuntimeError) as error:
            last = str(error)
        time.sleep(.5)
    raise RuntimeError(f'Not observed: {label}; last={last}')


def actors():
    value = Native(lab.PORTS['soap'], timeout=8).request('status')
    rows = [r for r in value.get('actors', []) if r['snapshot'].get('name') in NAMES]
    if len(rows) != 5 or {r['snapshot']['name'] for r in rows} != set(NAMES):
        raise RuntimeError('Exact five native actors not observed')
    if any(r.get('age_ms', 999999) > 4000 for r in rows):
        raise RuntimeError('Native actor observations are stale')
    return {r['snapshot']['name']: r['snapshot'] for r in rows}


def task(party, body, seconds=120):
    key = 'hol_action_' + uuid.uuid4().hex
    party.lua(key+'={done=false};task.spawn('+json.dumps(key)+',function() '+key+'.result=(function() '+body+' end)();'+key+'.done=true end);return true')
    return wait(lambda: party.lua('return '+key+'.done and '+key), seconds, key).get('result')


def initialize():
    from playerbots import initialize as provision
    if not (SOURCE/'var/local/instances'/INSTANCE/'instance.json').exists():
        provision(INSTANCE, MAIN, MAIN/'data')
    select()
    manifest = lab.read_manifest(lab.LAB/'instance.json')
    backend = manifest['backend']
    backend.update(install=str(RUNTIME/'server'), client_tools=str(RUNTIME/'tools'),
                   party_size=5, food_entry=33454, water_entry=33445,
                   native_goal_seconds=600, native_strategy='', handoff_enabled=False,
                   ordinary_progression=False, allow_setup_staging=False)
    import playerbots_profile
    playerbots_profile.validate(backend, SOURCE)
    save(lab.LAB/'instance.json', manifest)
    select()
    save(lab.LAB/'session-provenance.json', {
        'owner':'high-level-dungeon-goal', 'instance':INSTANCE,
        'objective':'Clear all four Halls of Lightning normal bosses with player bots',
        'native_time':'realtime 1x', 'source_runtime':str(RUNTIME),
        'native_sha256':hashlib.sha256((RUNTIME/'server/worldserver.exe').read_bytes()).hexdigest(),
        'helper_snapshot':str(HERE/'scripts'), 'created_epoch':time.time(),
        'graphical_windows':False, 'paid_model_calls':0})
    save(MAIN/'var/local/workstreams/claims'/f'{INSTANCE}.json', {
        'name':'High-level native Playerbots Halls of Lightning run',
        'owned_instances':[INSTANCE], 'owned_paths':[str(HERE),str(lab.LAB)],
        'state':'preparing', 'runtime_ownership':'new realm and fresh actors only',
        'other_worlds_adopted':False, 'updated_epoch':time.time()})
    definition = {'version':1, 'names':NAMES, 'account':'holparty',
                  'preparation':'authored_kit', 'task':str(HERE/'party.yaml')}
    plan_path=lab.LAB/'party/plan.json'
    if not plan_path.exists():
        template=lab.read_json(SOURCE/'var/local/instances/playerbots-anub-watch/party/plan.json')
        template['task']=definition['task']
        scenario=template['scenario']
        scenario.update(Name='hol80-none',Task='hol80',Spread=3,
                        Start={'Name':'','X':-8949.95,'Y':-132.49,'Z':83.53,'Map':0,'Zone':1519},
                        Checkpoints=[{'name':n,'kill':e} for n,e in [('General Bjarngrim',28586),('Volkhan',28587),('Ionar',28546),('Loken',28923)]])
        original=scenario['Agents']
        scenario['Agents']=[original[i] for i in (0,2,5,6,9)]
        roles={}
        for agent,name in zip(scenario['Agents'],NAMES,strict=True):
            roles[name]=template['roles'][agent['Char']]
            agent.update(Char=name,Name=name.lower())
        template['roles']=roles
        save(plan_path,template)
    party = Party(definition=definition)
    if party.state['phase'] == 'planned':
        kits = lab.read_json(SOURCE/'server/playerbots/campaigns/raid-fixture.json')['role_kits']
        for agent, index in zip(party.agents, (0,2,5,6,9), strict=True):
            assert (agent['Class'],agent['Spec']) == (kits[index]['Class'],kits[index]['Spec'])
            agent['Kit'] = kits[index]['Kit']
        save(party.plan_path, party.plan)
    lab.start(1, mode='server')
    lab.wait_for_ready(240)
    party.setup()
    save(HERE/'preparation.json', {'phase':'kits_prepared','party':party.state,'ports':lab.PORTS})
    lab.stop()
    from playerbots_policy_config import configure
    configure(selfbot_level=0, managed_account_id=party.state['account_id'], handoff_enabled=False)
    save(HERE/'preparation.json', {'phase':'managed_profile_ready','party':party.state,'ports':lab.PORTS})


def build_roles():
    select()
    from playerbots_policy_config import configure
    configure(selfbot_level=2, handoff_enabled=True)
    lab.start(1,mode='server')
    lab.wait_for_ready(240)
    lab.run([sys.executable,HERE/'scripts/playerbots_bridge.py','start','--instance',INSTANCE],capture_output=True,text=True,timeout=90)
    party = Party()
    party.start()
    from playerbots_mission import Mission
    from playerbots_handoff_probe import release
    value=actors()
    mission=Mission(600)
    leader=value[NAMES[0]]
    initial=mission.start(names=NAMES,validate_roles=False,area={'map':leader['map'],'instance':leader['instance'],
        'x':leader['x'],'y':leader['y'],'radius':180,'min_z':leader['z']-10,'max_z':leader['z']+50})
    mission.start_heartbeats()
    save(HERE/'role-setup-mission.json',initial)
    from playerbots_talent_plan import talent_plan
    policy = lab.read_json(SOURCE/'server/playerbots/campaigns/raid-builds.json')['protwarrior']
    observed = party.lua('return talents.list()')
    plan = talent_plan(observed, policy)
    save(HERE/'warrior-talents.json', {'before':observed,'plan':plan})
    result = task(party, 'for _,id in ipairs('+lua_table(plan['talents'])+') do local r=await(talents.learn(id),4);if not r.ok then return r end;wait(.03) end;return {ok=true,points=talents.points()}')
    if not result.get('ok') or result.get('points') != 0:
        raise RuntimeError('Tank talent allocation not confirmed: '+str(result))
    for name, spec in zip(NAMES[1:], ['holy pve','combat pve','frost pve','ele pve'], strict=True):
        party.lua('chat.whisper('+json.dumps(name)+','+json.dumps('talents spec '+spec)+');return true')
    def talents_ready():
        value=actors()
        return value if all(x['talents_unspent']==0 for x in value.values()) else None
    current = wait(talents_ready,90,'native companion talent allocation')
    save(HERE/'talent-builds-native.json',current)
    save(HERE/'role-setup-release.json',release(mission,leader=NAMES[0],expected_size=5))
    mission.stop_heartbeats()
    lab.stop()
    from playerbots import prepare_database
    prepare_database()
    trained=lab.run([lab.runtime_binary('aztrain'),'--apply',*NAMES],capture_output=True,text=True,encoding='utf-8',timeout=150)
    (HERE/'post-talent-training.json').write_text(trained.stdout,encoding='utf-8')
    save(HERE/'preparation.json', {'phase':'trained_roles_ready','party':party.state,'ports':lab.PORTS})


def status():
    select()
    out={'instance':INSTANCE,'ports':lab.PORTS,'services':{n:lab.owned(n) for n in lab.records()}}
    if lab.owned('world') and lab.owned('clients'):
        out['actors']=actors()
        out['scheduler']=lab.rpc('sessions.controllers')
    return out


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['initialize','build-roles','status','stop']);args=p.parse_args()
    if args.command=='initialize':initialize()
    elif args.command=='build-roles':build_roles()
    elif args.command=='status':print(json.dumps(status(),indent=2))
    elif args.command=='stop':select();lab.stop()


if __name__=='__main__':main()
