import copy
import unittest
from controller import ordinary_party, ready_for_pull, portal_barrier
from raid_life_state import combat_life


class LifeStateTests(unittest.TestCase):
    def setUp(self):
        self.row={'alive':True,'auras':[],'health':{'current':14030,'max':14030},
                  'power':{'type':'mana','current':100,'max':100},'casting':False}

    def test_spirit_is_not_an_ordinary_living_required_role(self):
        self.row.update(auras=[{'spell':27827}],health={'current':2,'max':14030})
        before=copy.deepcopy(self.row)
        self.assertFalse(ordinary_party({'priest':self.row}))
        self.assertEqual(combat_life(self.row),'spirit_of_redemption')
        self.assertEqual(self.row,before)

    def test_health_does_not_substitute_for_aura_life_state(self):
        self.row['auras']=[{'spell':27827}]
        self.assertFalse(ready_for_pull({'priest':self.row}))

    def test_unknown_aura_observation_cannot_release_a_new_pull(self):
        self.row['auras']=None
        self.assertFalse(ready_for_pull({'priest':self.row}))
        self.assertEqual(combat_life(self.row),'unknown')

    def test_normal_living_roster_can_be_ready(self):
        self.assertTrue(ready_for_pull({'priest':self.row}))

    def test_empty_observation_is_not_a_ready_party(self):
        self.assertFalse(ordinary_party({}))

    def test_native_dead_takes_precedence_over_a_lingering_aura(self):
        self.row.update(alive=False,auras=[{'spell':27827}])
        self.assertEqual(combat_life(self.row),'dead')
        self.assertFalse(ordinary_party({'priest':self.row}))

    def test_portal_release_is_revoked_after_life_transition(self):
        names=['N'+str(i) for i in range(10)]
        actors={n:{'alive':True,'auras':[],'now_ms':1000,'shifted_now':False,
                   'position':{'map':615,'x':1,'y':2,'z':3},
                   'driver':{'portal_ready':{'guid':'portal','position':{'x':1,'y':2,'z':3}}}} for n in names}
        record={}
        self.assertEqual(portal_barrier(actors,names,record)['portal_release_guid'],'portal')
        actors['N4']['auras']=[{'spell':27827}]
        self.assertIsNone(portal_barrier(actors,names,record)['portal_release_guid'])
        self.assertTrue(actors['N4']['alive'])


if __name__=='__main__':unittest.main()
