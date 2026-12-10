"""Read-only ammunition gate; grants and ammunition selection are separate actions."""
import time
import windows_lab as lab

def require_spell_reagents(raid,requirements):
 """Read caller-declared, source-verified spell/reagent requirements; never grant."""
 names={a['Char'] for a in raid.actors}
 for name,plan in requirements.items():
  if name not in names or type(plan.get('spell')) is not int or plan['spell']<=0:raise ValueError('Owned character and positive spell ID required')
  reagents=plan.get('reagents')
  if not isinstance(reagents,dict) or not reagents or any(type(i) is not int or i<=0 or type(n) is not int or n<=0 for i,n in reagents.items()):raise ValueError('Positive reagent IDs and minimum counts required')
 report={'source':'read-only known spell and existing bag counts; native cast acceptance remains separate','actors':{}}
 for name,plan in requirements.items():
  counts=','.join('["'+str(i)+'"]=items.count('+str(i)+')' for i in plan['reagents'])
  observed=raid.lua(name,'return {known=spells.known('+str(plan['spell'])+'),counts={'+counts+'}}')
  passed=isinstance(observed,dict) and observed.get('known') is True
  rows={}
  for item,minimum in plan['reagents'].items():
   count=(observed.get('counts') or {}).get(str(item)) if isinstance(observed,dict) else None
   ok=type(count) is int and count>=minimum;passed=passed and ok
   rows[str(item)]={'minimum':minimum,'count':count,'passed':ok}
  report['actors'][name]={'spell':plan['spell'],'known':observed.get('known') if isinstance(observed,dict) else None,'reagents':rows,'passed':passed}
  if not passed:
   error=RuntimeError(name+': required spell reagent readiness is missing or unknown');error.supply_evidence=report;raise error
 return report

def require_level80_rebirth_supplies(raid):
 # Installed3.3.5 Spell.dbc48477: reagent44614, count1. Do not use this
 # level80 contract for lower-rank leveling spells with different reagents.
 return require_spell_reagents(raid,{a['Char']:{'spell':48477,'reagents':{44614:1}} for a in raid.actors if a.get('Class')=='druid'})

def require_level80_blessing_supplies(raid):
 # One complete fresh class-wide buff set for this ten-person raid has nine
 # player classes. Native Greater Blessing casts consume one Symbol per class.
 # This declared reserve is checked before buffs; it never grants inventory.
 return require_spell_reagents(raid,{a['Char']:{'spell':48934,'reagents':{21177:9}} for a in raid.actors if a.get('Class')=='paladin'})

def require_level80_preparation_reagents(raid):
 # Installed Spell.dbc: Gift48470 ->44605; Prayer48162/48074/48170
 # ->44615; Brilliance43002 ->17020. One fresh set for two five-player
 # groups requires two Gifts, six Prayers and two Brilliance casts.
 plans={'druid':{'spell':48470,'reagents':{44605:2}},
        'priest':{'spell':48162,'reagents':{44615:6}},
        'mage':{'spell':43002,'reagents':{17020:2}}}
 return require_spell_reagents(raid,{a['Char']:plans[a['Class']] for a in raid.actors if a.get('Class') in plans})
def require_ranged_supplies(raid,roster=None,*,minimum=1000):
 if type(minimum) is not int or minimum<=0:raise ValueError('Positive integer ammunition minimum required')
 report={}
 for actor in raid.actors:
  if actor.get('Spec')!='marksmanship':continue
  name=actor['Char'];items=roster[name].get('items') if roster is not None else raid.lua(name,'return items.list()')
  if not isinstance(items,list):raise RuntimeError(name+': ammunition inventory unknown')
  metadata_reads=[];deadline=time.monotonic()+2
  while any(i.get('class')=='' and i.get('name')=='' for i in items):
   unknown=[i.get('entry') for i in items if i.get('class')=='' and i.get('name')=='']
   metadata_reads.append({'unknown_entries':unknown})
   if not callable(getattr(raid,'lua',None)) or time.monotonic()>=deadline:
    raise RuntimeError(name+': ammunition inventory metadata remains unknown')
   time.sleep(.1)
   with lab.deadline_scope(deadline):items=raid.lua(name,'return items.list()')
   if not isinstance(items,list):raise RuntimeError(name+': ammunition inventory unknown')
  weapons=[i for i in items if i.get('equipped') is True and i.get('bag_slot')==17 and i.get('class')=='weapon']
  if len(weapons)!=1 or weapons[0].get('subclass') not in (2,3,18):raise RuntimeError(name+': hunter ranged weapon unknown')
  ammo_type=3 if weapons[0]['subclass']==3 else 2
  count=sum(i['count'] for i in items if i.get('class')=='projectile' and i.get('subclass')==ammo_type and i.get('usable') is True and type(i.get('count')) is int and i['count']>0)
  report[name]={'compatible_ammunition_count':count,'minimum':minimum,'weapon_entry':weapons[0]['entry'],'metadata_reobservations':metadata_reads,'equipped_ammunition_selection':'not independently observed'}
  if count<minimum:raise RuntimeError(f'{name}: compatible ammunition {count} below preparation minimum {minimum}')
 return report
