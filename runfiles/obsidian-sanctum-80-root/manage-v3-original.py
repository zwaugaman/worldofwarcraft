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

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import windows_lab as lab
import scenario
OriginalScenario=scenario.Scenario
from raid_concurrency import Raid
import reference_raid_tactics as prep

INSTANCE='deadmines'
SDK=ROOT/'var/local/compatibility/unit-observation/candidate/azsdk.exe'
SDK_HASH='13782b3fbf7c5783bcae9610d3e3869d523b35861b241d4596e2c06d0db870bc'
BOSSES={30449:'Vesperon',30452:'Tenebron',30451:'Shadron',28860:'Sartharion'}
ENTRY={'x':3228.58,'y':385.86,'z':65.549}


class SanctumScenario(OriginalScenario):
    def __init__(self,mode='raid'):
        if mode!='raid': raise ValueError('Only this owned raid is supported')
        super().__init__('raid')

    def client_executable(self): return SDK

    def each(self,fn):
        with ThreadPoolExecutor(max_workers=10) as pool:
            return dict(zip(self.names,pool.map(fn,self.names)))

    def setup(self):
        # Generic fresh-character creation and offline kit preparation; the
        # local start() forms our raid and enters map615, never Naxxramas.
        self.mode='sanctum'
        try: super().setup()
        finally: self.mode='raid'

    def frame(self,n):
        return self.lua(n,'return {guid=me.guid(),level=me.level(),alive=me.alive(),health=me.health(),power=me.power(),position=me.position(),group=group.info(),tasks=task.list(),speed=simulation_speed(),now_ms=now()}')

    def status(self):
        result={'phase':self.state['phase'],'instance':INSTANCE,'rpc_port':self.state['rpc_port'],'live_verified':False}
        if lab.owned(self.service):
            actors=self.each(self.frame);result['characters']=actors
            result['live_verified']=len(actors)==10 and all(v['alive'] and v['level']==80 and v['position']['map']==615 and v['speed']==8 and v['group'] and v['group']['raid'] and len(v['group']['members'])==9 for v in actors.values())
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
    p=argparse.ArgumentParser();p.add_argument('action',choices=('setup','prepare','status','eval','run','logout'));p.add_argument('--char');p.add_argument('--payload',type=Path);p.add_argument('--seconds',type=float,default=7200);args=p.parse_args()
    d=initialize()
    if args.action=='setup': d.setup();print(json.dumps(d.status()),flush=True)
    elif args.action=='prepare': prepare(d)
    elif args.action=='status': print(json.dumps(d.status(),indent=2))
    elif args.action=='eval': print(json.dumps(d.lua(args.char or d.names[0],lab.read_json(args.payload)['code']),indent=2))
    elif args.action=='run':
        import controller
        controller.run(d,args.seconds)
    elif args.action=='logout':
        import controller
        controller.logout(d)


if __name__=='__main__': main()
