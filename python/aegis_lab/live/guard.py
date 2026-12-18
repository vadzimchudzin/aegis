"""Keeps the trader attached to a working MT5 terminal.

A terminal can hang (no ticks, no answers) without exiting. Reconnecting does not help then:
the guard kills that one terminal (by its own path, never other installs) and starts it again.
After any reconnect it checks the terminal is still on the same account; if not, order management stops
until a person looks, because orders must never go to an account nobody chose.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
from typing import Callable, Optional

RESTART_AT = (5, 20, 60)  # failed minutes in a row before a terminal restart, then every 60


def should_restart(fails: int) -> bool:
    return fails in RESTART_AT or (fails > RESTART_AT[-1] and fails % 60 == 0)


def terminal_exe(info) -> Optional[str]:
    """terminal64.exe of the terminal the SDK is attached to, from terminal_info()."""
    folder = getattr(info, "path", "") if info else ""
    if not folder:
        return None
    return folder.rstrip("\\/") + ("\\terminal64.exe" if "\\" in folder else "/terminal64.exe")


def _kill_windows(exe: str) -> None:
    exe_ps = exe.replace("'", "''")
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Get-Process terminal64 -ErrorAction SilentlyContinue | "
                    f"Where-Object {{ $_.Path -eq '{exe_ps}' }} | Stop-Process -Force"],
                   timeout=30, check=False, capture_output=True)


def restart_terminal(exe: Optional[str], kill: Optional[Callable[[str], None]] = None,
                     launch: Optional[Callable[[str], None]] = None, log=print) -> bool:
    if not exe:
        log("terminal restart skipped: terminal path unknown")
        return False
    if kill is None:
        kill = _kill_windows if sys.platform == "win32" else (lambda e: None)
    if launch is None:
        launch = lambda e: subprocess.Popen([e], close_fds=True)  # noqa: E731
    try:
        kill(exe)
        launch(exe)
    except Exception as e:  # a failed restart must not end the trader; it retries later
        log(f"terminal restart failed: {e!r}")
        return False
    log(f"terminal restarted: {exe}")
    return True


class AccountMismatch(RuntimeError):
    """The trader must not execute a step or send an order on another account."""


def same_account(mt5, login: int, server: Optional[str] = None) -> Optional[str]:
    """None if the terminal is still on the chosen account, otherwise a problem."""
    acc = mt5.account_info()
    if acc is None or not getattr(acc, "login", 0):
        return "MT5 не вошёл в счёт: активный счёт не подтверждён"
    if int(acc.login) != int(login) or (server is not None and getattr(acc, "server", None) != server):
        return (f"MT5 сменил счёт или сервер (ожидался #{login} на {server or 'выбранном сервере'}): "
                f"торговые команды заблокированы (текущий счёт #{acc.login})")
    return None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False)
        return str(pid) in r.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class AccountLock:
    """One trader per account. Two traders on one account would both enter on the same signal
    and double the risk. The lock is a file in a shared folder named after the account; a lock
    left by a process that no longer exists is taken over."""

    def __init__(self, folder, login: int, alive=_pid_alive, pid: int = None):
        self.path = pathlib.Path(folder) / f"aegis-account-{int(login)}.lock"
        self.alive, self.pid = alive, pid or os.getpid()

    def acquire(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            other = int(json.loads(self.path.read_text(encoding="utf-8")).get("pid", 0))
        except (OSError, ValueError):
            other = 0
        if other and other != self.pid and self.alive(other):
            raise SystemExit(f"Счёт уже торгует другой автотрейдер AEGIS (процесс {other}). "
                             f"Второй не запускается, чтобы не удвоить риск.")
        self.path.write_text(json.dumps({"pid": self.pid}), encoding="utf-8")

    def release(self) -> None:
        try:
            if int(json.loads(self.path.read_text(encoding="utf-8")).get("pid", 0)) == self.pid:
                self.path.unlink()
        except (OSError, ValueError):
            pass
