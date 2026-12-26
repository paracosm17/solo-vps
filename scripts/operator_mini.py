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
    if "standby" in data:
        reserve = data["standby"]
        private(reserve["ingress"]["key"])
        trust["standby"] = private(reserve["ca"], 262144)
        public["standby"]["ca"] = digest(trust["standby"])
        public["standby"]["ingress"]["key"] = None
    for role in m.ROLES:
        # The target never receives filenames or administrator key material.
        private(data[role]["key"])
        public[role]["key"] = None
    return data, public, trust


def sources():
    files = [(name, (ROOT / path).read_text(encoding="utf-8")) for name, path in MODULES.items()]
    remote = b64encode(zlib.compress(encode(files), 9)) + b"\n"
    return remote, digest(remote + Path(__file__).read_bytes())


def send(proc, data):
    deadline = time.monotonic() + 15
    os.set_blocking(proc.stdin.fileno(), False)
    while data:
        left = deadline - time.monotonic()
        need(left > 0 and select.select([], [proc.stdin], [], left)[1], "NODE_TIMEOUT")
        n = os.write(proc.stdin.fileno(), data[:4096])
        need(n > 0, "NODE_UNAVAILABLE")
        data = data[n:]


def panel(ssh):
    # Independent direct-tcpip connection, the same channel used for admin login.
    with subprocess.Popen([*ssh[:-2], "-W", "127.0.0.1:8000", ssh[-2]],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"}, bufsize=0) as proc:
        try:
            send(proc, b"GET /api/health HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
            deadline = time.monotonic() + 14
            raw = b""
            while True:
                left = deadline - time.monotonic()
                need(left > 0 and select.select([proc.stdout], [], [], left)[0], "ADMIN_PATH")
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                raw += chunk
                need(len(raw) <= 16384, "ADMIN_PATH")
            headers, _, body = raw.partition(b"\r\n\r\n")
            lines = headers.lower().split(b"\r\n")
            need(proc.wait(timeout=2) == 0 and lines[0] == b"http/1.1 200 ok" and (
                body == b"OK" and b"content-length: 2" in lines or
                body == b"2\r\nOK\r\n0\r\n\r\n" and b"transfer-encoding: chunked" in lines), "ADMIN_PATH")
        finally:
            if proc.poll() is None:
                proc.kill()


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
             "UNQUALIFIED_IPV6", "ACCESS_PORT", "SCOPE_REQUIRED", "EXTRA_LISTENER"},
             "BAD_REPLY")
        raise Blocked(reason)
    return result


@contextmanager
def ssh_options(role, data):
    node = data[role]
    with tempfile.TemporaryDirectory(prefix="solo-mini-") as folder:
        pin = Path(folder) / "pins"
        alias = "solo-" + role
        pin.write_text(alias + " ssh-ed25519 " + node["host_key"] + "\n")
        ssh = ["/usr/bin/ssh", "-T", "-F", "/dev/null", "-oBatchMode=yes", "-oIdentitiesOnly=yes",
               "-oIdentityAgent=none", "-oStrictHostKeyChecking=yes", "-oGlobalKnownHostsFile=/dev/null",
               "-oHostKeyAlgorithms=ssh-ed25519", "-oUserKnownHostsFile=" + str(pin), "-oHostKeyAlias=" + alias,
               "-oConnectTimeout=8", "-oServerAliveInterval=5", "-oServerAliveCountMax=2",
               "-p", str(node["port"]), "-i", node["key"], node["admin"] + "@" + node["host"]]
        yield ssh


@contextmanager
def connection(role, data, public, source, write):
    import shlex
    with ssh_options(role, data) as options:
        ssh = [*options, "sudo -n /usr/bin/python3 -IBu -c " + shlex.quote(RUNNER)]
        with subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env={"PATH": "/usr/bin:/bin"}, bufsize=0) as proc:
            try:
                send(proc, source + encode(dict(profile=public, role=role, write=write)) + b"\n")
                obs = receive(proc)
                if role == "prod":
                    panel(ssh)
                def rpc(action, **kw):
                    send(proc, encode(dict(action=action, **kw)) + b"\n")
                    need(receive(proc) == {"ok": True}, "BAD_REPLY")
                    if role == "prod" and action in ("activate", "verify"):
                        panel(ssh)
                yield obs, rpc
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def client_socket(node, unix=None):
    if unix is None:
        return socket.create_connection((node["host"], node["probe_port"]), 6)
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(6)
    try:
        client.connect(unix)
        return client
    except OSError:
        client.close()
        raise


def probe(data, trust, role, host=None, *, unix=None):
    node = data[role]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=trust["ca" if role == "ingress" else "origin_ca"].decode("ascii"))
    context.set_alpn_protocols(["http/1.1"])
    with client_socket(node, unix) as tcp:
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


def check_ingress(data, trust, leaf, *, unix=None):
    need(probe(data, trust, "ingress", unix=unix) == leaf, "CERT_NOT_LOADED")
    probe(data, trust, "ingress", data["panel"], unix=unix)
    node = data["ingress"]
    # A strict single-name listener must reject the panel at handshake time.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cadata=trust["ca"].decode("ascii"))
    with client_socket(node, unix) as tcp:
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


def pending_record(record):
    """Recognize a local cursor independently. It never authorizes a write."""
    if not isinstance(record, dict):
        return False
    cursor = record.get("cursor")
    if type(cursor) is not int or not 1 <= cursor < 8:
        return False
    if not all(isinstance(record.get(key), str) and m.HEX.fullmatch(record[key])
               for key in ("operation", "plan_id", "intent", "approved")):
        return False
    expected = dict(ticket(record["plan_id"], "prod", cursor, record["operation"]),
                    intent=record["intent"], approved=record["approved"])
    return encode(record) == encode(expected)


def membership_id(profile, prod, ingress):
    return digest(encode(dict(profile=profile, generation=1, nodes=dict(prod=prod, ingress=ingress))))


def completion(record, *, ingress_identity=None):
    need(isinstance(record, dict) and all(isinstance(record.get(k), str) and m.HEX.fullmatch(record[k])
         for k in ("last_operation", "plan_id")), "JOURNAL_INVALID")
    base = ticket(record["plan_id"], "prod", 8, None)
    expected = dict(base, last_operation=record["last_operation"])
    if ingress_identity is not None:
        need(isinstance(ingress_identity, str) and m.HEX.fullmatch(ingress_identity), "JOURNAL_INVALID")
        expected.update(ingress_identity=ingress_identity)
    need(encode(record) == encode(expected), "JOURNAL_INVALID")
    return base


def progress(plan_id, records, membership, *, intent=None, ingress_identity=None):
    prod, edge = records["prod"], records["ingress"]
    if prod is None:
        need(edge is None, "ORPHAN_MEMBER")
        return 0, None
    cursor = prod["cursor"]
    op = prod["operation"]
    if cursor == 8 and intent is not None:
        prod = completion(prod, ingress_identity=ingress_identity)
    if cursor != 8 and intent is not None:
        need(pending_record(prod), "JOURNAL_INVALID")
        need(prod["intent"] == intent, "PLAN_DRIFT")
        plan_id = prod["plan_id"]
        prod = {k: v for k, v in prod.items() if k not in ("approved", "intent")}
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


def execute(path, action, approval=None, *, hook=None, mandate=None, reapprove=None):
    need(mandate is None or action in ("apply", "resume"), "INVALID_SCOPE")
    data, public, trust = load_profile(path)
    source, code = sources()
    if action == "preview":
        return dict(reason_code="OFFLINE", executable=False, steps=list(m.STEPS), changes=None)
    mutate = action in ("apply", "resume", "reapprove")
    for write in ([False, True] if mutate else [False]):
        with ExitStack() as stack:
            nodes = {role: stack.enter_context(connection(role, data, public, source, write)) for role in m.ROLES}
            obs = {r: nodes[r][0] for r in m.ROLES}
            calls = {r: nodes[r][1] for r in m.ROLES}
            records = {r: obs[r].pop("record") for r in m.ROLES}
            pointers = [r for r in m.ROLES if obs[r].pop("pointer_conflict", False)]
            a, b = obs.values()
            need(a["machine"] != b["machine"] and a["peer"] == b["wg"] and b["peer"] == a["wg"]
                 and a["wg"] != b["wg"], "PEER_MISMATCH")
            plan_id = digest(encode(dict(profile=public, observed=obs, code=code, generation=1)))
            membership = membership_id(public, a["identity"], b["identity"])
            witness = b["identity"] if "standby" in public else None
            # A reapproval can change only the loaded leaf. The original plan
            # and immutable intent still bind both members and controller code.
            basis = {role: dict(item, leaf=None) for role, item in obs.items()}
            intent = digest(encode(dict(profile=public, observed=basis, code=code, generation=1)))
            index, op = progress(plan_id, records, membership, intent=intent, ingress_identity=witness)
            initial = records["prod"]["plan_id"] if op else plan_id
            renewal = bool(op and records["prod"]["approved"] != plan_id)
            report = dict(plan_id=plan_id, completed=index, total=len(m.STEPS), changes=len(m.STEPS)-index,
                          generation=1, profile="mini", next_action=m.STEPS[index] if index < 8 else "NONE")
            if pointers:
                report.update(warnings=["POINTER_CONFLICT"], preserved_home_on=pointers)
            if index == 0:
                probe(data, trust, "prod")
            if index >= 4:
                calls["ingress"]("verify")
                check_ingress(data, trust, b["leaf"])
            if index >= 5:
                calls["prod"]("verify")
                check_origin(data, trust)
            if index == len(m.STEPS):
                if mandate:
                    need(records["prod"]["last_operation"] == mandate.operation, "PERMIT_MISMATCH")
                if action == "resume":
                    raise Blocked("NO_PENDING_OPERATION")
                if mutate:
                    need(action == "apply" and approval == plan_id, "PLAN_CHANGED")
                return dict(report, reason_code="NO_OP" if mutate else "OK", coverage="RECHECK",
                            last_operation=records["prod"]["last_operation"], membership=membership)
            if renewal or action == "reapprove":
                if not mutate:
                    return dict(report, reason_code="REAPPROVE_CERT", operation=op, request_ok=False)
                need(renewal and action == "reapprove" and reapprove == plan_id and approval == op,
                     "PLAN_DRIFT")
                if not write:
                    continue
                new = dict(records["prod"], approved=plan_id)
                calls["prod"]("record", before=records["prod"], after=new)
                return dict(report, reason_code="REAPPROVED", operation=op, next_action="RESUME")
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
            op = op or (mandate.operation if mandate else os.urandom(32).hex())

            def change(role, action, **kw):
                if mandate:
                    mandate(plan_id, op)
                calls[role](action, **kw)

            def save(role, cursor, operation):
                new = ticket(initial if operation else membership, role, cursor, operation)
                if role == "prod" and not operation:
                    new.update(last_operation=op)
                    if witness:
                        new.update(ingress_identity=witness)
                if operation and role == "prod":
                    new.update(intent=intent, approved=plan_id)
                if records[role] != new:
                    change(role, "record", before=records[role], after=new)
                    records[role] = new

            for position in range(index, len(m.STEPS)):
                if mandate:
                    mandate(plan_id, op)
                if hook:
                    hook(position, "before")
                if position == 1:
                    save("ingress", 2, op)
                elif position == 2:
                    change("ingress", "prepare")
                elif position == 3:
                    change("ingress", "activate")
                elif position == 4:
                    calls["ingress"]("verify")
                    check_ingress(data, trust, b["leaf"])
                    change("prod", "activate")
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
                if hook:
                    hook(position, "committed")
            return dict(report, reason_code="ACTIVE", operation=op, completed=8, changes=8-index,
                        next_action="NONE", coverage="RESUMED" if index else "FULL")


def partial_status(profile, report):
    try:
        data, public, _ = load_profile(profile)
        with connection("prod", data, public, sources()[0], False) as (local, _):
            receipt = local["record"]
            if pending_record(receipt):
                report.update(coverage="PROD_ONLY", completed=receipt["cursor"], total=len(m.STEPS),
                              operation=receipt["operation"], next_action="RESTORE_PEER_AND_RECHECK")
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OSError,
            http.client.HTTPException, subprocess.SubprocessError):
        pass


def command(args):
    write = args.action in ("apply", "resume", "reapprove")
    try:
        need((args.action in ("apply", "reapprove")) == bool(args.approve_plan)
             and (args.action in ("resume", "reapprove")) == bool(args.operation), "APPROVAL_REQUIRED")
        report = execute(args.profile, args.action, args.operation or args.approve_plan, reapprove=args.approve_plan)
    except Blocked as error:
        report = dict(reason_code=str(error), request_ok=False)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OSError,
            http.client.HTTPException, subprocess.SubprocessError):
        report = dict(reason_code="CHECK_TARGETS" if write else "CHECK_INPUT_OR_CONNECTION", request_ok=False)
    if args.action == "status" and "completed" not in report:
        partial_status(args.profile, report)
    ok = report.setdefault("request_ok", True)
    if not ok:
        report.setdefault("next_action", "CHECK_STATUS" if write else "REVIEW")
    report.update(schema="solo-vps.mini.v1", read_only=not write, exit_code=0 if ok else 2,
                  node_guide=agent_guide.reference())
    print(encode(report).decode())
    return report["exit_code"]
