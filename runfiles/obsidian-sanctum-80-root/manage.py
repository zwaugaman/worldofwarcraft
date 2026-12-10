"""Owned level80 Obsidian Sanctum raid. Native gameplay runs at 8x."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
import threading

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import windows_lab as lab
import scenario
OriginalScenario=scenario.Scenario
from raid_concurrency import Raid
import reference_raid_tactics as prep
from rpc_transport import PersistentRPC
from raid_life_state import combat_life
from runtime_settings import scaled_transport

INSTANCE='deadmines'
SDK=ROOT/'var/local/compatibility/movement-heartbeat/candidate/azsdk.exe'
SDK_HASH='7c49d8751bc2f65969fded9628bb0fe8a0f5c2a1b32aed96ba30a6dce32ad0bb'
BOSSES={30449:'Vesperon',30452:'Tenebron',30451:'Shadron',28860:'Sartharion'}
ENTRY={'x':3228.58,'y':385.86,'z':65.549}


class RPCPreflightError(RuntimeError):
    """No RPC has been sent; retain which ownership observation failed."""
    pass


class SanctumScenario(OriginalScenario):
    def launch(self,duration=None):
        if not lab.owned(self.service):
            path=lab.SERVER/'worldserver.conf'
            text=path.read_text(encoding='utf-8');updated,change=scaled_transport(text,lab.clock_state()['speed'])
            if change:
                if not lab.owned('world'):raise RuntimeError('Owned world identity is required for runtime configuration')
                before_hash=hashlib.sha256(path.read_bytes()).hexdigest()
                path.write_text(updated,encoding='utf-8')
                change.update(path=str(path),before_sha256=before_hash,after_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),restored=False)
                lab.write_json(HERE/'transport-resume.json',change)
                change['reload']=lab.soap('reload config');lab.write_json(HERE/'transport-resume.json',change)
        return super().launch(duration=duration)

    def __init__(self,mode='raid'):
        if mode!='raid': raise ValueError('Only this owned raid is supported')
        super().__init__('raid')
        self._pooled_rpc=False;self._transport=None;self._workers=None
        self._worker_lock=threading.Lock();self._worker_prefix='sanctum-'+str(id(self))
        policy=HERE/'transport-policy.json'
        if policy.exists():
            value=lab.read_json(policy)
            if value.get('enabled'):
                if value.get('sdk_sha256')!=SDK_HASH or value.get('instance')!=INSTANCE or value.get('port')!=self.state['rpc_port']:
                    raise RuntimeError('Persistent transport acceptance belongs to another runtime')
                self.enable_transport()

    def client_executable(self): return SDK

    def enable_transport(self):
        self._pooled_rpc=True
        with self._worker_lock:
            if self._transport is None:self._transport=PersistentRPC(self.state['rpc_port'],self.names)

    def rpc(self,method,params=None):
        if not self._pooled_rpc:return super().rpc(method,params)
        # Retain the launcher's exact process and listener ownership check.
        snapshot=lab.records();record=snapshot.get(self.service,{})
        owned=lab.owned(self.service,snapshot);listener=lab.listener_pid(self.state['rpc_port'])
        if not owned or listener!=record.get('pid'):
            path=HERE/('rpc-preflight-'+str(time.time_ns())+'.json')
            lab.write_json(path,{'instance':lab.INSTANCE,'expected_instance':INSTANCE,'method':method,'service':self.service,'port':self.state['rpc_port'],'record':record,'record_owned':owned,'listener_pid':listener,'rpc_sent':False})
            raise RPCPreflightError('Owned RPC preflight failed before sending; evidence '+str(path))
        if self._transport is None:self.enable_transport()
        value=self._transport.call(method,params)
        if 'error' in value:raise RuntimeError(value['error'])
        return value['result']

    def close_transport(self):
        if self._workers is not None:
            self._workers.shutdown(wait=not threading.current_thread().name.startswith(self._worker_prefix))
            self._workers=None
        if self._transport is not None:
            self._transport.close();evidence=self._transport.evidence();self._transport=None
            evidence.update(instance=INSTANCE,sdk_sha256=SDK_HASH,scope='HTTP requests and constructed connections; no OS memory attribution')
            lab.write_json(HERE/('rpc-transport-'+str(time.time_ns())+'.json'),evidence)

    def stop(self):
        try:return super().stop()
        finally:self.close_transport()

    def each(self,fn):
        if self._pooled_rpc:
            if threading.current_thread().name.startswith(self._worker_prefix):return {n:fn(n) for n in self.names}
            with self._worker_lock:
                if self._workers is None:self._workers=ThreadPoolExecutor(max_workers=10,thread_name_prefix=self._worker_prefix)
                workers=self._workers
            return dict(zip(self.names,workers.map(fn,self.names)))
        with ThreadPoolExecutor(max_workers=10) as pool:
            return dict(zip(self.names,pool.map(fn,self.names)))

    def setup(self):
        # Generic fresh-character creation and offline kit preparation; the
        # local start() forms our raid and enters map615, never Naxxramas.
        self.mode='sanctum'
        try: super().setup()
        finally: self.mode='raid'

    def frame(self,n):
        return self.lua(n,'return {guid=me.guid(),level=me.level(),alive=me.alive(),auras=units.auras(me.guid()),combat=me.in_combat(),health=me.health(),power=me.power(),position=me.position(),group=group.info(),tasks=task.list(),speed=simulation_speed(),now_ms=now()}')

    def status(self):
        result={'phase':self.state['phase'],'instance':INSTANCE,'rpc_port':self.state['rpc_port'],'live_verified':False}
        if lab.owned(self.service):
            actors=self.each(self.frame);result['characters']=actors
            result['live_verified']=len(actors)==10 and all(combat_life(v)=='ordinary_living' and v['level']==80 and v['position']['map']==615 and v['speed']==8 and v['group'] and v['group']['raid'] and len(v['group']['members'])==9 for v in actors.values())
        lab.write_json(self.directory/'status.json',result)
        return result

    def stage_raid(self):
        # Initial preparation only. Native reconnects retain the same raid and
        # instance; no progress, health, equipment or position is reset later.
        if self.state.get('staged'): return
        if not lab.sql("SELECT id FROM acore_world.game_tele WHERE name='RootSanctumEntry';"):
            ident=int(lab.sql('SELECT MAX(id) FROM acore_world.game_tele;'))+1
            lab.sql(f"INSERT INTO acore_world.game_tele (id,position_x,position_y,position_z,orientation,map,name) VALUES ({ident},3228.58,385.86,65.549,1.57,615,'RootSanctumEntry');")
            lab.soap('reload game_tele')
        leader=self.names[0]
        for i,n in enumerate(self.names[1:],1):
            group=self.lua(leader,'return group.info()')
            if not group or not any(m['name']==n for m in group['members']):
                self.lua(leader,'group.invite('+json.dumps(n)+');return true')
                self.wait(lambda:self.lua(n,'return group.invited_by()'),12,'raid invite '+n)
                self.lua(n,'group.accept();return true')
                self.wait(lambda:len((self.lua(leader,'return group.info()') or {}).get('members',[]))==i,12,'raid member '+n)
            if i==1 and not (self.lua(leader,'return group.info()') or {}).get('raid'):
                self.lua(leader,'group.raid();return true')
                self.wait(lambda:(self.lua(leader,'return group.info()') or {}).get('raid'),12,'native raid conversion')
        for n in self.names:
            if self.lua(n,'return me.in_combat()'): raise RuntimeError('Combat before initial staging')
            lab.soap('teleport name '+n+' RootSanctumEntry')
            self.wait(lambda:self.lua(n,"return me.position().map==615 and me.movement().state=='free'"),20,n+' Sanctum entry')
        self.state['staged']=True;self.save()

    def start(self):
        if self.state['phase']!='ready': raise RuntimeError('Run setup first')
        self.launch_ready();self.stage_raid()
        self.wait(lambda:self.status()['live_verified'],35,'ten living level80 raiders in map615 at8x')
        return self.status()


# The reused preparation helper constructs Scenario('raid') for its ordinary
# talent-training logout/reconnect. Bind that construction to our own staging.
scenario.Scenario=SanctumScenario


def initialize():
    lab.select_instance(INSTANCE)
    if hashlib.sha256(SDK.read_bytes()).hexdigest()!=SDK_HASH: raise RuntimeError('Pinned SDK bytes changed')
    path=lab.LAB/'scenarios/raid/plan.json'
    if not path.exists(): lab.write_json(path,lab.read_json(HERE/'plan-template.json'))
    d=SanctumScenario()
    if d.names!=[a['Char'] for a in lab.read_json(HERE/'plan-template.json')['scenario']['Agents']]:
        raise RuntimeError('The owned raid roster differs from this task')
    return d


def prepare(d):
    raid=Raid(INSTANCE)
    directory=HERE/'preparation';directory.mkdir(exist_ok=True)
    source=directory/'source';source.mkdir(exist_ok=True)
    raid.source_scripts={};raid.source_sha256={}
    for name in prep.SOURCE_FILES:
        p=HERE/'reference_raid_tactics.py' if name=='raid_tactics.py' else ROOT/'scripts'/name
        b=p.read_bytes();(source/name).write_bytes(b)
        raid.source_scripts[name]=b.decode('utf-8');raid.source_sha256[name]=hashlib.sha256(b).hexdigest()
    lab.write_json(directory/'source-sha256.json',raid.source_sha256)
    with raid.actor_workers(): prep.prepare(raid,directory)
    print(json.dumps({'prepared':True,'names':d.names}),flush=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=('setup','prepare','status','eval','run','logout'));p.add_argument('--char');p.add_argument('--payload',type=Path);p.add_argument('--seconds',type=float,default=7200);p.add_argument('--budget',type=Path);args=p.parse_args()
    if args.action=='run' and not args.budget:p.error('run requires the selected --budget file')
    if args.budget and args.action!='run':p.error('--budget applies only to run')
    d=initialize()
    if args.action=='setup': d.setup();print(json.dumps(d.status()),flush=True)
    elif args.action=='prepare': prepare(d)
    elif args.action=='status': print(json.dumps(d.status(),indent=2))
    elif args.action=='eval': print(json.dumps(d.lua(args.char or d.names[0],lab.read_json(args.payload)['code']),indent=2))
    elif args.action=='run':
        import progress_budget
        bound=progress_budget.begin(d.directory,args.budget,args.seconds,hashlib.sha256((HERE/'party.lua').read_text().encode()).hexdigest())
        print(json.dumps({'progress_budget_bound':bound}),flush=True)
        import controller
        controller.run(d,args.seconds)
    elif args.action=='logout':
        import controller
        controller.logout(d)


if __name__=='__main__': main()
