import unittest
import manage


class EscortRouteTests(unittest.TestCase):
    def state(self):
        record = {
            "checkpoints": {"7355": {}, "7357": {}},
            "escort_route_precleared": True,
            "escort_prerequisite_turned_in": True,
            "escort_last_position": {"x": 2539.3, "y": 778.9, "z": 47.2},
        }
        tank = {
            "objects": {"quests": [{"id": 3525, "complete": False}]},
            "nearby": [], "now_ms": 10000,
        }
        return record, tank

    def test_cached_escort_is_tracked_outside_nearby_scan(self):
        record, tank = self.state()
        tank["objects"]["escort"] = {
            "guid": "escort", "alive": True, "x": 2501.1, "y": 847.9, "z": 47.6,
        }
        _, point, _ = manage.route(None, record, tank)
        self.assertEqual(point, {"x": 2501.1, "y": 847.9, "z": 47.6})
        self.assertTrue(record["escort_travel"])

    def test_missing_escort_advances_to_idol_instead_of_stale_position(self):
        record, tank = self.state()
        _, point, _ = manage.route(None, record, tank)
        self.assertEqual(point, {"x": 2577.196, "y": 947.0781, "z": 53.16757})

    def test_arrival_at_idol_ends_travel_mode(self):
        record, tank = self.state()
        tank["objects"]["escort"] = {
            "guid": "escort", "alive": True, "x": 2575.6, "y": 950.1, "z": 52.8,
        }
        manage.route(None, record, tank)
        self.assertFalse(record["escort_travel"])

    def test_preclear_visits_next_waypoint_before_accepting_quest(self):
        record, tank = self.state()
        record.pop("escort_route_precleared")
        tank.update(position=manage.ESCORT_PATH[0], threats=[])
        tank["objects"]["quests"] = []
        goal, point, interaction = manage.route(None, record, tank)
        self.assertEqual(point, manage.ESCORT_PATH[1])
        self.assertIsNone(interaction)
        self.assertEqual(record["escort_preclear_index"], 1)

    def test_gong_preclear_does_not_start_after_first_point(self):
        record = {"checkpoints": {}}
        tank = {"position": {"x":2543.29,"y":911.245,"z":46.3279}, "nearby": [], "threats": []}
        goal, point, interaction = manage.route(None, record, tank)
        self.assertEqual(point, {"x":2525.0,"y":832.0,"z":48.2})
        self.assertIsNone(interaction)
        self.assertEqual(record["gong_preclear_index"], 1)

    def test_spawned_tuten_outside_pull_range_is_approached(self):
        record = {"checkpoints": {}, "gong_preclear_index": 3}
        tank = {"nearby": [{"entry":7355,"alive":True,"x":2515.7,"y":854.8,"z":47.7}]}
        goal, point, interaction = manage.route(None, record, tank)
        self.assertEqual(goal, "Tuten'kash")
        self.assertEqual(point, {"x":2515.7,"y":854.8,"z":47.7})
        self.assertIsNone(interaction)

    def test_native_quest_completion_does_not_imply_boss_death(self):
        record, tank = self.state()
        tank["objects"]["quests"][0]["complete"] = True
        tank["nearby"] = [{"entry":7356,"alive":True,"x":2570.0,"y":947.0,"z":53.0}]
        goal, point, interaction = manage.route(None, record, tank)
        self.assertIn("Plaguemaw", goal)
        self.assertEqual(point, {"x":2570.0,"y":947.0,"z":53.0})
        self.assertTrue(record["escort_quest_complete"])
        self.assertIsNone(interaction)


if __name__ == "__main__":
    unittest.main()
