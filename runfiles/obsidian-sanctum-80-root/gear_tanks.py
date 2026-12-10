"""Add/equip five ordinary nonraid items on the two owned tanks, preserving progress."""
import json
import manage

d=manage.initialize()
changes=[(36993,'trinket1'),(27891,'trinket2'),(41116,'wrists'),(41357,'hands'),(44407,'chest')]
receipt={'policy':'level80 usable nonraid items, quality<=rare and ilvl<=200; observed defense rating>=689','characters':{}}
for a in d.agents[:2]:
    name=a['Char']
    guard=d.lua(name,'return me.alive() and not me.ghost() and not me.in_combat() and me.position().map==615')
    if not guard: raise RuntimeError(name+' must have completed native recovery before preparation')
    before=d.lua(name,'return {stats=me.stats(),gear=me.gear(),position=me.position()}')
    row={'before':before,'changes':[]};receipt['characters'][name]=row
    for entry,slot in changes:
        legal=manage.lab.sql(f'SELECT COUNT(*) FROM acore_world.item_template WHERE entry={entry} AND Quality<=3 AND ItemLevel<=200 AND RequiredLevel<=80 AND RequiredSkill=0 AND RequiredReputationFaction=0;')
        if legal!='1': raise RuntimeError('Unusable preparation item '+str(entry))
        found=d.lua(name,'return items.find('+str(entry)+')')
        if not found:
            response=manage.lab.soap(f'additem {name} {entry} 1')
            d.wait(lambda:d.lua(name,'return items.find('+str(entry)+')'),20,'native item addition '+name)
        code='sanctum_equip_result=nil;task.spawn("sanctum_equip",function() sanctum_equip_result=await(items.equip('+str(entry)+((','+json.dumps(slot)) if slot.startswith('trinket') else '')+'),10);end);return true'
        expected_slot={'trinket1':12,'trinket2':13,'wrists':8,'hands':9,'chest':4}[slot]
        def equipped():
            return d.lua(name,'local i=items.find('+str(entry)+');return i and i.equipped and i.bag==255 and i.bag_slot=='+str(expected_slot))
        if not equipped():
            d.lua(name,code)
            result=d.wait(lambda:d.lua(name,'return sanctum_equip_result'),20,'native equipment acknowledgement')
        else:
            result={'observed_already_equipped':True}
        # A stopped acknowledgement is retained separately from the actual slot.
        observed=d.wait(equipped,20,'native item at the intended equipment position')
        row['changes'].append({'entry':entry,'slot':slot,'result':result})
        manage.lab.write_json(manage.HERE/'tank-gear-receipt.json',receipt)
        row['changes'][-1]['equipment_position_observed']=bool(observed)
        a['Kit']['Gear'][slot]=entry
    after=d.lua(name,'return {stats=me.stats(),gear=me.gear(),position=me.position()}');row['after']=after
    if after['stats'].get('defense_rating',0)<689: raise RuntimeError('Native tank defense floor was not met')
    manage.lab.write_json(manage.HERE/'tank-gear-receipt.json',receipt)
manage.lab.write_json(d.path,d.plan)
print(json.dumps({n:{'before':v['before']['stats']['defense_rating'],'after':v['after']['stats']['defense_rating']} for n,v in receipt['characters'].items()}))
