"""Full Halls of Lightning continuation using native AI on all five actors."""
from run import *
from playerbots_runtime.native import Native

BOSSES=[('General Bjarngrim',28586,0),('Volkhan',28587,3),('Ionar',28546,1),('Loken',28923,2)]

class NativeClear:
 def __init__(self):
  select();self.party=Party();self.native=Native(lab.PORTS['soap'],timeout=5)
  self.path=HERE/'native-clear-state.json'
  self.state=lab.read_json(self.path) if self.path.exists() else {'phase':'ready','boss_kills':lab.read_json(HERE/'dungeon-state.json')['boss_kills'],'paid_model_calls':0,'all_five_native':True,'steps':0}
  self.since=self.state.get('last_event_t',0);self.seen=set();self.last_go=0;self.last_pose=None;self.last_boss=None

 def record(self,phase,**data):
  self.state.update(phase=phase,updated_epoch=time.time(),**data);save(self.path,self.state)
  print(json.dumps({'phase':phase,**{k:v for k,v in data.items() if k in ('boss','reason','bosses_done')}},separators=(',',':')),flush=True)

 def snapshot(self):
  return wait(self._snapshot,15,'fresh exact native party snapshot')

 def _snapshot(self):
  v=self.native.request('status');rows=[r for r in v['actors'] if r['snapshot']['name'] in NAMES]
  if len(rows)!=5 or any(r.get('age_ms',99999)>1500 for r in rows):raise RuntimeError('Fresh exact native roster not observed')
  result={r['snapshot']['name']:r['snapshot'] for r in rows}
  if any(not a['native_ai_attached'] or a['native_suspended'] for a in result.values()):raise RuntimeError('Native class AI is not active on all five actors')
  if len({(a['map'],a['instance']) for a in result.values()})!=1 or result[NAMES[0]]['map']!=602:raise RuntimeError('Native party is split or outside the dungeon')
  return v,result

 def go(self,point):
  text='go '+';'.join(str(point[k]) for k in ('x','y','z'))
  for n in NAMES:self.party.lua('chat.whisper('+json.dumps(n)+','+json.dumps(text)+');return true')
  self.last_go=time.monotonic();self.state['destination']=point

 def run(self):
  # Enabling selfbot was separately confirmed; do not toggle it here.
  _,initial=self.snapshot()
  if not any(a['combat'] for a in initial.values()):
   for n in NAMES[1:]:self.party.lua('chat.whisper('+json.dumps(n)+',"follow");return true')
  self.record('native_controller_started')
  end=time.monotonic()+10800
  with (HERE/'native-clear-observations.jsonl').open('a',encoding='utf-8') as output:
   while time.monotonic()<end:
    self.state['steps']+=1;native,actors=self.snapshot();leader=actors[NAMES[0]]
    sdk=self.party.lua('return {events=combat.log('+str(self.since)+'),units=units.nearby(70),auras=me.auras()}')
    for event in sdk.get('events')or[]:
     key=json.dumps(event,sort_keys=True,separators=(',',':'))
     if key in self.seen:continue
     self.seen.add(key)
     if event.get('kind')=='kill' and (event.get('dst')or{}).get('entry') in [e for _,e,_ in BOSSES]:
      self.state['boss_kills'][str(event['dst']['entry'])]=event;self.record('boss_kill_witness',boss=event['dst'].get('name'),bosses_done=len(self.state['boss_kills']))
    if sdk.get('events'):self.since=max(self.since,max(e.get('t',0) for e in sdk['events'])-10)
    self.state['last_event_t']=self.since
    raw=lab.sql('SELECT data FROM acore_characters.instance WHERE id=1 AND map=602;',timeout=8);tokens=raw.split();assert tokens[:3]==['H','O','L'];states=list(map(int,tokens[3:7]))
    self.state.update(actors=actors,native_save={'raw':raw,'states':states,'instance':1,'map':602},native_boot=native['boot_id'])
    output.write(json.dumps({'epoch':time.time(),'native':native,'sdk':sdk,'save':raw},separators=(',',':'))+'\n');output.flush();save(self.path,self.state)
    remaining=[b for b in BOSSES if not(states[b[2]]==3 and str(b[1]) in self.state['boss_kills'])]
    if not remaining:self.record('all_four_bosses_defeated',completed=True,completed_epoch=time.time());return
    name,entry,index=remaining[0]
    if any(not a['alive'] for a in actors.values()):
     self.record('native_recovery',boss=name)
     if all(not a['alive'] for a in actors.values()):raise RuntimeError('Native full-party wipe; preserve lockout for recovery')
     time.sleep(1);continue
    combat=any(a['combat'] for a in actors.values())
    if combat:
     if self.state['phase']!='native_combat':self.record('native_combat',boss=name)
     time.sleep(1);continue
    healthy=all(a['health']>=a['max_health']*.85 and (a['class_id']not in(5,8,7) or a['power']>=a['max_power']*.35) for a in actors.values())
    if not healthy:
     if self.state['phase']!='resting':self.record('resting',boss=name)
     time.sleep(1);continue
    target=next((u for u in sdk['units'] if u.get('entry')==entry and u.get('alive') and u.get('distance',999)<=45 and abs(u.get('z',-999)-leader['z'])<10),None)
    if target:
     if time.monotonic()-self.last_go>5:
      self.party.lua('combat.target('+json.dumps(target['guid'])+');chat.whisper("Holtank","attack");return true')
      self.last_go=time.monotonic();self.record('native_boss_pull',boss=name,target=target)
     time.sleep(1);continue
    if time.monotonic()-self.last_go>6:
     rows=lab.sql(f'SELECT position_x,position_y,position_z FROM acore_world.creature WHERE map=602 AND id={entry} LIMIT 1;').split('\t');destination=dict(zip(('x','y','z'),map(float,rows)))
     self.go(destination);self.record('native_route',boss=name,destination=destination)
    time.sleep(1)
  raise RuntimeError('Native full-clear watchdog reached without completion')

if __name__=='__main__':
 d=NativeClear()
 try:d.run()
 except Exception as error:d.record('needs_recovery',reason=str(error));raise
