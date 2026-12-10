import copy
import unittest

from controller import observed_tank_targets


class TankObservationTests(unittest.TestCase):
    def setUp(self):
        self.names = ['main', 'off', 'caster']
        self.actors = {n: {'guid': str(i + 1), 'alive': True, 'combat': True,
                           'shifted_now': False,'auras':[]} for i, n in enumerate(self.names)}
        self.units = [{'guid': 'boss', 'health': 100, 'target': '1', 'target_observed': True},
                      {'guid': 'add', 'health': 100, 'target': '2', 'target_observed': True}]

    def read(self):
        return observed_tank_targets(self.actors, self.names, self.units)

    def test_live_outside_tanks_publish_known_targets(self):
        self.assertEqual(self.read(), {'boss': '1', 'add': '2'})

    def test_dead_tank_is_not_published(self):
        self.actors['main']['alive'] = False
        self.assertEqual(self.read(), {'add': '2'})

    def test_other_phase_tank_is_not_published(self):
        self.actors['off']['shifted_now'] = True
        self.assertEqual(self.read(), {'boss': '1'})

    def test_quiet_tank_is_not_published(self):
        self.actors['main']['combat'] = False
        self.assertEqual(self.read(), {'add': '2'})

    def test_incomplete_target_words_are_not_published(self):
        self.units[0]['target_observed'] = False
        self.assertEqual(self.read(), {'add': '2'})

    def test_known_zero_is_not_a_tank_claim(self):
        self.units[0]['target'] = None
        self.assertEqual(self.read(), {'add': '2'})

    def test_non_tank_victim_is_not_published(self):
        self.units[0]['target'] = '3'
        self.assertEqual(self.read(), {'add': '2'})

    def test_dead_enemy_is_not_published(self):
        self.units[0]['health'] = 0
        self.assertEqual(self.read(), {'add': '2'})


if __name__ == '__main__':
    unittest.main()
