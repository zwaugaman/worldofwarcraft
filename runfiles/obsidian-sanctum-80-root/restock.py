"""Replenish only declared starting supplies on this quiet owned fixture roster."""
import json,time
import manage
from supply_policy import refill_delta

d=manage.initialize();receipt={'kind':'administrative_preparation_supplies','scope':'declared starting consumables only; no gear, levels, health, talents or encounter changes','changes':[]}
read='return {alive=me.alive(),combat=me.in_combat(),position=me.position(),tasks=task.list()}'
states=d.each(lambda n:d.lua(n,read))
if any(not v['alive'] or v['combat'] or v['position']['map']!=615 or v['position']['y']>=400 or any(t['state'] in ('new','running','waiting','paused') for t in v['tasks']) for v in states.values()):
    raise RuntimeError('Restock requires the quiet owned entrance roster without active tasks')
path=manage.HERE/('supply-restock-'+str(time.time_ns())+'.json')
try:
    for actor in d.agents:
        name=actor['Char']
        for item in actor['Kit'].get('Items',[]):
            entry,target=item['Entry'],item['Count']
            count=d.lua(name,'return items.count('+str(entry)+')')
            addition=refill_delta(count,target)
            if addition==0:continue
            if addition<0:raise RuntimeError('Restock delta must be positive')
            row={'character':name,'entry':entry,'before':count,'declared_count':target,'addition':addition,'mutation_attempts':1};receipt['changes'].append(row)
            manage.lab.write_json(path,receipt)
            try:row['response']=manage.lab.soap(f'additem {name} {entry} {addition}')
            except Exception as e:row['request_error']=str(e)
            # An uncertain reply never permits a duplicate item addition.
            row['after']=d.wait(lambda:d.lua(name,'return items.count('+str(entry)+')')>=target,10,'observed supply count '+name+'/'+str(entry))
            row['observed_count']=d.lua(name,'return items.count('+str(entry)+')')
    receipt['passed']=True
finally:manage.lab.write_json(path,receipt)
print(json.dumps({'restocked':len(receipt['changes']),'changes':[{k:v for k,v in row.items() if k not in ('response',)} for row in receipt['changes']],'receipt':str(path)}))
