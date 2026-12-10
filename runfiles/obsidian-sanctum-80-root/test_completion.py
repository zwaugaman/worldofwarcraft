import unittest
from completion import saved_completion


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.names=['Raider'+str(i) for i in range(10)]
        self.chars=[f'{n}\t80\t20000\t615\t3\t0' for n in self.names]
        self.ach=[n+'\t1876' for n in self.names]
        self.instances=['3\t615\t0\t0\tO S 3 3 3 3 ']
        self.kills={30449:{},30452:{},30451:{},28860:{}}
    def check(self):
        return saved_completion(self.names,self.chars,self.ach,self.instances,self.kills)['passed']
    def test_complete_matching_native_save(self):self.assertTrue(self.check())
    def test_old_achievements_do_not_hide_unfinished_boss(self):
        self.instances=['3\t615\t0\t0\tO S 3 3 0 3 '];self.assertFalse(self.check())
    def test_different_instance_save_does_not_establish_clear(self):
        self.instances=['4\t615\t0\t0\tO S 3 3 3 3 '];self.assertFalse(self.check())
    def test_split_saved_roster_is_rejected(self):
        self.chars[-1]=self.chars[-1].replace('\t3\t0','\t4\t0');self.assertFalse(self.check())
    def test_wrong_raid_difficulty_is_rejected(self):
        self.instances=['3\t615\t1\t0\tO S 3 3 3 3 '];self.assertFalse(self.check())
    def test_missing_kill_event_is_rejected(self):
        del self.kills[30449];self.assertFalse(self.check())
    def test_missing_raider_achievement_is_rejected(self):
        self.ach.pop();self.assertFalse(self.check())
    def test_native_loading_sentinel_is_rejected(self):
        self.instances=['3\t615\t0\t0\tO S 4294967295 3 3 3 '];self.assertFalse(self.check())


if __name__=='__main__':unittest.main()
