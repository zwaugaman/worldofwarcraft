from pathlib import Path
from unittest.mock import Mock,patch
import unittest
from scenario import Scenario

class ScenarioResumeTests(unittest.TestCase):
    def fixture(self):
        s=Scenario.__new__(Scenario);s.mode='raid';s.names=['Garwin','Fenold'];s.directory=Path('unused-resume')
        s.state={'phase':'ready','last_victory':{'saved':True},'event_stream':{'run_id':'new'}}
        s.launch_ready=Mock();s.stage_raid=Mock(side_effect=AssertionError('resume cannot stage'))
        s.service='scenario-raid';s.offline=Mock(return_value=True)
        s.status=Mock(side_effect=AssertionError('resume cannot assert fresh Anub readiness'))
        s.observe_readonly=Mock(side_effect=[({'guid':'7','alive':True,'position':{'map':0}},None),
                                             ({'guid':'5','alive':True,'position':{'map':0}},None)])
        return s

    def test_completed_raid_reconnects_without_staging_or_fresh_boss_lookup(self):
        s=self.fixture()
        with patch('scenario.lab.write_json'),patch('builtins.print'):
            result=s.resume()
        self.assertTrue(result['resume_verified'])
        self.assertFalse(result['staging_performed'] or result['controller_attached'])
        self.assertNotIn('live_verified',result)
        self.assertEqual(s.state['last_victory'],{'saved':True})
        s.launch_ready.assert_called_once();s.stage_raid.assert_not_called();s.status.assert_not_called()
        for call in s.observe_readonly.call_args_list:
            self.assertNotIn('units.',call.args[1])

    def test_dead_actor_is_observable_without_claiming_combat_readiness(self):
        s=self.fixture();s.observe_readonly.side_effect=[({'guid':'7','alive':False,'health':{'current':0}},None),({'guid':'5'},None)]
        with patch('scenario.lab.write_json'),patch('builtins.print'):result=s.resume()
        self.assertFalse(result['characters']['Garwin']['alive'])
        self.assertEqual(result['characters']['Garwin']['health']['current'],0)
        self.assertNotIn('live_verified',result)

    def test_invalid_or_duplicate_native_identity_remains_an_error(self):
        for values in ([({},None)],[({'guid':'7'},None),({'guid':'7'},None)]):
            s=self.fixture();s.observe_readonly.side_effect=values
            with self.subTest(values=values),patch('scenario.lab.write_json'),self.assertRaises(RuntimeError):s.resume()

    def test_unprepared_profile_does_not_launch(self):
        s=self.fixture();s.state['phase']='planned'
        with self.assertRaisesRegex(RuntimeError,'setup'):s.resume()
        s.launch_ready.assert_not_called()

    def test_unowned_online_actors_cannot_be_reconnected(self):
        s=self.fixture();s.offline.return_value=False
        with patch('scenario.lab.owned',return_value=None),self.assertRaisesRegex(RuntimeError,'online'):
            s.resume()
        s.launch_ready.assert_not_called()

if __name__=='__main__':unittest.main()
