"""Normally save and stop only this owned raid and realm."""
from datetime import datetime,timezone
import json,sys,time
import manage

d=manage.initialize();label=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S');path=manage.HERE/('parking-'+label+'.json')
receipt={'instance':manage.INSTANCE,'passed':False,'errors':[],'started_wall_ms':time.time()*1000}
try:
    before=d.each(lambda n:d.observe_readonly(n,'return {alive=me.alive(),auras=units.auras(me.guid()),ghost=me.ghost(),health=me.health(),position=me.position(),combat=me.in_combat(),moving=me.moving()}')[0]);receipt['before']=before
    if any(manage.combat_life(v)!='ordinary_living' or v['ghost'] or v['combat'] or v['moving'] or v['position']['map']!=615 for v in before.values()):raise RuntimeError('Normal parking requires ordinary living, quiet and settled owned actors')
    d.stop();receipt['roster_offline']=d.offline()
    if not receipt['roster_offline']:raise RuntimeError('Roster did not save offline')
    names=','.join("'"+n+"'" for n in d.names)
    receipt['saved_characters']=manage.lab.sql('SELECT name,level,health,map,instance_id,online FROM acore_characters.characters WHERE name IN ('+names+');').splitlines()
    rows=[line.split('\t') for line in receipt['saved_characters']]
    if len(rows)!=10 or any(r[1]!='80' or int(r[2])<=0 or r[3]!='615' or r[5]!='0' for r in rows):raise RuntimeError('Saved native roster is incomplete')
    manage.lab.write_json(path,receipt)
    result=manage.lab.run([sys.executable,manage.ROOT/'scripts/windows_lab.py','stop','--instance',manage.INSTANCE,'--json'],capture_output=True,text=True,encoding='utf-8',timeout=180)
    receipt['stop']=json.loads(result.stdout)
    if receipt['stop']['state']!='stopped' or any(receipt['stop']['ports'].values()):raise RuntimeError('Owned realm has not fully stopped')
    receipt['passed']=True;receipt['parked_at']=datetime.now(timezone.utc).isoformat()
finally:manage.lab.write_json(path,receipt)
manage.lab.write_json(manage.HERE/'runtime-status.json',{'instance':manage.INSTANCE,'state':'normally_parked','receipt':str(path),'parked_at':receipt['parked_at']})
print(json.dumps({'passed':True,'receipt':str(path),'parked_at':receipt['parked_at'],'saved_characters':len(rows)}),flush=True)
