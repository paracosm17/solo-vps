"""One owner-operated reverse connection. Independent of worker admission."""
import argparse
import base64
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import subprocess
import sys

SCHEMA = "solo-vps.nat-link.v1"
LOOP = "127.0.0.1"
FIELDS = {"gateway", "login", "ssh_port", "listen", "target", "tls_name"}
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}


def require(ok):
    if not ok:
        raise ValueError("profile")


def unique(rows):
    require(len(rows) == len(dict(rows)))
    return dict(rows)


def read(path, private=False):
    st = path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= 8192
            and st.st_uid in (0, os.geteuid()) and not st.st_mode & (0o077 if private else 0o022))
    return path.read_bytes()


def pub(raw):
    kind, body, *_ = raw.decode("ascii").split()
    require(kind == "ssh-ed25519")
    decoded = base64.b64decode(body, validate=True)
    require(len(decoded) == 51 and decoded.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"))
    return kind + " " + body


def host(value):
    require(type(value) is str and len(value) < 254)
    try:
        addr = ipaddress.ip_address(value)
        require(not addr.is_multicast and not addr.is_unspecified and "%" not in value)
        return
    except ValueError:
        pass
    require("." in value and re.search("[a-z]", value)
            and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s) for s in value.split(".")))


def profile(root):
    require(root.is_absolute() and root.resolve() == root
            and re.fullmatch(r"/[A-Za-z0-9/_.-]+", str(root)))
    st = root.stat()
    require(st.st_uid in (0, os.geteuid()) and not st.st_mode & 0o022)
    p = json.loads(read(root / "link.json"), object_pairs_hook=unique)
    require(type(p) is dict and p.keys() == FIELDS)
    host(p["gateway"])
    host(p["tls_name"])
    require(re.fullmatch("solo-link-[a-z0-9]{1,16}", p["login"]))
    for field in ("ssh_port", "listen", "target"):
        require(type(p[field]) is int and (1 if field == "ssh_port" else 1024) <= p[field] <= 65535)
    require(p["listen"] != p["ssh_port"])
    client = pub(read(root / "client.pub"))
    known = read(root / "known_hosts").decode("ascii").strip()
    require(known == "solo-entry " + pub(known.split(" ", 1)[1].encode()) and known != "solo-entry " + client)
    cert = read(root / "service.pem").decode("ascii")
    require(cert.count("BEGIN CERTIFICATE") == 1 and "PRIVATE KEY" not in cert)
    leaf = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert)).hexdigest()
    data = [SCHEMA, p, client, known, leaf]
    pin = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    return p, pin, client, cert, leaf


def policy(p, key):
    endpoint = f"{LOOP}:{p['listen']}"
    return (f'Match User {p["login"]}\n'
            '    AuthenticationMethods publickey\n    PasswordAuthentication no\n'
            '    AuthorizedKeysCommand none\n    TrustedUserCAKeys none\n'
            '    PubkeyAcceptedAlgorithms ssh-ed25519\n'
            '    KbdInteractiveAuthentication no\n    AllowTcpForwarding remote\n'
            '    AllowStreamLocalForwarding no\n    PermitOpen none\n'
            f'    PermitListen {endpoint}\n    GatewayPorts no\n    MaxSessions 0\n'
            '    PermitTunnel no\n    PermitTTY no\n    AllowAgentForwarding no\n'
            '    X11Forwarding no\n    PermitUserRC no\n'
            f'    AuthorizedKeysFile /etc/ssh/{p["login"]}.pub\nMatch all\n',
            f'restrict,port-forwarding,permitlisten="{endpoint}" {key}\n')


def command(root, p):
    options = ["BatchMode=yes", "IdentitiesOnly=yes", "IdentityAgent=none",
               "UserKnownHostsFile=" + str(root / "known_hosts"), "GlobalKnownHostsFile=/dev/null",
               "HostKeyAlias=solo-entry", "HostKeyAlgorithms=ssh-ed25519", "StrictHostKeyChecking=yes",
               "UpdateHostKeys=no", "ControlMaster=no", "ControlPath=none", "ForwardAgent=no",
               "ConnectTimeout=10", "ServerAliveInterval=10", "ServerAliveCountMax=2",
               "ExitOnForwardFailure=yes", "PreferredAuthentications=publickey", "LogLevel=ERROR"]
    return ["/usr/bin/ssh", "-F", "/dev/null", "-NT", "-i", str(root / "identity"),
            *["-o" + opt for opt in options], "-p", str(p["ssh_port"]),
            "-R", f"{LOOP}:{p['listen']}:{LOOP}:{p['target']}", "-l", p["login"], p["gateway"]]


def run(root, pin):
    # A supervisor owns restart and shutdown. Never search for or kill unrelated processes.
    p, actual, client, _, _ = profile(root)
    require(actual == pin)
    key = root / "identity"
    read(key, True)
    require(not (root / "identity-cert.pub").exists())
    public = subprocess.run(["/usr/bin/ssh-keygen", "-y", "-P", "", "-f", key],
                            env=ENV, capture_output=True, timeout=5, check=True).stdout
    require(pub(public) == client)
    argv = command(root, p)
    os.execve(argv[0], argv, ENV)


def check(p, cert, leaf):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.load_verify_locations(cadata=cert)
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    with socket.create_connection((LOOP, p["listen"]), timeout=5) as raw:
        with ctx.wrap_socket(raw, server_hostname=p["tls_name"]) as tls:
            if hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest() != leaf:
                return "TLS_MISMATCH"
    return "TLS_VERIFIED"


def main(args=None, parser_class=argparse.ArgumentParser):
    parser = parser_class(prog="solo-vps nat-link", allow_abbrev=False,
        description="Закрытая связь · Private link · 私有链路")
    parser.add_argument("action", choices=("plan", "policy", "key", "run", "check"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--expect")
    args = parser.parse_args(args)
    out = dict(schema=SCHEMA, authority="NONE", worker_registered=False, public_route=False)
    code = "CHECK_PROFILE"
    try:
        p, pin, key, cert, leaf = profile(args.directory)
        out["plan"] = pin
        if args.action == "plan":
            out.update(reason_code="PLAN", listen=p["listen"], target=p["target"])
        else:
            require(pin == args.expect)
            if args.action in ("policy", "key"):
                print(policy(p, key)[int(args.action == "key")], end="")
                return 0
            if args.action == "run":
                run(args.directory, pin)
            code = "CHECK_LINK"
            out["reason_code"] = check(p, cert, leaf)
    except (ValueError, KeyError, TypeError, IndexError, OSError, subprocess.SubprocessError,
            RecursionError, RuntimeError) as err:
        if isinstance(err, ssl.SSLError):
            code = "TLS_MISMATCH"
        out["reason_code"] = code
    ok = out["reason_code"] in ("PLAN", "TLS_VERIFIED")
    print(json.dumps(out), file=sys.stderr if args.action in ("key", "policy") else sys.stdout)
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
