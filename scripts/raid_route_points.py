"""Read-only native endpoint preflight for a quiet, owned staging actor.

This proves static route connectivity only. Live hazards and movement/arrival
postconditions still belong to the caller's actual movement operation.
"""
import math,time
from raid_tactics import lua_value

def _point(p,map_id,lower_z,upper_z):
 return isinstance(p,dict)and p.get('map')==map_id and all(type(p.get(k))in(int,float)and math.isfinite(p[k])for k in'xyz')and lower_z<=p['z']<=upper_z

def endpoint_verified(result,request,origin,destination,*,map_id=533,lower_z=285,upper_z=305):
 if type(request.get('id'))is not int or request['id']<=0 or request.get('op')!='world.route':return False
 if not isinstance(result,dict)or result.get('id')!=request.get('id')or result.get('op')!=request.get('op')or result.get('pending')is True or result.get('ok')is not True:return False
 d=result.get('data')or{};path=d.get('waypoints');start=d.get('from')
 if d.get('status')!='verified'or d.get('completed_legs')!=1 or not isinstance(path,list)or not path:return False
 if not _point(start,map_id,lower_z,upper_z)or math.dist([start[k]for k in'xyz'],[origin[k]for k in'xyz'])>.5:return False
 if any(not _point(p,map_id,lower_z,upper_z)for p in path):return False
 distance=d.get('distance')
 return type(distance)in(int,float)and math.isfinite(distance)and 0<=distance<=300 and math.dist([path[-1][k]for k in'xyz'],[destination[k]for k in'xyz'])<=1.5

def preflight_route_points(raid,actor,points,*,map_id=533,lower_z=285,upper_z=305,wall_seconds=150):
 """At most four read-only async route requests per batch; never moves actors."""
 end=time.monotonic()+wall_seconds;report={'kind':'read-only static endpoint connectivity, not live hazard or movement acceptance','rows':[],'accepted':[]};previous=raid.io_deadline;raid.io_deadline=min(previous or float('inf'),end)
 try:
  for offset in range(0,len(points),4):
   if time.monotonic()>=end:raise TimeoutError('Static endpoint preflight wall deadline')
   batch=points[offset:offset+4]
   started=raid.lua(actor,'if not me.alive()or me.in_combat()or me.moving()then error("Quiet endpoint preflight actor required")end;local requests={};for _,p in ipairs('+lua_value(batch)+')do requests[#requests+1]=world.route({p},{map='+str(map_id)+'})end;return{origin=me.position(),requests=requests}')
   if not _point(started.get('origin'),map_id,lower_z,upper_z)or len(started.get('requests')or[])!=len(batch):raise RuntimeError('Endpoint request/origin evidence incomplete')
   request_end=min(end,time.monotonic()+4);outcomes={}
   while len(outcomes)!=len(batch):
    values=raid.lua(actor,'local out={};for _,h in ipairs('+lua_value(started['requests'])+')do local r=result(h.id);out[#out+1]=r or{pending=true}end;return out')
    if not isinstance(values,list)or len(values)!=len(batch):raise RuntimeError('Endpoint outcomes incomplete')
    for i,value in enumerate(values):
     if value.get('pending')is not True and type(value.get('ok'))is bool:outcomes[i]=value
    if len(outcomes)==len(batch):break
    if time.monotonic()>=request_end:raise TimeoutError('Static endpoint request unresolved; no blocked-point inference')
    time.sleep(.05)
   for i,point in enumerate(batch):
    request=started['requests'][i];outcome=outcomes[i]
    if outcome.get('id')!=request.get('id')or outcome.get('op')!=request.get('op'):raise RuntimeError('Static endpoint request correlation changed')
    if outcome.get('ok')is not True and(outcome.get('error')or{}).get('code')not in('route_unreachable','route_blocked','hazardous_liquid'):raise RuntimeError('Unclassified endpoint error; not a static rejection')
    accepted=endpoint_verified(outcome,request,started['origin'],point,map_id=map_id,lower_z=lower_z,upper_z=upper_z)
    report['rows'].append({'point':point,'request':request,'outcome':outcome,'accepted':accepted})
    if accepted:report['accepted'].append(point)
  report['passed']=True;return report
 except BaseException as error:
  error.endpoint_evidence=report;raise
 finally:raid.io_deadline=previous
