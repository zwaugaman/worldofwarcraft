import unittest
from fixture_runtime import execute


class FixtureSandboxTests(unittest.TestCase):
    def test_standard_lua_functions_remain_available(self):self.assertEqual(execute('local e=fixture_environment();return e.math.sqrt(81)'),9)
    def test_missing_game_api_fails_instead_of_inheriting_real_api(self):
        r=execute('local e=fixture_environment();local ok,err=pcall(function() return e.items.use(33447) end);return {ok=ok,error=err}')
        self.assertFalse(r['ok']);self.assertIn('Unstubbed fixture global: items',r['error'])
    def test_explicit_fake_api_is_used(self):self.assertEqual(execute('local e=fixture_environment();e.me={level=function() return 80 end};return e.me.level()'),80)
    def test_absent_controller_state_can_be_nil(self):self.assertTrue(execute('local e=fixture_environment();return e.sanctum_owner==nil'))
    def test_legacy_wrapper_is_sealed(self):self.assertTrue(execute('local e=setmetatable({}, {__index=_G});local ok=pcall(function() return e.me end);return not ok'))


if __name__=='__main__':unittest.main()
