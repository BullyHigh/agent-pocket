"""Optional agentbox helper, started by a private systemd user socket."""

import fcntl
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

MODEL = "https://chatgpt.com/backend-api/codex/responses"
CONTROL = "https://www.baidu.com/"
COOLDOWN = 300


def reachable(url):
    # A response, including 401/405/429/5xx, proves that HTTPS works.
    # No credentials, redirects, user config, cookies or inference request.
    result = subprocess.run(
        ["/usr/bin/curl", "-q", "-sI", "--max-time", "6", url],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    if result.returncode == 0:
        return True
    # DNS, connect, timeout, TLS handshake, empty reply or transport reset.
    # Certificate validation and local configuration errors are inconclusive.
    if result.returncode in (6, 7, 28, 35, 52, 55, 56):
        return False
    raise RuntimeError("inconclusive probe")


def vpn_off():
    if any(name == "tun0" for _, name in socket.if_nameindex()):
        return False
    rc = subprocess.run(
        ["/usr/bin/pgrep", "-x", "asovpnc|aswgvpnc|openweb"],
        check=False,
        stdout=subprocess.DEVNULL,
        timeout=3,
    ).returncode
    if rc not in (0, 1):
        raise RuntimeError("unknown VPN state")
    return rc == 1


def connect():
    # The existing 'on' operation starts the GUI if needed and rechecks
    # the connection after waiting for the window. Never call /toggle here.
    subprocess.run(
        [Path.home() / "bin/astrill-vpn", "on"],
        stdin=subprocess.DEVNULL,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=125,
    )


def recover(runtime, report):
    with (runtime / "pocket-astrill.lock").open("a+") as lock:
        # Both web entry points share one lock and last attempt timestamp.
        fcntl.flock(lock, fcntl.LOCK_EX)
        if reachable(MODEL):
            return "reachable"
        if not vpn_off():
            return "vpn-present"
        if not reachable(CONTROL):
            return "offline"
        lock.seek(0)
        last = lock.read()
        if last and time.monotonic() - float(last) < COOLDOWN:
            return "cooldown"
        time.sleep(2)
        if reachable(MODEL):
            return "reachable"
        if not vpn_off():
            return "vpn-present"
        lock.truncate(0)
        lock.write(str(time.monotonic()))
        lock.flush()
        report("connecting")
        connect()
        # The wrapper's exit status alone does not establish connectivity.
        if vpn_off():
            return "failed"
        return "restored" if reachable(MODEL) else "vpn-present"


def notify(status):
    print(status, file=sys.stderr, flush=True)
    try:
        print(status, flush=True)
    except BrokenPipeError:
        pass


if __name__ == "__main__":
    try:
        outcome = recover(Path(os.environ["XDG_RUNTIME_DIR"]), notify)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        outcome = "unknown"
    notify(outcome)
