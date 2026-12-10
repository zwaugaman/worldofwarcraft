import unittest
from completion import saved_progress


class SavedProgressTests(unittest.TestCase):
    def setUp(self):
        self.names = ['actor' + str(i) for i in range(10)]
        self.characters = [n + '\t80\t100\t615\t3\t1' for n in self.names]
        self.instances = ['3\t615\t0\t0\tO S 0 0 3 0']

    def check(self, checkpoints=('30449',)):
        return saved_progress(self.names, self.characters, self.instances, checkpoints)

    def test_retained_vesperon_uses_native_slot_two(self):
        self.assertTrue(self.check()['passed'])

    def test_other_completed_drakes_cannot_substitute_for_vesperon(self):
        self.instances = ['3\t615\t0\t0\tO S 3 3 0 3']
        self.assertEqual(self.check()['missing_done'], [30449])

    def test_unrelated_saved_instance_cannot_supply_the_kill(self):
        self.instances = ['4\t615\t0\t0\tO S 3 3 3 3']
        self.assertFalse(self.check()['passed'])

    def test_split_saved_roster_is_rejected(self):
        self.characters[0] = self.characters[0].replace('\t3\t1', '\t4\t1')
        self.assertFalse(self.check()['passed'])

    def test_missing_save_is_rejected(self):
        self.instances = []
        self.assertFalse(self.check()['passed'])

    def test_higher_difficulty_is_not_the_same_clear(self):
        self.instances = ['3\t615\t1\t0\tO S 3 3 3 3']
        self.assertFalse(self.check()['passed'])

    def test_reset_state_cannot_reuse_old_native_kill(self):
        self.instances = ['3\t615\t0\t0\tO S 0 0 0 0']
        self.assertFalse(self.check()['passed'])

    def test_unrecognized_ledger_entry_is_not_ignored(self):
        self.assertFalse(self.check(('99999',))['passed'])


if __name__ == '__main__':
    unittest.main()
