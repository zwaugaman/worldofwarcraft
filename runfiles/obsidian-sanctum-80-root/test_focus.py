import unittest
from focus import choose_focus,next_pull


def unit(guid,entry,distance,**extra):
    return {'guid':guid,'entry':entry,'alive':True,'health':1000,'max_health':1000,'distance':distance,'path_distance':distance,
            'x':distance,'y':0,'z':90,'attackable':True,'reaction':'hostile','in_sight':True,'reachable':True,**extra}


class FocusTests(unittest.TestCase):
    def test_guardian_precedes_nearer_dragon(self):
        units={u['guid']:u for u in (unit('boss',30449,20),unit('guard',30453,28))}
        self.assertEqual(next_pull(units,30449,90),('guard',None))
    def test_far_trash_changes_approach_without_out_of_range_pull(self):
        units={u['guid']:u for u in (unit('boss',30449,20),unit('guard',30453,40))}
        self.assertEqual(next_pull(units,30449,90),(None,{'x':40,'y':0,'z':90}))
    def test_other_floor_trash_does_not_block_current_dragon(self):
        units={u['guid']:u for u in (unit('boss',30449,20),unit('guard',30453,20,z=59))}
        self.assertEqual(next_pull(units,30449,90),('boss',None))
    def test_distant_caster_pack_does_not_redirect_approach(self):
        units={u['guid']:u for u in (unit('boss',30449,20),unit('mistress',30681,40))}
        self.assertEqual(next_pull(units,30449,90),('boss',None))
    def test_engaged_add_replaces_dragon_dps_focus(self):
        boss=unit('boss',30449,10);guard=unit('guard',30453,10)
        self.assertEqual(choose_focus('boss',{'boss':boss,'guard':guard},{'boss':boss,'guard':guard},{'boss','guard'}),'guard')
    def test_low_health_dragon_is_finished_before_focus_switch(self):
        boss=unit('boss',30449,10,health=100);guard=unit('guard',30453,10)
        self.assertEqual(choose_focus('boss',{'boss':boss,'guard':guard},{'boss':boss,'guard':guard},{'boss','guard'}),'boss')
    def test_runner_stays_locked_after_losing_threat(self):
        runner=unit('runner',30453,20,health=100)
        self.assertEqual(choose_focus('runner',{'runner':runner},{},{'runner'}),'runner')


if __name__=='__main__':unittest.main()
