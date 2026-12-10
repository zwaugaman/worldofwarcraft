import json,unittest
from pathlib import Path
from collections import deque
from unittest.mock import patch
from contextlib import ExitStack
from raid_concurrency import Raid
import windows_lab as lab

class PreflightTests(unittest.TestCase):
 def setUp(self):
  self.raid=Raid.__new__(Raid);self.raid.name='owned';self.raid.directory=Path('mock');self.raid.port=19080;self.raid.io_deadline=None;self.raid.rpc_preflight_retries=deque(maxlen=50)
  self.rec={'pid':42,'created':123,'exe':'C:/mock/azsdk.exe'};self.clock=0
  self.stack=ExitStack();self.addCleanup(self.stack.close)
  self.read=self.stack.enter_context(patch.object(lab,'read_json',return_value={'scenario-raid':self.rec}))
  self.owned=self.stack.enter_context(patch.object(lab,'record_owned',return_value=True))
  self.listener=self.stack.enter_context(patch.object(lab,'listener_pid',return_value=42))
  self.identity=self.stack.enter_context(patch.object(lab,'process_identity',return_value=None))
  self.http=self.stack.enter_context(patch.object(lab,'local_http',return_value=(200,json.dumps({'result':'accepted'}))))
  self.stack.enter_context(patch('raid_concurrency.time.monotonic',side_effect=lambda:self.clock))
  self.stack.enter_context(patch('raid_concurrency.time.sleep',side_effect=self.sleep))
 def sleep(self,seconds):self.clock+=seconds
 def test_listener_reobservation_before_single_mutation_send(self):
  self.listener.side_effect=[None,42]
  self.assertEqual(self.raid.rpc('script.eval',{'code':'mutate()'}),'accepted');self.http.assert_called_once()
  proof=self.raid.rpc_preflight_retries[0];self.assertFalse(proof['request_sent_before_recovery']);self.assertEqual(proof['observations'][0]['listener_pid'],None)
 def test_foreign_listener_never_contacted(self):
  self.listener.return_value=99
  with self.assertRaisesRegex(RuntimeError,'another process'):self.raid.rpc('script.eval')
  self.http.assert_not_called();self.assertEqual(self.clock,0)
 def test_changed_ledger_identity_never_contacted(self):
  self.read.side_effect=[{'scenario-raid':self.rec},{'scenario-raid':{**self.rec,'created':124}}]
  with self.assertRaisesRegex(RuntimeError,'identity changed'):self.raid.rpc('script.eval')
  self.http.assert_not_called()
 def test_changed_native_identity_never_contacted(self):
  self.owned.return_value=False;self.identity.return_value={'exe':str(Path(self.rec['exe']).resolve()),'created':124}
  with self.assertRaisesRegex(RuntimeError,'does not match'):self.raid.rpc('script.eval')
  self.http.assert_not_called()
 def test_persistent_missing_listener_is_bounded_and_retained(self):
  self.listener.return_value=None
  with self.assertRaisesRegex(RuntimeError,'unavailable') as caught:self.raid.rpc('script.eval')
  self.assertLessEqual(self.clock,2.001);self.assertFalse(caught.exception.preflight['request_sent']);self.http.assert_not_called()
 def test_sent_request_timeout_is_never_replayed(self):
  self.http.side_effect=TimeoutError('reply lost')
  with self.assertRaisesRegex(TimeoutError,'reply lost'):self.raid.rpc('script.eval',{'code':'mutate()'})
  self.http.assert_called_once();self.assertEqual(self.listener.call_count,1)
 def test_http_failure_is_never_replayed(self):
  self.http.return_value=(503,'busy')
  with self.assertRaisesRegex(RuntimeError,'HTTP 503'):self.raid.rpc('script.eval')
  self.http.assert_called_once()
 def test_parent_deadline_is_preserved(self):
  self.listener.return_value=None;self.raid.io_deadline=.12
  with self.assertRaises(TimeoutError):self.raid.rpc('script.eval')
  self.assertLessEqual(self.clock,.121);self.http.assert_not_called()
 def test_unknown_native_identity_can_be_reobserved_before_send(self):
  self.owned.side_effect=[False,True]
  self.assertEqual(self.raid.rpc('script.eval'),'accepted');self.http.assert_called_once();self.identity.assert_called_once()
if __name__=='__main__':unittest.main()
