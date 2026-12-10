import unittest
from controller import task_problems


def actor(driver='waiting',interrupt='waiting'):
    return {'tasks':[{'id':1,'name':'sanctum_driver','state':driver},{'id':2,'name':'sanctum_interrupts','state':interrupt}]}


class TaskTests(unittest.TestCase):
    def test_two_living_roles_are_required(self):self.assertEqual(task_problems({'A':actor()}),[])
    def test_ended_interrupt_is_not_silently_ignored(self):
        p=task_problems({'A':actor(interrupt='done')});self.assertEqual(p[0]['role'],'sanctum_interrupts')
    def test_stopped_driver_is_not_treated_as_engaged(self):
        p=task_problems({'A':actor(driver='stopped')});self.assertEqual(p[0]['role'],'sanctum_driver')
    def test_historical_failure_does_not_shadow_replacement(self):
        a=actor(driver='failed');a['tasks'].append({'id':3,'name':'sanctum_driver','state':'running'})
        self.assertEqual(task_problems({'A':a}),[])
    def test_missing_role_reports_its_name(self):
        a=actor();a['tasks'].pop();p=task_problems({'A':a});self.assertEqual(p[0]['role'],'sanctum_interrupts');self.assertIsNone(p[0]['latest'])


if __name__=='__main__':unittest.main()
