import unittest
from runtime_settings import scaled_transport


class RuntimeSettingsTests(unittest.TestCase):
    def test_acceleration_preserves_sixty_real_seconds(self):
        text='SocketTimeOutTime = 900000\nSocketTimeOutTimeActive = 60000\n'
        after,change=scaled_transport(text,8)
        self.assertIn('SocketTimeOutTimeActive = 480000',after)
        self.assertIn('SocketTimeOutTime = 900000',after)
        self.assertEqual(change,{'original':60000,'applied':480000,'speed':8})

    def test_normal_speed_does_not_rewrite(self):
        self.assertIsNone(scaled_transport('SocketTimeOutTimeActive = 60000\n',1)[1])

    def test_already_scaled_setting_is_unchanged(self):
        text='SocketTimeOutTimeActive = 480000\n'
        self.assertEqual(scaled_transport(text,8),(text,None))

    def test_explicit_custom_or_disabled_values_are_preserved(self):
        for value in (0,120000):
            text='SocketTimeOutTimeActive = '+str(value)+'\n'
            self.assertEqual(scaled_transport(text,8),(text,None))

    def test_ambiguous_config_is_not_partially_modified(self):
        with self.assertRaises(RuntimeError):scaled_transport('SocketTimeOutTime = 900000',8)


if __name__=='__main__':unittest.main()
