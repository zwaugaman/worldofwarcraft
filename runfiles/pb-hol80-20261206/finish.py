"""Complete all four saved Halls of Lightning encounters with the owned bot party."""
from run import *

BOSSES=[('General Bjarngrim',28586,0),('Volkhan',28587,3),('Ionar',28546,1),('Loken',28923,2)]


class FullClear:
 def __init__(self):
  select();self.party=Party();self.path=HERE/'full-clear-state.json'
  self.state=lab.read_json(self.path) if self.path.exists() else {'phase':'ready','boss_kills':lab.read_json(HERE/'dungeon-state.json')['boss_kills'],'steps':0,'paid_calls':0,'recovery':str(HERE/'between-attempt-recovery.json')}
  self.seen=set();self.since=0;self.last_db=0;self.stall_at=time.monotonic();self.last_pose=None

 def record(self,phase,**values):
  self.state.update(phase=phase,updated_epoch=time.time(),**values);save(self.path,self.state)
  print(json.dumps({'phase':phase,**{k:v for k,v in values.items() if k in ('boss','steps','reason','target_name','bosses_done')}},separators=(',',':')),flush=True)

 def config(self,**values):
  return self.party.lua(';'.join('hol80_config['+json.dumps(k)+']='+lua_table(v) for k,v in values.items())+';return true')

 def sample(self):
  return self.party.lua('return {now=now(),alive=me.alive(),ghost=me.ghost(),health=me.health(),power=me.power(),position=me.position(),combat=me.in_combat(),group=group.info(),units=units.nearby(65),threats=units.threats(),driver=hol80_state,events=combat.log('+str(self.since)+')}')

 def events(self,s):
  for event in s.get('events') or []:
   key=json.dumps(event,sort_keys=True,separators=(',',':'))
   if key in self.seen:continue
   self.seen.add(key)
   if event.get('kind')=='kill' and (event.get('dst')or{}).get('entry') in [e for _,e,_ in BOSSES]:
    self.state['boss_kills'][str(event['dst']['entry'])]=event
    self.record('boss_kill_witness',boss=event['dst'].get('name'),bosses_done=len(self.state['boss_kills']))
  if s.get('events'):self.since=max(self.since,max(e.get('t',0) for e in s['events'])-10)

 def saved(self):
  raw=lab.sql('SELECT data FROM acore_characters.instance WHERE id=1 AND map=602;',timeout=8)
  tokens=raw.split();assert tokens[:3]==['H','O','L']
  states=list(map(int,tokens[3:7]));self.state['native_save']={'instance':1,'map':602,'raw':raw,'states':states};return states

 def ready(self,s):
  return s['alive'] and s['health']['current']>=s['health']['max']*.9 and len(s['group']['members'])==4 and all(m['online'] and m['alive'] and m.get('health',{}).get('current',0)>=m.get('health',{}).get('max',1)*.85 and (m.get('power',{}).get('type')!='mana' or m['power']['current']>=m['power']['max']*.5) for m in s['group']['members'])

 def native_follow(self,flee=False):
  for n in NAMES[1:]:
   command='flee' if flee and n!='Holpriest' else 'follow'
   self.party.lua('chat.whisper('+json.dumps(n)+','+json.dumps(command)+');return true')

 def start(self):
  self.party.lua('task.stop("pb_zulfarrak_tank");task.stop("forge_cross");task.stop("hol80_tank");hol80_config={deadline_ms=now()+10800000,hold=true,ready=false,march=false};'+(HERE/'hol80.lua').read_text(encoding='utf-8'))
  self.since=self.party.lua('return now()');self.native_follow();self.record('controller_started',source_sha256=hashlib.sha256((HERE/'hol80.lua').read_bytes()).hexdigest())

 def march(self,output):
  self.native_follow(flee=True)
  self.config(march=True,point={'x':1332.38,'y':-102.078,'z':56.801},target=None,hold=False,ready=True)
  self.record('forge_march')
  end=time.monotonic()+120
  try:
   while time.monotonic()<end:
    s=self.sample();self.events(s);self.state['sample']=s
    output.write(json.dumps({'epoch':time.time(),'phase':'forge_march','sample':s},separators=(',',':'))+'\n');output.flush();save(self.path,self.state)
    if not s['alive']:raise RuntimeError('Warrior died during forge march')
    p=s['position']
    if p['z']>52 and p['y']>-135:
     self.config(march=False,point=None,hold=True);self.native_follow();self.record('forge_upper_gallery',sample=s);return
    if (s.get('driver')or{}).get('movement_error'):
     self.record('march_movement_observed',movement_error=s['driver']['movement_error'])
    time.sleep(.7)
   raise RuntimeError('Forge march deadline without upper-gallery arrival')
  finally:
   self.config(march=False,point=None,hold=True);self.native_follow()

 def run(self,seconds=10800):
  self.start();end=time.monotonic()+seconds;point=None;point_since=0;last_combat=time.monotonic();last_phase=None
  with (HERE/'full-clear-observations.jsonl').open('a',encoding='utf-8') as output:
   try:
    while time.monotonic()<end:
     self.state['steps']+=1;s=self.sample();self.events(s);self.state['sample']=s
     if time.monotonic()-self.last_db>4:states=self.saved();self.last_db=time.monotonic()
     else:states=self.state['native_save']['states']
     remaining=[b for b in BOSSES if not(states[b[2]]==3 and str(b[1]) in self.state['boss_kills'])]
     output.write(json.dumps({'epoch':time.time(),'phase':self.state['phase'],'sample':s},separators=(',',':'))+'\n');output.flush();save(self.path,self.state)
     if not remaining:
      self.config(hold=True,point=None,target=None,ending=True)
      self.record('all_four_bosses_defeated',completed=True,completed_epoch=time.time(),sample=s);return
     name,entry,index=remaining[0]
     group=s['group']['members'];alive=s['alive'] and len(group)==4 and all(m['alive'] for m in group)
     combat=s['combat'] or bool(s['threats']) or any(m.get('in_combat') for m in group)
     if not alive:
      self.config(hold=True,point=None,target=None,march=False)
      self.record('ordinary_recovery',boss=name)
      if not s['alive'] and all(not m['alive'] for m in group):raise RuntimeError('Full party wipe; saved lockout requires recovery')
      time.sleep(1);continue
     if combat:
      point=None;self.config(point=None,hold=True);last_combat=time.monotonic();time.sleep(.7);continue
     p=s['position']
     if entry==28587 and p['z']<42 and p['y']<-65:
      self.march(output);point=None;continue
     if not self.ready(s):
      self.config(hold=True,point=None,target=None);point=None
      if last_phase!='rest':self.record('resting',boss=name);last_phase='rest'
      time.sleep(1);continue
     targets=[u for u in s['units'] if u.get('alive') and u.get('attackable') and u.get('reaction')=='hostile' and u.get('entry') and not u.get('player') and not u.get('tapped_by_other') and u.get('type')!='critter' and u.get('distance',999)<=30 and abs(u.get('z',-999)-p['z'])<10 and u.get('in_sight') is True]
     if targets:
      u=min(targets,key=lambda a:a['distance']);self.config(hold=False,point=None,target=u['guid']);point=None
      if last_phase!=u['guid']:self.record('pulling',boss=name,target_name=u.get('name'));last_phase=u['guid']
      time.sleep(.8);continue
     if point:
      distance=math.dist([p[k] for k in ('x','y','z')],[point[k] for k in ('x','y','z')])
      if distance<=4 or time.monotonic()-point_since>15:point=None
      else:time.sleep(.6);continue
     rows=lab.sql(f'SELECT position_x,position_y,position_z FROM acore_world.creature WHERE map=602 AND id={entry} LIMIT 1;').split('\t')
     dest=dict(zip(('x','y','z'),map(float,rows)))
     route=task(self.party,'return await(world.path('+','.join(str(dest[k]) for k in ('x','y','z'))+'),20)',30)
     points=(route.get('data')or{}).get('waypoints')or[]
     if not route.get('ok') or len(points)<2:raise RuntimeError('No verified route to '+name+': '+str(route.get('error')))
     previous=points[0];distance=0;point=previous
     for nxt in points[1:]:
      delta=math.dist([previous[k] for k in ('x','y','z')],[nxt[k] for k in ('x','y','z')])
      if distance+delta>18:
       f=(18-distance)/delta;point={k:previous[k]+(nxt[k]-previous[k])*f for k in ('x','y','z')};break
      point=nxt;previous=nxt;distance+=delta
     point={k:point[k] for k in ('x','y','z')};point_since=time.monotonic()
     self.config(hold=False,ready=True,target=None,point=point)
     self.record('walking',boss=name,point=point);last_phase='walking'
     time.sleep(.6)
   finally:
    self.config(hold=True,point=None,target=None,march=False);self.native_follow()
  raise RuntimeError('Full-clear watchdog reached; goal remains incomplete')


if __name__=='__main__':
 d=FullClear()
 try:d.run()
 except Exception as e:d.record('needs_recovery',reason=str(e));raise
