"""A same-run native death may identify missing-health corpses without zero fill."""
import unittest,copy
from unittest.mock import patch
from types import SimpleNamespace
from raid_spawn_clearance import audit_spawn_clearance,require_spawn_clearance
class NativeDeathWitness(unittest.TestCase):
 def setUp(self):
  self.unit={'kind':'creature','guid':'corpse','entry':16029}
  self.event={'file':'Actor.events.jsonl','run_id':'owned','event':{'type':'party_kill','game_t':950000,'t':123,'data':{'victim':{'guid':'corpse','entry':16029}}}}
 def audit(self,unit=None,event=None,rows=None):
  return audit_spawn_clearance(rows or [['1','16029','2000']],1000000,{16029},45,[self.unit if unit is None else unit],native_death_events=[self.event if event is None else event])
 def test_fresh_exact_native_death_retains_missing_health(self):
  r=self.audit();self.assertTrue(r['passed']);self.assertNotIn('health',r['native_corpse_witnesses'][0]['unit'])
 def test_extended_exact_death_requires_longer_native_respawn_contract(self):
  e=copy.deepcopy(self.event);e['event']['game_t']=500000
  args=([['1','16029','2000']],1000000,{16029},45,[self.unit])
  self.assertFalse(audit_spawn_clearance(*args,native_death_events=[e])['passed'])
  for delay in(None,1200,100):
   with self.assertRaises(ValueError):audit_spawn_clearance(*args,native_death_events=[e],native_death_window_seconds=1200,minimum_respawn_delay_seconds=delay)
  r=audit_spawn_clearance(*args,native_death_events=[e],native_death_window_seconds=1200,minimum_respawn_delay_seconds=3900)
  self.assertTrue(r['passed']);self.assertNotIn('health',r['native_corpse_witnesses'][0]['unit'])
  self.assertFalse(audit_spawn_clearance(*args[:-1],[{**self.unit,'health':1}],native_death_events=[e],native_death_window_seconds=1200,minimum_respawn_delay_seconds=3900)['passed'])
 def test_positive_or_invalid_health_is_never_overridden(self):
  for h in(1,100,float('nan'),False,-1):
   with self.subTest(h=h):self.assertFalse(self.audit(unit={**self.unit,'health':h})['passed'])
 def test_wrong_guid_entry_type_or_timestamp_does_not_identify_corpse(self):
  for field,value in(('guid','other'),('entry',16022)):
   e=copy.deepcopy(self.event);e['event']['data']['victim'][field]=value;self.assertFalse(self.audit(event=e)['passed'])
  for stamp in(699999,1000001,None,True,float('nan')):
   e=copy.deepcopy(self.event);e['event']['game_t']=stamp;self.assertFalse(self.audit(event=e)['passed'])
 def test_wall_clock_cannot_replace_native_game_clock(self):
  e=copy.deepcopy(self.event);del e['event']['game_t'];e['event']['t']=950000;self.assertFalse(self.audit(event=e)['passed'])
 def test_death_does_not_replace_missing_or_expired_respawn(self):
  for stamp in('NULL','1045','999'):
   self.assertFalse(self.audit(rows=[['1','16029',stamp]])['passed'])
 def test_generic_event_or_non_creature_is_not_a_native_death(self):
  e=copy.deepcopy(self.event);e['event']['type']='damage';self.assertFalse(self.audit(event=e)['passed'])
  self.assertFalse(self.audit(unit={**self.unit,'kind':'player'})['passed'])
 def test_extended_runtime_contract_reads_complete_scope_and_restores_deadline(self):
  event=copy.deepcopy(self.event);event['event']['game_t']=500000
  raid=SimpleNamespace(io_deadline=None,actors=[{'Char':'Actor'}],name='owned',lua=lambda *args:{'position':{'map':533},'now_ms':1000000,'scan':[self.unit]})
  for delays,allowed in [([['1','3900']],True),([],False),([['2','3900']],False),([['1','1200']],False)]:
   with self.subTest(delays=delays),patch('raid_spawn_clearance._query',side_effect=[[['1','16029','2000']],delays])as query:
    if allowed:
     r=require_spawn_clearance(raid,1,{16029},45,native_death_events=[event],native_death_window_seconds=1200)
     self.assertTrue(r['passed']);self.assertEqual(r['native_respawn_delay_rows'],delays)
    else:
     with self.assertRaises((RuntimeError,ValueError)):require_spawn_clearance(raid,1,{16029},45,native_death_events=[event],native_death_window_seconds=1200)
    self.assertEqual(query.call_count,2);self.assertIsNone(raid.io_deadline)
 def test_invalid_extended_window_fails_before_database_reads(self):
  for age in(None,True,0,-1,3601,float('nan')):
   with self.subTest(age=age),patch('raid_spawn_clearance._query')as query:
    with self.assertRaises(ValueError):require_spawn_clearance(None,1,{16029},native_death_window_seconds=age)
    query.assert_not_called()
if __name__=='__main__':unittest.main()
