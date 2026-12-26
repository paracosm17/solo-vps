"""Two pinned SSH sessions, one immutable plan and a host-side transition journal."""
from base64 import b64encode
from contextlib import contextmanager, ExitStack
import http.client
import json
import os
from pathlib import Path
import select
import socket
import ssl
import stat
import subprocess
import tempfile
import time
import zlib

from scripts import agent_guide
from scripts import mini_model as m
from scripts.mini_model import Blocked, digest, encode, need

ROOT = Path(__file__).resolve().parents[1]
MODULES = {"solo_vps_guard": "ansible/module_utils/solo_vps_guard.py",
           "solo_setup": "ansible/module_utils/solo_vps_setup.py",
           **{"scripts." + n: "scripts/" + n + ".py" for n in ("agent_guide", "mini_model", "mini_target")}}
RUNNER = """import sys,types,json,base64,zlib
pkg=types.ModuleType('scripts')
pkg.__path__=[]
sys.modules['scripts']=pkg
for name,source in json.loads(zlib.decompress(base64.b64decode(sys.stdin.buffer.readline()))):
    module=types.ModuleType(name)
    sys.modules[name]=module
    if '.' in name:
        setattr(pkg,name.split('.')[1],module)
    exec(compile(source,name,'exec'),module.__dict__)
pkg.mini_target.endpoint(sys.modules['solo_vps_guard'])
"""


def private(path, limit=65536):
    path = Path(path)
    need(path.is_absolute() and path.resolve(strict=True) == path, "PRIVATE_PATH")
    for directory in path.parents:
        info = directory.lstat()
        need(info.st_uid in (0, os.getuid()) and (not info.st_mode & 0o022 or
             (info.st_uid == 0 and info.st_mode & stat.S_ISVTX)), "PRIVATE_PARENT")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
             and not info.st_mode & 0o077 and 0 < info.st_size <= limit, "PRIVATE_FILE")
        return stream.read(limit+1)


def load_profile(path):
    data = m.validate(json.loads(private(path), object_pairs_hook=m.unique))
    public = json.loads(encode(data))
    trust = {}
    for name in ("ca", "origin_ca"):
        trust[name] = private(data[name], 262144)
        public[name] = digest(trust[name])
    for role in m.ROLES:
        # The target never receives filenames or administrator key material.
        private(data[role]["key"])
        public[role]["key"] = None
    return data, public, trust


def sources():
    files = [(name, (ROOT / path).read_text(encoding="utf-8")) for name, path in MODULES.items()]
    remote = b64encode(zlib.compress(encode(files), 9)) + b"\n"
    return remote, digest(remote + Path(__file__).read_bytes())


def receive(proc, timeout=60):
    deadline = time.monotonic() + timeout
    buf = b""
    while not buf.endswith(b"\n"):
        left = deadline - time.monotonic()
        need(left > 0 and select.select([proc.stdout], [], [], left)[0], "NODE_TIMEOUT")
        part = os.read(proc.stdout.fileno(), 65536)
        need(part and len(buf) + len(part) < 65536, "NODE_UNAVAILABLE")
        buf += part
    result = json.loads(buf, object_pairs_hook=m.unique)
    if "error" in result:
        reason = result["error"]
        need(reason in {"PROFILE_INVALID", "PROBE_FAILED", "UNSUPPORTED_OS", "NODE_IDENTITY",
             "SSH_POLICY", "HOST_POLICY", "TRANSPORT", "GUIDED_REQUIRED", "PLATFORM_HEALTH",
             "PLATFORM_VERSION", "INGRESS_BASE", "ORIGIN_TRUST", "INGRESS_CERT", "SHARED_TLS_KEY",
             "FILE_CONFLICT", "CONFIG_DRIFT", "UNIT_DRIFT", "PROCESS_DRIFT", "DEPENDENCY_DRIFT",
             "FIREWALL_DRIFT", "GUIDE_CONFLICT", "GUARD_CONFLICT", "TARGET_UNAVAILABLE", "PORT_BUSY",
             "UNQUALIFIED_IPV6"},
             "BAD_REPLY")
        raise Blocked(reason)
    return result


@contextmanager
def connection(role, data, public, source, write):
    import shlex
    node = data[role]
    with tempfile.TemporaryDirectory(prefix="solo-mini-") as folder:
        pin = Path(folder) / "pins"
        alias = "solo-" + role
        pin.write_text(alias + " ssh-ed25519 " + node["host_key"] + "\n")
        ssh = ["/usr/bin/ssh", "-T", "-F", "/dev/null", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
               "-oIdentityAgent=none", "-oStrictHostKeyChecking=yes", "-oGlobalKnownHostsFile=/dev/null",
               "-oHostKeyAlgorithms=ssh-ed25519", "-oUserKnownHostsFile=" + str(pin), "-oHostKeyAlias=" + alias,
               "-oConnectTimeout=8", "-oServerAliveInterval=5", "-oServerAliveCountMax=2",
               "-p", str(node["port"]), "-i", node["key"], node["admin"] + "@" + node["host"],
               "sudo -n /usr/bin/python3 -IBu -c " + shlex.quote(RUNNER)]
        with subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env={"PATH": "/usr/bin:/bin"}, bufsize=0) as proc:
            try:
                proc.stdin.write(source + encode(dict(profile=public, role=role, write=write)) + b"\n")
                obs = receive(proc)
                def rpc(action, **kw):
                    proc.stdin.write(encode(dict(action=action, **kw)) + b"\n")
                    need(receive(proc) == {"ok": True}, "BAD_REPLY")
                yield obs, rpc
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def probe(data, trust, role, host=None):
    node = data[role]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=trust["ca" if role == "ingress" else "origin_ca"].decode("ascii"))
    context.set_alpn_protocols(["http/1.1"])
    with socket.create_connection((node["host"], node["probe_port"]), 6) as tcp:
        with context.wrap_socket(tcp, server_hostname=data["domain"]) as tls:
            request = ("GET " + data["path"] + " HTTP/1.1\r\nHost: " + (host or data["domain"])
                       + "\r\nConnection: close\r\n\r\n")
            tls.sendall(request.encode())
            with http.client.HTTPResponse(tls) as response:
                response.begin()
                if host:
                    need(response.status == 403, "AUTHORITY_EXPOSED")
                else:
                    need(response.status == 200 and digest(response.read(65537)) == data["marker"],
                         "MARKER_MISMATCH")
                return digest(tls.getpeercert(binary_form=True))


def check_ingress(data, trust, leaf):
    need(probe(data, trust, "ingress") == leaf, "CERT_NOT_LOADED")
    probe(data, trust, "ingress", data["panel"])
    node = data["ingress"]
    # A strict single-name listener must reject the panel at handshake time.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=trust["ca"].decode("ascii"))
    with socket.create_connection((node["host"], node["probe_port"]), 6) as tcp:
        try:
            with ctx.wrap_socket(tcp, server_hostname=data["panel"]):
                raise Blocked("PANEL_EXPOSED")
        except ssl.SSLError as exc:
            need(exc.reason in ("SSLV3_ALERT_HANDSHAKE_FAILURE", "TLSV1_UNRECOGNIZED_NAME"),
                 "PANEL_EXPOSED")


def check_origin(data, trust):
    prod = data["prod"]
    try:
        with socket.create_connection((prod["host"], prod["probe_port"]), 4) as conn:
            conn.settimeout(3)
            # A forwarding gateway can accept TCP before its target rejects it.
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cadata=trust["origin_ca"].decode("ascii"))
            with ctx.wrap_socket(conn, server_hostname=data["domain"]):
                raise Blocked("ORIGIN_EXPOSED")
    except (TimeoutError, ConnectionRefusedError, ConnectionResetError, ssl.SSLEOFError):
        return


def ticket(plan_id, role, cursor, operation):
    return {"schema": 3, "kind": "mini", "role": role, "generation": 1, "plan_id": plan_id,
            "cursor": cursor, "operation": operation}


def progress(plan_id, records, membership):
    prod, edge = records["prod"], records["ingress"]
    if prod is None:
        need(edge is None, "ORPHAN_MEMBER")
        return 0, None
    cursor = prod["cursor"]
    op = prod["operation"]
    binding = membership if cursor == 8 else plan_id
    need(prod.get("plan_id") == binding, "PLAN_DRIFT")
    need(type(cursor) is int and 1 <= cursor <= 8 and (op is None if cursor == 8 else
         isinstance(op, str) and m.HEX.fullmatch(op)), "JOURNAL_INVALID")
    need(encode(prod) == encode(ticket(binding, "prod", cursor, op)), "JOURNAL_INVALID")
    expected = [ticket(membership, "ingress", 7, None)] if cursor >= 7 else [ticket(plan_id, "ingress", 2, op)]
    if cursor == 1:
        expected.append(None)
    if cursor == 6:
        expected.append(ticket(membership, "ingress", 7, None))
    need(any(encode(edge) == encode(candidate) for candidate in expected), "MEMBERSHIP_CONFLICT")
    return cursor, op


def execute(path, action, approval=None, *, hook=None, mandate=None):
    data, public, trust = load_profile(path)
    source, code = sources()
    if action == "preview":
        return dict(reason_code="OFFLINE", executable=False, steps=list(m.STEPS), changes=None)
    mutate = action in ("apply", "resume")
    for write in ([False, True] if mutate else [False]):
        with ExitStack() as stack:
            nodes = {role: stack.enter_context(connection(role, data, public, source, write)) for role in m.ROLES}
            obs = {r: nodes[r][0] for r in m.ROLES}
            calls = {r: nodes[r][1] for r in m.ROLES}
            records = {r: obs[r].pop("record") for r in m.ROLES}
            a, b = obs.values()
            need(a["machine"] != b["machine"] and a["peer"] == b["wg"] and b["peer"] == a["wg"]
                 and a["wg"] != b["wg"], "PEER_MISMATCH")
            plan_id = digest(encode(dict(profile=public, observed=obs, code=code, generation=1)))
            membership = digest(encode(dict(profile=public, generation=1,
                                   nodes={role: value["identity"] for role, value in obs.items()})))
            index, op = progress(plan_id, records, membership)
            report = dict(plan_id=plan_id, completed=index, total=len(m.STEPS), changes=len(m.STEPS)-index,
                          generation=1, profile="mini", next_action=m.STEPS[index] if index < 8 else "NONE")
            if index == 0:
                probe(data, trust, "prod")
            if index >= 4:
                calls["ingress"]("verify")
                check_ingress(data, trust, b["leaf"])
            if index >= 5:
                calls["prod"]("verify")
                check_origin(data, trust)
            if index == len(m.STEPS):
                if mutate:
                    need(action == "apply" and approval == plan_id, "PLAN_CHANGED")
                return dict(report, reason_code="NO_OP" if mutate else "OK", coverage="RECHECK")
            if not mutate:
                if index:
                    return dict(report, reason_code="RESUME_REQUIRED", operation=op, request_ok=False)
                return dict(report, reason_code="READY" if action == "plan" else "NOT_ACTIVE",
                            request_ok=action == "plan", steps=list(m.STEPS))
            if index:
                need(action == "resume" and approval == op, "RESUME_REQUIRED")
            else:
                need(action == "apply" and approval == plan_id, "PLAN_CHANGED")
            if mandate:
                mandate(plan_id, op)
            if not write:
                continue
            op = op or os.urandom(32).hex()

            def save(role, cursor, operation):
                new = ticket(plan_id if operation else membership, role, cursor, operation)
                if records[role] != new:
                    calls[role]("record", before=records[role], after=new)
                    records[role] = new

            for position in range(index, len(m.STEPS)):
                if mandate:
                    mandate(plan_id, op)
                if hook:
                    hook(position, "before")
                if position == 1:
                    save("ingress", 2, op)
                elif position == 2:
                    calls["ingress"]("prepare")
                elif position == 3:
                    calls["ingress"]("activate")
                elif position == 4:
                    calls["ingress"]("verify")
                    check_ingress(data, trust, b["leaf"])
                    calls["prod"]("activate")
                elif position == 5:
                    for call in calls.values():
                        call("verify")
                    check_ingress(data, trust, b["leaf"])
                    check_origin(data, trust)
                elif position == 6:
                    save("ingress", 7, None)
                if hook:
                    hook(position, "after")
                save("prod", position + 1, op if position < 7 else None)
            return dict(report, reason_code="ACTIVE", operation=op, completed=8, changes=8-index,
                        next_action="NONE", coverage="RESUMED" if index else "FULL")


def command(args):
    write = args.action in ("apply", "resume")
    try:
        need((args.action == "apply") == bool(args.approve_plan)
             and (args.action == "resume") == bool(args.operation), "APPROVAL_REQUIRED")
        report = execute(args.profile, args.action, args.approve_plan or args.operation)
    except Blocked as error:
        report = dict(reason_code=str(error), request_ok=False)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OSError,
            http.client.HTTPException, subprocess.SubprocessError):
        report = dict(reason_code="CHECK_TARGETS" if write else "CHECK_INPUT_OR_CONNECTION", request_ok=False)
    ok = report.setdefault("request_ok", True)
    if not ok:
        report.setdefault("next_action", "CHECK_STATUS" if write else "REVIEW")
    report.update(schema="solo-vps.mini.v1", read_only=not write, exit_code=0 if ok else 2,
                  node_guide=agent_guide.reference())
    print(encode(report).decode())
    return report["exit_code"]
