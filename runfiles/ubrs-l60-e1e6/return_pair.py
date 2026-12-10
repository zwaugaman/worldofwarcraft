"""Return the main tank with a healer along the recently cleared stair landings."""
import json,math,time
import manage as m

m.lab.select_instance(m.INSTANCE)
d=m.Dungeon();record=m.owner_state(d);pair=['Alaric','Brenna']
points=[(102.43,-319.167,65.4635),(125.358,-340.465,70.8752),(215.157,-334.733,76.8124),(192.74,-258.394,76.8603),(175.127,-258.945,91.5603),(112,-260.3,91.6),(90.5,-246,105.6),(134.8,-254.7,110.8)]
observations=[];last_print=0
for index,(x,y,z) in enumerate(points):
    point=dict(x=x,y=y,z=z);deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        live={n:d.lua(n,'return {owner=upperblackrock_owner,p=me.position(),alive=me.alive(),combat=me.in_combat(),hp=me.health(),mp=me.power(),phase=upperblackrock_state.phase,last=upperblackrock_state.last_result}') for n in pair}
        assert all(a['owner']==record['owner'] and a['alive'] and a['p']['map']==229 for a in live.values()),live
        p=live['Alaric']['p'];distance=math.dist([p[k] for k in ('x','y','z')],[x,y,z])
        together=math.dist([p[k] for k in ('x','y','z')],[live['Brenna']['p'][k] for k in ('x','y','z')])<16
        healthy=all(a['hp']['current']/a['hp']['max']>=.95 and (a['mp']['type']!='mana' or a['mp']['current']/a['mp']['max']>=.95) for a in live.values())
        quiet=all(not a['combat'] for a in live.values())
        reached=distance<5 and abs(p['z']-z)<3 and together and quiet
        advance=not reached and quiet and healthy and together
        for n in pair:d.lua(n,'if upperblackrock_owner~='+m.literal(record['owner'])+' then error("owner changed") end;upperblackrock_config.point='+m.literal(point)+';upperblackrock_config.advance='+m.literal(advance)+';return true')
        if time.monotonic()-last_print>8:
            a={'leg':index+1,'point':point,'distance':round(distance,1),'healthy':healthy,'together':together,'quiet':quiet,'live':live}
            observations.append(a);m.lab.write_json(d.directory/'tank-healer-return-live.json',{'observations':observations[-60:]})
            print(json.dumps({k:v for k,v in a.items() if k!='live'}),flush=True);last_print=time.monotonic()
        if reached:break
        time.sleep(.4)
    else:raise TimeoutError('Return pair stalled on leg '+str(index+1))
for n in d.names:d.lua(n,'upperblackrock_config.leader="2";upperblackrock_config.advance=false;return true')
m.lab.write_json(d.directory/'tank-healer-return-completed.json',{'landings':points,'final':live,'observations':observations})
p=m.lab.read_json(m.HERE/'layout.json')
for phase in p['phases']:
    if phase['name']=='Return: upper workshop':phase['point']={'x':134.8,'y':-254.7,'z':110.8}
m.lab.write_json(m.HERE/'layout.json',p)
m.lab.write_json(d.directory/'chat-control.json',{})
print('Tank and healer have returned to the safe upper landing; original leader restored for all ten',flush=True)
