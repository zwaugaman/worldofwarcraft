"""Continue the saved dungeon with an SDK tank and ordinary native companions."""
from run import *


class Ordinary:
    def __init__(self):
        select();self.party=Party()
        self.path=HERE/'ordinary-state.json'
        self.state=lab.read_json(self.path) if self.path.exists() else {'phase':'saved_before_recovery','boss_kills':lab.read_json(HERE/'dungeon-state.json')['boss_kills'],'paid_calls':0,'steps':0,'events':[]}
        self.seen=set()

    def record(self,phase,**values):
        self.state.update(phase=phase,updated_epoch=time.time(),**values);save(self.path,self.state)
        print(json.dumps({'phase':phase,**{k:v for k,v in values.items() if k in ('boss','reason','steps','target_name')}},separators=(',',':')),flush=True)

    def sample(self):
        return self.party.lua('return {now=now(),position=me.position(),alive=me.alive(),health=me.health(),combat=me.in_combat(),group=group.info(),units=units.nearby(65),threats=units.threats(),driver=pb_zf_state,events=combat.log(' + str(self.state.get('since',0)) + ')}')

    def config(self,**values):
        return self.party.lua(';'.join('pb_zf_config['+json.dumps(k)+']='+lua_table(v) for k,v in values.items())+';return true')

    def start(self):
        if not lab.owned('world'):
            from playerbots_policy_config import configure
            configure(selfbot_level=0,managed_account_id=0,handoff_enabled=False)
            lab.start(1,mode='server');lab.wait_for_ready(240)
        self.party.start()
        self.party.lua('pb_zf_config={deadline_ms=now()+10800000,hold=true,ready=false};'+(HERE/'tank.lua').read_text())
        self.state['since']=self.party.lua('return now()')
        self.record('ordinary_native_mode',baseline=self.sample(),mission_wrapper_disabled=True,administrative_revival=False)

    def forge(self):
        self.party.lua('task.stop("pb_zulfarrak_tank");return true')
        for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+','+json.dumps('follow' if name=='Holpriest' else 'flee')+');return true')
        source='''hol_cross={done=false};task.spawn("forge_cross",function()
          for _,name in ipairs({"Shield Wall","Last Stand"})do local p=spells.find(name);if p and spells.check(p.id,me.guid()).usable then await(spells.cast(p.id,me.guid()),3) end end
          hol_cross.result=act.travel{points={{x=1342,y=-132,z=55.1}},stop_on_danger=false,tolerance=3};hol_cross.done=true end);return true'''
        self.party.lua(source)
        self.record('forge_transit')
        end=time.monotonic()+100
        with (HERE/'ordinary-forge.jsonl').open('a',encoding='utf-8') as output:
            while time.monotonic()<end:
                sample=self.sample()
                result=self.party.lua('return hol_cross')
                output.write(json.dumps({'epoch':time.time(),'sample':sample,'travel':result},separators=(',',':'))+'\n');output.flush()
                if not sample['alive']:raise RuntimeError('Tank died during ordinary forge transit')
                if result.get('done'):
                    if not (result.get('result') or {}).get('ok'):raise RuntimeError('Forge route refused: '+str((result.get('result') or {}).get('error')))
                    if all(m.get('alive') and (m.get('position') or {}).get('z',0)>48 for m in sample['group']['members']):break
                for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+','+json.dumps('follow' if name=='Holpriest' else 'flee')+');return true')
                time.sleep(1)
            else:raise RuntimeError('Forge traversal timeout')
        for name in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(name)+',"follow");return true')
        self.party.lua('pb_zf_config={deadline_ms=now()+10800000,hold=true,ready=false};'+(HERE/'tank.lua').read_text())
        self.record('forge_crossed',sample=sample)


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['start','sample','forge']);args=p.parse_args();d=Ordinary()
    if args.command=='start':d.start()
    elif args.command=='forge':d.forge()
    else:print(json.dumps(d.sample(),indent=2))


if __name__=='__main__':main()
