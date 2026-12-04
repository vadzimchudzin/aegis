import datetime as dt
import tempfile
import types
import unittest

from aegis_lab.agents.operator import SilenceAlarm
from aegis_lab.live.guard import AccountLock, restart_terminal, same_account, should_restart, terminal_exe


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


class LockTest(unittest.TestCase):
    def test_second_trader_on_same_account_is_refused(self):
        d = tempfile.mkdtemp()
        AccountLock(d, 7, alive=lambda p: True, pid=100).acquire()
        with self.assertRaises(SystemExit):
            AccountLock(d, 7, alive=lambda p: True, pid=200).acquire()
        AccountLock(d, 8, alive=lambda p: True, pid=200).acquire()  # another account is fine

    def test_lock_of_a_dead_process_is_taken_over(self):
        d = tempfile.mkdtemp()
        AccountLock(d, 7, alive=lambda p: True, pid=100).acquire()
        b = AccountLock(d, 7, alive=lambda p: False, pid=200)
        b.acquire()
        b.release()
        self.assertFalse(b.path.exists())


class SilenceTest(unittest.TestCase):
    def test_alarm_once_when_silent_and_once_when_back(self):
        al = SilenceAlarm(120)
        t0 = dt.datetime(2026, 12, 4, 12, 0, tzinfo=dt.timezone.utc)
        s = {"written": t0.isoformat()}
        self.assertIsNone(al.check(s, t0 + dt.timedelta(seconds=60)))
        self.assertIn("молчит 5 мин", al.check(s, t0 + dt.timedelta(minutes=5)))
        self.assertIsNone(al.check(s, t0 + dt.timedelta(minutes=9)))
        self.assertIn("снова", al.check({"written": (t0 + dt.timedelta(minutes=10)).isoformat()},
                                         t0 + dt.timedelta(minutes=10, seconds=5)))
        self.assertIsNone(al.check({}, t0))  # never started: no alarm
        self.assertIsNone(al.check({"written": t0.isoformat(), "stopped": True}, t0 + dt.timedelta(hours=1)))


if __name__ == "__main__":
    unittest.main()
