import types
import unittest

from aegis_lab.live.guard import restart_terminal, same_account, should_restart, terminal_exe


class GuardTest(unittest.TestCase):
    def test_restart_schedule(self):
        self.assertEqual([f for f in range(1, 200) if should_restart(f)], [5, 20, 60, 120, 180])

    def test_terminal_exe_from_info(self):
        info = types.SimpleNamespace(path="C:\\Program Files\\RoboForex MT5")
        self.assertEqual(terminal_exe(info), "C:\\Program Files\\RoboForex MT5\\terminal64.exe")
        self.assertIsNone(terminal_exe(None))

    def test_restart_kills_and_launches_only_that_terminal(self):
        seen = []
        ok = restart_terminal("C:\\a\\terminal64.exe", kill=lambda e: seen.append(("kill", e)),
                              launch=lambda e: seen.append(("run", e)), log=lambda s: None)
        self.assertTrue(ok)
        self.assertEqual(seen, [("kill", "C:\\a\\terminal64.exe"), ("run", "C:\\a\\terminal64.exe")])
        self.assertFalse(restart_terminal(None, log=lambda s: None))

    def test_restart_failure_does_not_raise(self):
        def boom(e):
            raise OSError("denied")
        self.assertFalse(restart_terminal("x", kill=boom, launch=boom, log=lambda s: None))

    def test_account_switch_is_caught(self):
        mt5 = types.SimpleNamespace(account_info=lambda: types.SimpleNamespace(login=5))
        self.assertIsNone(same_account(mt5, 5))
        self.assertIn("#5", same_account(mt5, 7))
        mt5.account_info = lambda: None
        self.assertIn("не вошёл", same_account(mt5, 7))


if __name__ == "__main__":
    unittest.main()
