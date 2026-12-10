import copy,unittest
from raid_route_points import endpoint_verified,preflight_route_points
P={'x':10,'y':0,'z':293};O={'x':0,'y':0,'z':293,'map':533};H={'id':1,'op':'world.route'}
R={'id':1,'op':'world.route','ok':True,'data':{'status':'verified','completed_legs':1,'from':O,'waypoints':[{**P,'map':533}],'distance':10}}
class FakeRaid:
 io_deadline=None
 def __init__(self,outcome):self.outcome=outcome;self.calls=[]
 def lua(self,actor,body):
  self.calls.append(body)
  if 'requests[#requests' in body:return{'origin':O,'requests':[H]}
  return[self.outcome]
class RoutePoints(unittest.TestCase):
 def test_native_verified_status_without_requested_endpoint_is_not_enough(self):
  r=copy.deepcopy(R);r['data']['waypoints'][-1]['x']=7.5
  self.assertFalse(endpoint_verified(r,H,O,P));self.assertTrue(endpoint_verified(R,H,O,P))
 def test_partial_missing_foreign_floor_or_wrong_request_never_qualify(self):
  for edit in [lambda r:r.update(id=2),lambda r:r.update(pending=True),lambda r:r['data'].update(status='partial'),lambda r:r['data'].update(completed_legs=0),lambda r:r['data'].update(waypoints=[]),lambda r:r['data']['from'].update(x=1),lambda r:r['data']['waypoints'][0].update(map=0),lambda r:r['data']['waypoints'][0].update(z=128),lambda r:r['data'].update(distance=float('nan'))]:
   r=copy.deepcopy(R);edit(r);self.assertFalse(endpoint_verified(r,H,O,P))
 def test_static_refusal_is_retained_without_any_movement(self):
  r=FakeRaid({'id':1,'op':'world.route','ok':False,'error':{'code':'route_unreachable'}});v=preflight_route_points(r,'tank',[P]);self.assertEqual(v['accepted'],[]);self.assertEqual(len(v['rows']),1);self.assertIsNone(r.io_deadline)
  self.assertTrue(all('move.to'not in b and 'teleport'not in b for b in r.calls))
 def test_unknown_timeout_is_not_relabelled_as_unreachable(self):
  r=FakeRaid({'id':1,'op':'world.route','ok':False,'error':{'code':'timeout'}})
  with self.assertRaisesRegex(RuntimeError,'Unclassified')as e:preflight_route_points(r,'tank',[P])
  self.assertEqual(e.exception.endpoint_evidence['accepted'],[]);self.assertIsNone(r.io_deadline)
 def test_wrong_result_identity_stops_preflight(self):
  r=FakeRaid({**R,'id':2})
  with self.assertRaisesRegex(RuntimeError,'correlation'):preflight_route_points(r,'tank',[P])
 def test_positive_preflight_retains_evidence_and_restores_callers_deadline(self):
  r=FakeRaid(R);r.io_deadline=123;v=preflight_route_points(r,'tank',[P]);self.assertEqual(v['accepted'],[P]);self.assertEqual(v['rows'][0]['outcome'],R);self.assertEqual(r.io_deadline,123)
if __name__=='__main__':unittest.main()
