"""Fresh trial archives retain old evidence and identify the actual writer."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scenario import new_event_stream
from raid_tactics import active_event_stream,encounter_kill


class EventStreamTests(unittest.TestCase):
    def test_opt_in_archives_are_unique_and_do_not_replay_or_modify_old_files(self):
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root);legacy=directory/"events";legacy.mkdir()
            evidence=legacy/"Tank.events.jsonl";evidence.write_text('prior immutable evidence')
            first=new_event_stream(directory,"per_launch");second=new_event_stream(directory,"per_launch")
            self.assertNotEqual(first["directory"],second["directory"])
            self.assertEqual(list(Path(first["directory"]).iterdir()),[])
            self.assertEqual(evidence.read_text(),'prior immutable evidence')
            self.assertEqual(new_event_stream(directory)["directory"],str(legacy))

    def test_unknown_policy_fails_without_creating_a_stream(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):new_event_stream(Path(root),"typo")
            self.assertEqual(list(Path(root).iterdir()),[])

    def fixture(self,root):
        directory=Path(root);path=directory/"scenarios/raid";path.mkdir(parents=True)
        raid=SimpleNamespace(path=path,directory=directory)
        record={"pid":42,"created":100,"exe":"pinned-sdk.exe"}
        stream=new_event_stream(path,"per_launch");stream["process"]=record.copy()
        (path/"state.json").write_text(json.dumps({"event_stream":stream}))
        (directory/"processes.json").write_text(json.dumps({"scenario-raid":record}))
        return raid,stream,record

    def test_matching_writer_uses_only_that_launch_archive(self):
        with tempfile.TemporaryDirectory() as root:
            raid,stream,_=self.fixture(root)
            with patch("raid_tactics.lab.record_owned",return_value=True):actual=active_event_stream(raid)
            self.assertEqual(actual["directory"],str(Path(stream["directory"]).resolve()))
            native={"type":"party_kill","t":1500,"data":{"victim":{"entry":15956}}}
            (Path(actual["directory"])/"Tank.events.jsonl").write_text(json.dumps(native))
            self.assertIsNotNone(encounter_kill(Path(actual["directory"]),1000,2000))
            self.assertIsNone(encounter_kill(raid.path/"events",1000,2000))

    def test_stale_writer_and_foreign_archive_are_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            raid,stream,record=self.fixture(root)
            (raid.directory/"processes.json").write_text(json.dumps({"scenario-raid":{**record,"created":101}}))
            with patch("raid_tactics.lab.record_owned",return_value=True):
                with self.assertRaisesRegex(RuntimeError,"process"):active_event_stream(raid)
            stream["directory"]=str(raid.directory/"other-world")
            (raid.path/"state.json").write_text(json.dumps({"event_stream":stream}))
            with self.assertRaisesRegex(ValueError,"outside"):active_event_stream(raid)


if __name__=="__main__":unittest.main()
