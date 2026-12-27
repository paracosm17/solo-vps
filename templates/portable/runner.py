"""PID 1 for a portable service. Mount the control directory read-only."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

CONTROL = Path("/solo/gate")
STOP = False


def signal_stop(*_):
    global STOP
    STOP = True


def permit():
    try:
        data = (CONTROL / "state.json").read_bytes()
        ticket = json.loads(data)
        if ticket["schema"] == "solo-vps.portable.v1" and ticket["phase"] in ("PRIMARY", "ACTIVE", "RETURNED"):
            return ticket["generation"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def supervise(argv):
    if os.getpid() != 1 or os.getuid() != 10001 or not argv:
        raise SystemExit(2)
    signal.signal(signal.SIGTERM, signal_stop)
    signal.signal(signal.SIGINT, signal_stop)
    while not STOP:
        if permit() is None:
            time.sleep(0.25)
            continue
        with (CONTROL / "lease").open("rb") as lease:
            fcntl.flock(lease, fcntl.LOCK_SH)
            generation = permit()
            if not generation or STOP:
                continue
            # A publisher could be killed between rename and directory sync.
            # Persist this gate under the shared lease before admitting a writer.
            fd = os.open(CONTROL, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            if generation != permit():
                continue
            child = subprocess.Popen(argv, start_new_session=True, close_fds=True)
            while not STOP and child.poll() is None and permit() == generation:
                time.sleep(0.2)
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
                try:
                    child.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=5)
            # Exiting PID 1 also drops detached children in this PID namespace.
            # Docker restarts the supervisor, which reads the gate on each boot.
            return child.returncode


if __name__ == "__main__":
    sys.exit(supervise(sys.argv[1:]))
