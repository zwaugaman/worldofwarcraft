"""Prepare the already verified roster without rebuilding talent tooltips."""
import argparse
import hashlib
import json
import time
import manage

p=argparse.ArgumentParser();p.add_argument('--label',required=True);args=p.parse_args()
if not args.label.replace('-','').isalnum():raise ValueError('Invalid evidence label')
d=manage.initialize();raid=manage.Raid(manage.INSTANCE)
directory=manage.HERE/(args.label+'-preparation');directory.mkdir(exist_ok=True)
raid.source_scripts={};raid.source_sha256={}
for name in manage.prep.SOURCE_FILES:
    path=manage.HERE/'reference_raid_tactics.py' if name=='raid_tactics.py' else manage.ROOT/'scripts'/name
    data=path.read_bytes();(directory/name).write_bytes(data)
    raid.source_scripts[name]=data.decode();raid.source_sha256[name]=hashlib.sha256(data).hexdigest()
manage.lab.write_json(directory/'source-sha256.json',raid.source_sha256)
points=d.each(lambda n:d.lua(n,'return {level=me.level(),points=talents.points(),alive=me.alive(),auras=units.auras(me.guid()),combat=me.in_combat(),position=me.position(),speed=simulation_speed()}'))
manage.lab.write_json(directory/'retained-builds.json',{'policy':'Reuse previously native-verified 71-point builds; do not train, reset talents or replace gear','actors':points})
for n,v in points.items():
    if not(manage.combat_life(v)=='ordinary_living' and not v['combat'] and v['level']==80 and v['speed']==8 and v['position']['map']==615 and v['position']['y']<400):
        raise RuntimeError(n+': not the quiet owned entrance roster')
    if v['points']!=0:raise RuntimeError(n+': retained talent allocation changed')
campaign_path=d.directory/'sanctum-run.json'
campaign=manage.lab.read_json(campaign_path) if campaign_path.exists() else {}
if campaign.get('checkpoints'):
    from completion import saved_progress
    names=','.join("'"+n+"'" for n in d.names)
    character_rows=manage.lab.sql('SELECT name,level,health,map,instance_id,online FROM acore_characters.characters WHERE name IN ('+names+');').splitlines()
    instance_rows=manage.lab.sql('SELECT id,map,difficulty,completedEncounters,data FROM acore_characters.instance WHERE map=615;').splitlines()
    retained=saved_progress(d.names,character_rows,instance_rows,campaign['checkpoints'])
    manage.lab.write_json(directory/'retained-progress.json',{'check':retained,'character_rows':character_rows,'instance_rows':instance_rows})
    if not retained['passed']:raise RuntimeError('Retained native progress mismatch: '+retained['reason'])
equipment=d.each(lambda n:d.lua(n,'return {broken=items.broken(),stats=me.stats()}'))
manage.lab.write_json(directory/'equipment-readiness.json',equipment)
if any(v['broken'] for v in equipment.values()):raise RuntimeError('Equipped items are broken; repair before preparation')
if any(equipment[n]['stats'].get('defense_rating',0)<689 for n in d.names[:2]):raise RuntimeError('Tank defense is below the verified preparation floor')
supplies={}
for actor in d.agents:
    entries=[item['Entry'] for item in actor['Kit'].get('Items',[])]
    supplies[actor['Char']]=d.lua(actor['Char'],'local counts={} for _,id in ipairs('+manage.prep.lua_value(entries)+') do counts[tostring(id)]=items.count(id) end;return counts')
manage.lab.write_json(directory/'supplies.json',supplies)
for actor in d.agents:
    for item in actor['Kit'].get('Items',[]):
        if item['Entry']==44614:continue  # Optional combat resurrection reagent.
        if supplies[actor['Char']].get(str(item['Entry']),0)<=0:
            raise RuntimeError(actor['Char']+': declared preparation supply exhausted: '+str(item['Entry']))
required={
 'Ascot':['Taunt','Shield Slam','Defensive Stance'],
 'Balfour':['Righteous Fury','Holy Shield'],
 'Coralie':['Greater Heal','Resurrection'],
 'Delwyn':['Holy Light','Beacon of Light','Divine Plea'],
 'Elowen':['Wild Growth','Nourish','Remove Curse'],
 'Florian':['Sinister Strike','Eviscerate'],
 'Geraint':['Frostbolt','Counterspell','Remove Curse'],
 'Helvia':['Shadow Bolt','Corruption','Summon Felhunter'],
 'Isolde':['Auto Shot','Steady Shot'],
 'Jorvik':['Chain Heal','Lesser Healing Wave']}
kit={}
for n,names in required.items():
    if n=='Balfour':names=names+['Hand of Reckoning','Righteous Defense']
    code='local r={} for _,name in ipairs('+manage.prep.lua_value(names)+') do local s=spells.find(name);r[name]=s and s.id or false end;return r'
    kit[n]=d.lua(n,code)
manage.lab.write_json(directory/'combat-kit.json',kit)
for n,names in required.items():
    if any(not kit[n].get(name) for name in names):raise RuntimeError(n+': required native combat spell is not known')
if not (kit['Balfour'].get('Hand of Reckoning') or kit['Balfour'].get('Righteous Defense')):
    raise RuntimeError('Balfour: neither native paladin taunt is known')
read='return {level=me.level(),alive=me.alive(),combat=me.in_combat(),health=me.health(),power=me.power(),position=me.position(),pet=pet.info(),shadow=units.has_aura(me.guid(),48170) or units.has_aura(me.guid(),48169),speed=simulation_speed()}'
report={'retained_builds':True,'phases':[]}

def pets(label):
    try:
        manage.prep.prepare_pets(raid,directory,label=label)
        report['phases'].append(label)
    except RuntimeError as original:
        # Preserve the refused/timed-out request and its completed cleanup.
        # Only fresh, stable native pet state permits the next phase.
        if str(original)!=f'{label}: preparation action failed; see {directory}':raise
        cleanup=manage.lab.read_json(directory/(label+'-cleanup.json'))
        intent=manage.lab.read_json(directory/(label+'-ownership.json'))
        if not intent.get('owner') or cleanup.get('owner')!=intent['owner'] or cleanup.get('errors') or set(cleanup.get('acknowledged',[]))!={'Helvia','Isolde'}:
            raise
        evidence={'original_error':str(original),'request_relabelled':False,'samples':[]}
        report.setdefault('pet_settling',{})[label]=evidence
        code='local p=pet.info();local u=p and units.observe(p.guid);return {alive=me.alive(),combat=me.in_combat(),now_ms=now(),speed=simulation_speed(),pet=p,entry=u and u.entry}'
        end=time.monotonic()+10;stable={};started=None
        while time.monotonic()<end:
            values={n:d.observe_readonly(n,code)[0] for n in ('Helvia','Isolde')}
            evidence['samples'].append(values);ready=True
            now_ms=max(v['now_ms'] for v in values.values());started=now_ms if started is None else started
            if now_ms-started>30000:break
            for n,v in values.items():
                pet=v.get('pet') or {};hp=pet.get('health') or {};expected=417 if n=='Helvia' else 7432
                valid=v['speed']==8 and v['alive'] and not v['combat'] and v.get('entry')==expected and pet.get('level')==80 and hp.get('current',0)>0 and hp.get('current')==hp.get('max') and bool(pet.get('spells'))
                key=(pet.get('guid'),hp.get('max'))
                if not valid:stable.pop(n,None);ready=False;continue
                if n not in stable or stable[n][0]!=key:stable[n]=(key,v['now_ms']);ready=False
                elif v['now_ms']-stable[n][1]<1000:ready=False
            if ready:
                evidence['native_postconditions_observed']=True;report['phases'].append(label+'_late_postconditions');return
            time.sleep(.1)
        raise original

try:
    with raid.actor_workers():
        pets('pet-actions')
        manage.prep.prepare_buffs(raid,directory);report['phases'].append('buffs')
        pets('post-buff-pet-actions')
        report['pet_control']={}
        for n in ('Helvia','Isolde'):
            before=d.lua(n,'return pet.info()')
            if not before:raise RuntimeError(n+': prepared pet disappeared')
            row={'before':before,'policy':'passive; explicit controlled attacks only'};report['pet_control'][n]=row
            if before.get('react')!='passive':row['request']=d.lua(n,'return pet.react("passive")')
            row['after']=d.lua(n,'return pet.info()')
            if not row['after'] or row['after'].get('react')!='passive':raise RuntimeError(n+': passive pet state is unconfirmed')
        manage.prep.prepare_phase(raid,{a['Char']:{'phase':'rest'} for a in raid.actors},directory,'rest-actions');report['phases'].append('rest')
    deadline=time.monotonic()+15
    while True:
        actors=d.each(lambda n:d.observe_readonly(n,read)[0]);report['actors']=actors
        okay=all(v['alive'] and not v['combat'] and v['health']['current']==v['health']['max'] and
                 (v['power']['type']!='mana' or v['power']['current']>=v['power']['max']*.98) and v['shadow'] for v in actors.values())
        if okay:report['passed']=True;break
        if time.monotonic()>=deadline:raise RuntimeError('Live preparation postconditions did not settle')
        time.sleep(.25)
    print(json.dumps({'prepared':True,'roles':d.plan['roles'],'evidence':str(directory)}),flush=True)
finally:
    manage.lab.write_json(directory/'readiness.json',report)
