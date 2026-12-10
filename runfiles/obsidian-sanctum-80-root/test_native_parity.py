import copy
import unittest
from verify_controller import parity


class NativeParityTests(unittest.TestCase):
    def setUp(self):
        actor={'guid':'13','level':80,'owner':None,'tasks':[],
               'position':{'x':1,'y':2,'z':3},'health':{'current':100,'max':100}}
        self.before={'sdk_sha256':'same','pid':1,'listener_pid':1,'record_sha256':'same','actors':{'tank':actor}}
        self.after=copy.deepcopy(self.before)

    def test_expiring_max_health_buff_may_clamp_current_health(self):
        self.after['actors']['tank']['health']={'current':80,'max':80}
        parity(self.before,self.after)

    def test_health_loss_beyond_the_clamp_is_rejected(self):
        self.after['actors']['tank']['health']={'current':79,'max':80}
        with self.assertRaises(RuntimeError):parity(self.before,self.after)

    def test_maximum_loss_does_not_hide_damage_to_a_partly_injured_actor(self):
        self.before['actors']['tank']['health']['current']=50
        self.after['actors']['tank']['health']={'current':49,'max':80}
        with self.assertRaises(RuntimeError):parity(self.before,self.after)


if __name__=='__main__':unittest.main()
