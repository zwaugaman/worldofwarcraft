"""Offline preparation repair only; preserve exact equipped items and progression."""
import json,time
import manage

d=manage.initialize();before=d.each(lambda n:d.lua(n,'return {alive=me.alive(),combat=me.in_combat(),position=me.position(),gear=me.gear(),stats=me.stats(),tasks=task.list()}'))
if any(not v['alive'] or v['combat'] or v['position']['map']!=615 or v['position']['y']>=400 or any(t['state'] in ('new','running','waiting','paused') for t in v['tasks']) for v in before.values()):
    raise RuntimeError('Repair requires the quiet owned entrance roster')
receipt={'kind':'administrative_offline_durability_repair','scope':'existing equipped item durability only; no item replacement, health, level, talents or boss change','before':before,'changes':[]}
path=manage.HERE/('equipment-repair-'+str(time.time_ns())+'.json')
names=','.join("'"+n+"'" for n in d.names)
try:
    d.stop()
    if not d.offline():raise RuntimeError('The entire declared roster must be offline')
    query='SELECT c.name,c.guid,ii.guid,ii.itemEntry,ii.durability,t.MaxDurability FROM acore_characters.characters c JOIN acore_characters.character_inventory ci ON ci.guid=c.guid AND ci.bag=0 AND ci.slot<19 JOIN acore_characters.item_instance ii ON ii.guid=ci.item AND ii.owner_guid=c.guid JOIN acore_world.item_template t ON t.entry=ii.itemEntry WHERE c.name IN ('+names+') AND ii.durability<t.MaxDurability AND t.MaxDurability>0;'
    rows=manage.lab.sql(query).splitlines()
    for line in rows:
        name,guid,item_guid,entry,old,maximum=line.split('\t')
        if name not in d.names or any(not s.isdigit() for s in (guid,item_guid,entry,old,maximum)):raise RuntimeError('Unexpected repair identity')
        sql=f'UPDATE acore_characters.item_instance SET durability={maximum} WHERE guid={item_guid} AND owner_guid={guid} AND itemEntry={entry} AND durability={old} AND NOT EXISTS (SELECT 1 FROM acore_characters.characters WHERE name IN ({names}) AND online<>0);SELECT ROW_COUNT();'
        if manage.lab.sql(sql)!='1':raise RuntimeError('Exact equipped item repair guard changed')
        receipt['changes'].append({'character':name,'item_guid':item_guid,'entry':int(entry),'before':int(old),'after':int(maximum)})
        manage.lab.write_json(path,receipt)
    d.launch_ready();after=d.each(lambda n:d.lua(n,'return {gear=me.gear(),stats=me.stats(),position=me.position(),alive=me.alive()}'));receipt['after']=after
    if any(v['gear'].get('broken') for v in after.values()):raise RuntimeError('Native repaired gear still has broken items')
    if any(after[n]['stats'].get('defense_rating',0)<689 for n in d.names[:2]):raise RuntimeError('Native tank defense did not recover')
    receipt['passed']=True
finally:manage.lab.write_json(path,receipt)
print(json.dumps({'repaired_items':len(receipt['changes']),'tanks':{n:{'defense_rating':v['stats'].get('defense_rating'),'armor':v['stats'].get('armor')} for n,v in after.items() if n in d.names[:2]},'receipt':str(path)}))
