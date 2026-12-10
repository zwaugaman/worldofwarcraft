import copy
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import manage


class WindowBoundaryTests(unittest.TestCase):
    def test_available_fresh_enemy_does_not_extend_expired_window(self):
        names = ["tank", "healer", "rogue", "mage", "paladin"]
        def snapshot(game_ms):
            actors = {n: {
                "level":35, "owner":"lease", "alive":True, "guid":n,
                "in_combat":False, "threats":[], "nearby":[], "tasks":[],
                "health":{"current":100,"max":100},
                "power":{"type":"rage","current":0,"max":1000},
                "position":{"x":0,"y":0,"z":0,"map":129},
                "driver":{"phase":"ready"}, "now_ms":game_ms,
            } for n in names}
            actors["tank"]["nearby"] = [{
                "guid":"fresh-enemy", "alive":True, "attackable":True,
                "reaction":"hostile", "in_sight":True, "reachable":True,
                "path_distance":10, "distance":10, "x":10,"y":0,"z":0,
                "health":100,"max_health":100,
            }]
            return actors
        class Ledger:
            guids = set()
            def poll(self): return {}
        updates = []
        with tempfile.TemporaryDirectory() as tmp:
            class Dungeon:
                directory = Path(tmp)
            d = Dungeon()
            d.names = names
            record = {"owner":"lease","started_wall_ms":0,"checkpoints":{},"phase":"running","observations":[]}
            with patch.object(manage,"arm",return_value=record), \
                 patch.object(manage,"observe",side_effect=[snapshot(100000),snapshot(121000)]), \
                 patch.object(manage,"NativeKills",return_value=Ledger()), \
                 patch.object(manage,"route",return_value=("route",{"x":100,"y":0,"z":0},None)), \
                 patch.object(manage,"update",side_effect=lambda d,o,v:updates.append(copy.deepcopy(v))), \
                 patch.object(manage.lab,"write_json"), \
                 patch.object(manage.time,"sleep"), redirect_stdout(io.StringIO()):
                manage.loop(d,20)
        self.assertEqual(record["last_window_reason"],"bounded_supervision_window")
        self.assertTrue(updates)
        self.assertTrue(all(u.get("target") is None and not u.get("advance") for u in updates))


if __name__ == "__main__":
    unittest.main()
