"""A lab-only two-target transaction. Never accepts user-supplied hosts or commands."""
import argparse
from contextlib import redirect_stdout
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

import copy_data
import pair as p

GUARD = p.ROOT / "ansible/module_utils/solo_vps_guard.py"
TARGET = p.HERE / "target.py"
JOURNAL = p.HOME / "transition.json"
ACTIONS = [("prod", "reserve"), ("edge", "reserve"), ("prod", "guides"), ("edge", "guides"),
           ("prod", "route"), ("edge", "route"), ("prod", "complete"), ("edge", "complete")]
ID = re.compile("[0-9a-f]{64}")
need = p.lab.require


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def code_id():
    return digest(canonical([digest(path.read_bytes()) for path in (
        GUARD, TARGET, Path(__file__), p.HERE / "pair.py", p.HERE / "copy_data.py")]))


def remote(role, action, plan=None, operation=None):
    values = (role, p.token(role), action, plan["id"] if plan else "-", operation or "-",
              plan["hosts"][role] if plan else "-")
    # Only trusted local source goes to the pinned one-use guests. No code is read back.
    data = ("from types import ModuleType\n"
            "guard = ModuleType('guard')\n"
            f"exec(compile({GUARD.read_bytes()!r},'solo_vps_guard.py','exec'),vars(guard))\n"
            + TARGET.read_text() + f"\nprint(run(guard, *{values!r}))\n")
    proc = p.invoke(role, "sudo -n /usr/bin/python3 -IB -", data.encode(), check=False)
    if proc.returncode:
        reason = proc.stderr.decode(errors="replace").strip().splitlines()[-1:]
        if reason == ["ValueError: busy"]:
            raise BlockingIOError("different operation")
        if reason == ["ValueError: POINTER_CONFLICT"]:
            raise ValueError("POINTER_CONFLICT")
        (p.work(role) / "current/private-error").write_bytes(proc.stderr[-2000:])
        raise ValueError("target drift or unavailable")
    return proc.stdout.decode().strip()


def local_binding():
    return dict(source=code_id(), base=p.BASE, backup=digest(copy_data.ARCHIVE.read_bytes()),
                pins={n: digest((p.lab.owned(p.work(n)) / "pins").read_bytes()) for n in p.NODES})


def preview():
    if os.path.lexists(JOURNAL):
        data = read()
        need(data["index"] == len(ACTIONS), "RESUME_REQUIRED")
        check_completed(data)
        verify()
        return dict(data["plan"], changes=0)
    copy_data.inspect_copy()
    body = dict(local_binding(), actions=ACTIONS, hosts={n: remote(n, "plan") for n in p.NODES})
    need(all(ID.fullmatch(h) for h in body["hosts"].values()), "identity")
    return dict(body, id=digest(canonical(body)), changes=len(ACTIONS))


def write(data):
    tmp = JOURNAL.with_suffix("." + secrets.token_hex(8))
    with tmp.open("xb") as out:
        out.write(canonical(data))
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(JOURNAL)
    fd = os.open(p.HOME, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def read():
    with os.fdopen(os.open(JOURNAL, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        meta = os.fstat(stream.fileno())
        need(stat.S_ISREG(meta.st_mode) and stat.S_IMODE(meta.st_mode) == 0o600
             and meta.st_nlink == 1 and meta.st_uid == os.getuid() and meta.st_size <= 16384,
             "journal ownership")
        raw = stream.read(16385)
    data = json.loads(raw)
    need(canonical(data) == raw and set(data) == {"plan", "operation", "index", "intent"}, "journal schema")
    i = data["index"]
    need(type(i) is int and 0 <= i <= len(ACTIONS) and
         (data["intent"] is None or (i < len(ACTIONS) and data["intent"] == list(ACTIONS[i]))),
         "journal cursor")
    plan = dict(data["plan"])
    key = plan.pop("id")
    need(digest(canonical(plan)) == key and ID.fullmatch(data["operation"])
         and plan["actions"] == [list(item) for item in ACTIONS]
         and all(plan[k] == v for k, v in local_binding().items()), "plan binding")
    return data


def verify():
    copy_data.tls("edge")
    copy_data.tls("prod", denied=True)
    copy_data.tls("edge", panel=True, denied=True)
    # Verify a permitted TLS name cannot expose the panel through a different HTTP host.
    cmd = ["curl", "-qsS", "--max-time", "5", "--noproxy", "*", "--cacert", p.HOME / "certificate.crt",
           "--connect-to", "app.solo.test:443:127.0.0.1:" + str(p.port("edge", True)),
           "-H", "Host: panel.solo.test", "-o", "/dev/null", "-w", "%{http_code}",
           "https://app.solo.test/api/health"]
    need(p.lab.output(*cmd) in ("403", "421"), "cross-host request")
    p.fixture("probe")
    for node in p.NODES:
        p.login(node)


def check_completed(data):
    expected = {}
    for node, action in ACTIONS[:data["index"]]:
        expected[node] = "reserved" if action == "reserve" else action
    intent = data["intent"]
    if intent and intent[1] == "reserve":
        phase = remote(intent[0], "observe", data["plan"], data["operation"])
        need(phase in ("absent", "reserved"), "unexpected reservation phase")
    for role, phase in expected.items():
        current = remote(role, "status", data["plan"], data["operation"])
        # Only the exact in-flight intent may have committed despite a lost reply.
        if current != phase:
            need(data.get("intent") == [role, current], "inconsistent receipt")


def transition(action, authorization, fault=None):
    with (p.HOME / "controller.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not os.path.lexists(JOURNAL):
            need(action == "apply", "no operation")
            plan = preview()
            need(plan.pop("changes") == len(ACTIONS), "journal appeared")
            need(plan["id"] == authorization, "PLAN_CHANGED")
            data = dict(plan=plan, operation=secrets.token_hex(32), index=0, intent=None)
            write(data)
        else:
            data = read()
            need((action == "resume" and data["operation"] == authorization)
                 or (action == "apply" and data["plan"]["id"] == authorization
                     and data["index"] == len(ACTIONS)), "RESUME_REQUIRED")
        check_completed(data)
        if data["index"] == len(ACTIONS):
            verify()
            return "NO_OP"
        while data["index"] < len(ACTIONS):
            i = data["index"]
            role, stage = ACTIONS[i]
            if i == 6:
                verify()
            if data["intent"] is None:
                data["intent"] = [role, stage]
                write(data)
            need(data["intent"] == [role, stage], "journal conflict")
            plan, op = data["plan"], data["operation"]
            observed = ("reserved" if stage == "reserve" else stage)
            if stage == "reserve":
                need(remote(role, "reserve", plan, op) == observed, "reservation")
            else:
                before = remote(role, "status", plan, op)
                if before != stage:
                    need(remote(role, stage, plan, op) == stage, "missing receipt")
            print("PASS target receipt", i, role, stage, flush=True)
            if fault == i:
                os._exit(73)
            data.update(index=i + 1, intent=None)
            write(data)
        verify()
        return "COMPLETE"


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("plan")
    commands.add_parser("status")
    for cmd, option in [("apply", "--approve-plan"), ("resume", "--operation")]:
        sub = commands.add_parser(cmd)
        sub.add_argument(option, dest="key", required=True)
        sub.add_argument("--lab-crash", type=int, choices=range(len(ACTIONS)))
    args = parser.parse_args()
    if args.action == "status":
        data = read()
        check_completed(data)
        print(json.dumps(dict(operation=data["operation"], steps=data["index"], total=len(ACTIONS),
                              guide="/etc/solo-vps/AGENTS.md", infra="/etc/solo-vps/INFRA.md", version=1)))
    elif args.action == "plan":
        with redirect_stdout(sys.stderr):
            plan = preview()
        print(json.dumps(dict(plan_id=plan["id"], changes=plan["changes"])))
    else:
        print(transition(args.action, args.key, args.lab_crash))


if __name__ == "__main__":
    main()
