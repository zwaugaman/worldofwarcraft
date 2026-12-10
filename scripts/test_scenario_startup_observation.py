"""A transient startup read cannot justify repeating launch or game actions."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError

from scenario import Scenario


class BufferRefusal(OSError):
    winerror=10055


class StartupObservationTests(unittest.TestCase):
    def test_one_socket_buffer_refusal_retries_only_the_same_read(self):
        for error in (BufferRefusal('no socket buffer'),URLError(BufferRefusal('no socket buffer'))):
            with self.subTest(wrapped=isinstance(error,URLError)),patch('scenario.time.sleep') as sleep:
                scenario=Scenario.__new__(Scenario)
                scenario.lua=Mock(side_effect=[error,80])
                value,retry=scenario.observe_readonly('Garwin','return me.level()')
                self.assertEqual(value,80)
                self.assertEqual(retry,{'character':'Garwin','reason':'windows_socket_buffer_refusal','attempts':2})
                self.assertEqual(scenario.lua.call_args_list[0],scenario.lua.call_args_list[1])
                sleep.assert_called_once_with(.25)

    def test_repeated_buffer_refusal_remains_a_failure(self):
        scenario=Scenario.__new__(Scenario)
        scenario.lua=Mock(side_effect=URLError(BufferRefusal('persistent')))
        with patch('scenario.time.sleep') as sleep,self.assertRaises(URLError):
            scenario.observe_readonly('Garwin','return me.level()')
        self.assertEqual(scenario.lua.call_count,2)
        sleep.assert_called_once_with(.25)

    def test_other_transport_errors_are_not_retried(self):
        scenario=Scenario.__new__(Scenario)
        scenario.lua=Mock(side_effect=URLError(ConnectionRefusedError('not running')))
        with patch('scenario.time.sleep') as sleep,self.assertRaises(URLError):
            scenario.observe_readonly('Garwin','return me.level()')
        self.assertEqual(scenario.lua.call_count,1)
        sleep.assert_not_called()

    def test_owner_change_on_the_second_read_is_not_hidden(self):
        scenario=Scenario.__new__(Scenario)
        scenario.lua=Mock(side_effect=[URLError(BufferRefusal('temporary')),
            RuntimeError('Scenario sessions are not running on their owned RPC port')])
        with patch('scenario.time.sleep'),self.assertRaisesRegex(RuntimeError,'owned RPC port'):
            scenario.observe_readonly('Garwin','return me.level()')
        self.assertEqual(scenario.lua.call_count,2)

    def test_action_eval_does_not_gain_an_implicit_transport_retry(self):
        scenario=Scenario.__new__(Scenario)
        scenario.rpc=Mock(side_effect=URLError(BufferRefusal('action result unknown')))
        with self.assertRaises(URLError):
            scenario.lua('Garwin','return spells.cast(2687,me.guid())')
        self.assertEqual(scenario.rpc.call_count,1)

    def launch_fixture(self,directory,replies):
        scenario=Scenario.__new__(Scenario)
        scenario.directory=Path(directory);scenario.service='scenario-raid'
        scenario.names=['Garwin']
        scenario.agents=[{'Name':'garwin','Char':'Garwin','Race':'human','Class':'warrior'}]
        scenario.state={'rpc_port':19080,'event_policy':'per_launch'}
        scenario.save=Mock();scenario.stop=Mock()
        scenario.client_executable=Mock(return_value=Path('never-launched.exe'))
        scenario.rpc=Mock(return_value=[{'char':'Garwin','status':'in_world'}])
        scenario.lua=Mock(side_effect=replies)
        scenario.wait=lambda predicate,*args:self.assertTrue(predicate())
        return scenario

    def launch_environment(self,spawn):
        return patch.multiple('scenario.lab',owned=Mock(return_value=False),
            port_available=Mock(return_value=True),clock_state=Mock(return_value={'speed':1}),
            listening=Mock(return_value=True),spawn=spawn,
            records=Mock(return_value={'scenario-raid':{'pid':123}}),listener_pid=Mock(return_value=123))

    def test_startup_records_recovered_read_without_another_launch(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario=self.launch_fixture(directory,[URLError(BufferRefusal('temporary')),80]);spawn=Mock()
            with self.launch_environment(spawn),patch('scenario.time.sleep'):
                scenario.launch()
            self.assertEqual(spawn.call_count,1)
            scenario.stop.assert_not_called()
            self.assertEqual(scenario.lua.call_count,2)
            self.assertEqual(scenario.state['startup_observation_retries'][0]['reason'],'windows_socket_buffer_refusal')

    def test_persistent_startup_failure_does_not_relaunch(self):
        with tempfile.TemporaryDirectory() as directory:
            scenario=self.launch_fixture(directory,[URLError(BufferRefusal('one')),URLError(BufferRefusal('two'))]);spawn=Mock()
            with self.launch_environment(spawn),patch('scenario.time.sleep'),self.assertRaises(URLError):
                scenario.launch()
            self.assertEqual(spawn.call_count,1)
            scenario.stop.assert_not_called()


if __name__=='__main__':unittest.main()
