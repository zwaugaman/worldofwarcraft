import unittest
from controller import portal_barrier


class PortalBarrierTests(unittest.TestCase):
    def setUp(self):
        self.names=['N'+str(i) for i in range(10)];self.r={};self.a={n:{'alive':True,'auras':[],'now_ms':1000,'shifted_now':False,'position':{'map':615,'x':1,'y':2,'z':3},'driver':{}} for n in self.names}
        for i in (1,4,6,7,9):self.a[self.names[i]]['driver']['portal_ready']={'guid':'portal','position':{'x':1,'y':2,'z':3}}
    def run_gate(self):return portal_barrier(self.a,self.names,self.r)
    def test_all_ready_releases_tank_only(self):
        result=self.run_gate();self.assertEqual(result['portal_release_guid'],'portal');self.assertIsNone(result['portal_support_release_guid'])
    def test_missing_caster_prevents_early_entry(self):
        self.a['N6']['driver'].clear();self.assertIsNone(self.run_gate()['portal_release_guid'])
    def test_far_healer_prevents_early_entry(self):
        self.a['N4']['position']['x']=20;self.assertIsNone(self.run_gate()['portal_release_guid'])
    def test_dead_member_does_not_claim_ready(self):
        self.a['N6']['alive']=False;self.assertIsNone(self.run_gate()['portal_release_guid'])
    def test_support_release_requires_actual_matching_tank_shift(self):
        self.run_gate();self.a['N1']['shifted_now']=True;self.a['N1']['driver']['portal_entering_guid']='other'
        self.assertIsNone(self.run_gate()['portal_support_release_guid'])
        self.a['N1']['driver']['portal_entering_guid']='portal';self.assertEqual(self.run_gate()['portal_support_release_guid'],'portal')
    def test_release_survives_first_actor_leaving_visible_phase(self):
        self.run_gate();self.a['N1']['driver']={'portal_entering_guid':'portal'};self.a['N1']['shifted_now']=True
        self.assertEqual(self.run_gate()['portal_support_release_guid'],'portal')


if __name__=='__main__':unittest.main()
