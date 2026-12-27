"""Trusted controller for one cold generation and one pinned replacement."""
import os
from pathlib import Path
import re
import select
import shlex
import subprocess
import tempfile
import time

from scripts import rebuild_model as model
from scripts.existing_common import HEX, Stop, decode, digest, encode, lock, read, reply, require
from scripts.existing_common import save, same_directory, workspace
from scripts.operator_worker import ENV, OPTIONS, check_key

HANDLER = "/root/solo-rebuild/scripts/rebuild_host.py"
WRITE = ("capture", "cancel-capture", "return-source", "isolate", "restore")
COPY = ("inspect", "isolate-plan", "isolate", "restore-plan", "restore")


def parser(commands):
    service = commands.add_parser("rebuild", help="back up or recover a declared guided host (full source)")
    actions = service.add_subparsers(dest="action", required=True)
    for name in ("capture-plan", "capture", "cancel-capture", "return-source-plan", "return-source", "status", *COPY):
        sub = actions.add_parser(name, allow_abbrev=False, help=(
            "check an exact local copy offline" if name == "inspect" else
            "run an approved step over SSH" if name in WRITE else "read a pinned host over SSH"))
        if name != "inspect":
            sub.add_argument("--state", type=Path, required=True, help="private solo-rebuild workspace")
            sub.add_argument("--lab", action="store_true", help="real SSH through a private loopback forward")
        if name in COPY:
            sub.add_argument("--archive", type=Path, required=True)
            sub.add_argument("--sha256", required=True, help="expected digest from separately trusted records")
            sub.add_argument("--identity", type=Path, required=True, help="off-host age identity, never sent")
        if name in WRITE:
            sub.add_argument("--approve-plan", required=True)
            sub.add_argument("--exclusive", action="store_true", required=True,
                             help="other writers and jobs have been paused")
        if name == "isolate":
            sub.add_argument("--console", action="store_true", required=True, help="independent recovery console tested")
        if name == "restore":
            sub.add_argument("--old-host-fenced", action="store_true", required=True,
                             help="the old host cannot serve or write, including on restart")
        sub.add_argument("--json", action="store_true", help="always prints one redacted JSON document")


def decrypt(args):
    require(HEX.fullmatch(args.sha256), "PIN_ARCHIVE")
    encrypted = read(args.archive, model.LIMIT + (1 << 20))
    require(digest(encrypted) == args.sha256, "ARCHIVE_MISMATCH")
    identity = read(args.identity, 8192)
    keys = [line for line in identity.splitlines() if line and not line.startswith(b"#")]
    require(len(keys) == 1 and re.fullmatch(rb"AGE-SECRET-KEY-1[A-Z0-9]{58}", keys[0]), "AGE_IDENTITY")
    with os.fdopen(os.memfd_create("identity", os.MFD_CLOEXEC), "w+b") as mem:
        mem.write(identity)
        mem.seek(0)
        fd = mem.fileno()
        opened = subprocess.run(["/usr/bin/age", "--decrypt", "-i", f"/proc/self/fd/{fd}"],
                                pass_fds=(fd,), env=ENV, input=encrypted, capture_output=True, timeout=240)
    require(not opened.returncode and len(opened.stdout) <= model.LIMIT, "DECRYPT_FAILED")
    info = model.validate(opened.stdout)["info"]
    return info, opened.stdout


def handshake(pipe, seconds=180):
    deadline = time.monotonic() + seconds
    answer = bytearray()
    while len(answer) <= 8192:
        remaining = deadline - time.monotonic()
        require(remaining > 0 and select.select([pipe], [], [], remaining)[0], "RETRY_STATUS")
        chunk = os.read(pipe.fileno(), 8193 - len(answer))
        require(chunk, "RETRY_STATUS")
        answer.extend(chunk)
        if b"\n" in chunk:
            require(answer.endswith(b"\n") and len(answer) <= 8192
                    and answer.count(b"\n") == 1, "BAD_REPLY")
            return bytes(answer)
    raise Stop("BAD_REPLY")


def ready_limit(prior, info):
    # A cold resume rechecks each saved service sequentially under the
    # reservation. Budget 120s for PHP, 40s for health and 80s for inspection.
    # Use the validated local generation, never a timeout supplied by SSH.
    count = len(info["data"])
    require(1 <= count <= 4 and type(prior.get("services")) is int and prior["services"] == count,
            "BAD_REPLY")
    return 180 + 240 * count


def exchange(argv, request, *, data=None, expected=None, ready_seconds=180):
    first = encode(request)
    require(len(first) <= 32768, "REQUEST_LIMIT")
    # Privileged stdout is never printed by the transport. Restore waits for
    # a separate go-ahead after a locked quarantine check on the actual host.
    with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=ENV, start_new_session=True) as p:
        try:
            if data is None:
                output, _ = p.communicate(first, timeout=1800)
            else:
                p.stdin.write(first)
                p.stdin.flush()
                ready = handshake(p.stdout, ready_seconds)
                if decode(ready) != expected:
                    p.stdin.close()
                    p.wait(timeout=15)
                    require(p.returncode == 2, "CHECK_QUARANTINE")
                    output = ready
                else:
                    output, _ = p.communicate(data, timeout=1800)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=20)
        require(output and len(output) <= 2 * model.LIMIT and p.returncode in (0, 2), "RETRY_STATUS")
        result = decode(output)
        require(isinstance(result, dict) and result.get("exit_code", 0) == p.returncode
                and re.fullmatch("[A-Z0-9_]{1,60}", result["reason_code"]), "BAD_REPLY")
        return result


def remote_command(operation):
    command = ["/usr/bin/sudo", "-n"]
    # The fixed wrapper checks SSH_CONNECTION before sudo loses it. A public
    # port may be forwarded, but the session must reach guest port 22.
    if operation:
        from scripts import rebuild_journal as ledger
        command += ["/usr/bin/systemd-run", "--unit=" + ledger.unit(operation), "--quiet",
                    "--wait", "--pipe", "--collect", "--property=KillMode=control-group",
                    "--property=LimitCORE=0", "--property=MemorySwapMax=0"]
    return [*command, "/usr/bin/python3", "-IB", HANDLER]


def checked_command(argv):
    script = 'set -eu; set -f; set -- $SSH_CONNECTION; test "$#" -eq 4; test "$4" = 22; '
    return script + 'case "$3" in *:*) exit 2;; esac; exec ' + shlex.join(argv)


def invoke(args, state, folder, fd, header, content):
    from scripts import rebuild_journal as journal
    raw = read(state / "host.json")
    endpoint = model.endpoint(decode(raw), args.lab)
    key = state / "admin"
    admin = check_key(key)
    pin = endpoint["ssh_host_key"]
    save(folder / "known", ("solo-worker " + pin + "\n").encode())
    header.update(action=args.action, code=journal.code(), pin=model.network_name(pin))
    if "capture" in args.action or args.action.startswith("return-source"):
        original = read(state / "inventory.json")
        header["inventory"] = model.owner(decode(original))
    operation = None
    if args.action in WRITE:
        operation = args.approve_plan
        require(args.exclusive and HEX.fullmatch(operation), "PLAN_CHANGED")
        header.update(key=operation, exclusive=True)
        if args.action == "isolate":
            header["console"] = args.console
        if args.action == "restore":
            header.update(old_host_fenced=args.old_host_fenced, content=digest(content))

    def send(request, unit, data=None, expected=None, ready_seconds=180):
        same_directory(state, fd)
        require(read(state / "host.json") == raw and check_key(key) == admin, "CONTROLLER_CHANGED")
        if "capture" in args.action or args.action.startswith("return-source"):
            require(read(state / "inventory.json") == original, "INVENTORY_CHANGED")
        argv = ["/usr/bin/ssh", *OPTIONS, "-oUserKnownHostsFile=" + str(folder / "known"),
                "-oServerAliveInterval=10", "-oServerAliveCountMax=3", "-p", str(endpoint["port"]),
                "-T", "-i", str(key), "ops@" + endpoint["host"], checked_command(remote_command(unit))]
        return exchange(argv, request, data=data, expected=expected, ready_seconds=ready_seconds)

    if args.action == "return-source":
        prior = send(dict(header, action="return-source-plan"), None)
        if prior.get("exit_code") or prior.get("reason_code") == "NO_OP":
            return prior
        require(prior["plan_id"] == args.approve_plan, "PLAN_CHANGED")
        return send(header, prior["operation"])
    if args.action == "restore":
        prior = send(dict(header, action="restore-plan"), None)
        if prior.get("exit_code"):
            return prior
        require(prior["plan_id"] == args.approve_plan, "PLAN_CHANGED")
        unit = prior["operation"]
        return send(header, unit, data=content, expected=dict(ready=args.approve_plan, operation=unit),
                    ready_seconds=ready_limit(prior, header["info"]))
    result = send(header, operation)
    if args.action == "capture" and result.get("reason_code") == "CAPTURED":
        encrypted = model.binary(result.pop("data"), model.LIMIT + (1 << 20))
        require(digest(encrypted) == result["sha256"] and encrypted.startswith(b"age-encryption.org/v1\n"),
                "ARCHIVE_MISMATCH")
        same_directory(state, fd)
        archive = state / (operation + ".age")
        if not os.path.lexists(archive):
            save(archive, encrypted)
        require(read(archive, model.LIMIT + (1 << 20)) == encrypted, "ARCHIVE_CONFLICT")
        result.update(plan_id=operation, next_action="VERIFY_EXTERNAL_COPY")
    return result


def execute(args):
    os.umask(0o077)
    content = None
    header = {}
    if args.action in COPY:
        info, content = decrypt(args)
        if args.action == "inspect":
            return dict(reason_code="GENERATION_CHECKED", live_probe=False, changes=0, restore="UNTESTED",
                        captured=info["captured"], services=len(info["data"]), version=info["platform"]["version"],
                        sha256=args.sha256)
        header.update(info=info, sha256=args.sha256)
    state = workspace(args.state, "solo-rebuild")
    with lock(state) as fd, tempfile.TemporaryDirectory(prefix="solo-rebuild-") as private:
        result = invoke(args, state, Path(private), fd, header, content)
    if "failed_check" in result:
        require(result.get("reason_code") == "CHECK_REPLACEMENT" and result.get("exit_code") == 2
                and result["failed_check"] in model.FAILED_CHECKS, "BAD_REPLY")
    fields = {"reason_code", "failed_check", "exit_code", "changes", "captured", "services", "plan_id", "phase", "sha256",
              "kind", "operation", "public_handoff", "rollback", "quarantine", "source_fencing", "stops_panel",
              "next_action", "reservation", "reboot_required", "incoming", "outgoing", "private_only"}
    if "writer_access" in result:
        access = result.pop("writer_access")
        require(type(access) is list and 1 <= len(access) <= 4
                and all(v in ("ACTIVE", "BOTH_GRANTED", "DB_LOGIN", "FILE_OWNER", "CLOSED", "UNKNOWN")
                        for v in access), "BAD_REPLY")
    else:
        access = None
    require(set(result) <= fields, "BAD_REPLY")
    for item in result.values():
        require(item is None or type(item) in (int, bool)
                or (isinstance(item, str) and re.fullmatch("[A-Z0-9_]{1,64}|capture|restore|[a-f0-9]{64}", item)),
                "BAD_REPLY")
    if access is not None:
        result["writer_access"] = access
    return dict(result, live_probe=True)


def command(args):
    def call():
        try:
            return execute(args)
        except Stop:
            raise
        except Exception:
            raise Stop("CHECK_RECOVERY") from None
    return reply("rebuild", call)
