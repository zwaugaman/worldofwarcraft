"""A single failed actor RPC cannot strand the rest of a scenario roster."""
from pathlib import Path
import tempfile,unittest
from unittest.mock import Mock,patch
import windows_lab as lab
from scenario import Scenario

class ScenarioStopTests(unittest.TestCase):
 def fixture(self,directory):
  s=Scenario.__new__(Scenario);s.service='owned';s.viewer='viewer';s.names=['First','Second'];s.directory=Path(directory)
  s.rpc=Mock(return_value=[{'char':n,'status':'in_world'} for n in s.names]);s.offline=Mock(return_value=True)
  s.wait=Mock(side_effect=lambda fn,*args:fn());s.lua=Mock(return_value=True)
  return s
 def run_stop(self,s):
  with patch.object(lab,'owned',return_value=True),patch.object(lab,'terminate_owned') as terminate:
   s.stop();return terminate
 def test_stop_failure_still_requests_logout_and_other_actor(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(d)
   def call(n,code):
    if n=='First' and 'task.stop' in code:raise TimeoutError('first blocked')
    return True
   s.lua.side_effect=call;term=self.run_stop(s)
   self.assertEqual(s.lua.call_count,4)
   self.assertTrue(any(a.args[0]=='First' and '0x04B' in a.args[1] for a in s.lua.call_args_list))
   self.assertTrue(any(a.args[0]=='Second' and '0x04B' in a.args[1] for a in s.lua.call_args_list))
   self.assertEqual(term.call_count,2)
   ev=lab.read_json(Path(d)/'stop.json');self.assertIn('error',ev['characters']['First']['stop_tasks']);self.assertTrue(ev['native_offline_confirmed'])
 def test_failed_native_offline_proof_does_not_terminate_helpers(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(d);s.wait.side_effect=TimeoutError('not offline')
   with patch.object(lab,'owned',return_value=True),patch.object(lab,'terminate_owned') as term:
    with self.assertRaises(TimeoutError):s.stop()
    term.assert_not_called()
   self.assertEqual(s.lua.call_count,4);self.assertIn('not offline',lab.read_json(Path(d)/'stop.json')['error'])
 def test_list_failure_attempts_owned_names_only(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(d);s.rpc.side_effect=TimeoutError('list unavailable');self.run_stop(s)
   self.assertEqual({a.args[0] for a in s.lua.call_args_list},set(s.names))
   self.assertTrue(lab.read_json(Path(d)/'stop.json')['errors'])
 def test_unowned_character_in_sdk_is_not_sent_actions(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(d);s.rpc.return_value.append({'char':'Foreign','status':'in_world'});self.run_stop(s)
   self.assertNotIn('Foreign',{a.args[0] for a in s.lua.call_args_list})
 def test_logout_failure_is_retained_without_skipping_others(self):
  with tempfile.TemporaryDirectory() as d:
   s=self.fixture(d)
   def call(n,code):
    if n=='First' and '0x04B' in code:raise TimeoutError('lost logout reply')
    return True
   s.lua.side_effect=call;self.run_stop(s)
   self.assertIn('lost logout reply',lab.read_json(Path(d)/'stop.json')['characters']['First']['request_logout']['error'])
   self.assertTrue(any(a.args[0]=='Second' and '0x04B' in a.args[1] for a in s.lua.call_args_list))
if __name__=='__main__':unittest.main()
