"""Measure fresh TLS on the two pinned lab administration streams. No listening sockets."""
from contextlib import closing
from pathlib import Path
import math
import shlex
import socket
import ssl
import subprocess as sp
import tempfile
import time

import pair as p

need = p.lab.require
NAME = "probe.solo.test"
REQUEST = b"GET /check HTTP/1.1\r\nHost: probe.solo.test\r\nConnection: close\r\n\r\n"
RESPONSE = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
TIMEOUT_MS = 2000

# The remote side accepts a single hard-coded request over a pinned SSH channel.
# It discards its key before reading any bytes. A deliberately stalled request is
# the negative control. No application or live endpoint is involved.
SERVER = r"""
import os, ssl, subprocess, sys, tempfile
from pathlib import Path
with tempfile.TemporaryDirectory() as work:
    command = ['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:prime256v1',
               '-nodes','-days','1','-keyout','key','-out','probe.crt','-subj','/CN=probe.solo.test',
               '-addext','subjectAltName=DNS:probe.solo.test']
    subprocess.run(command, check=True, cwd=work, capture_output=True, timeout=6)
    root = Path(work)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(root / 'probe.crt', root / 'key')
    cert = (root / 'probe.crt').read_bytes()
    ctx.num_tickets = 0
src, dest = ssl.MemoryBIO(), ssl.MemoryBIO()
conn = ctx.wrap_bio(src, dest, server_side=True)
def emit(data):
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
def receive(action):
    while True:
        try:
            return action()
        except ssl.SSLWantReadError:
            emit(dest.read())
            fragment = os.read(0, 8192)
            if not fragment:
                raise RuntimeError('peer closed')
            src.write(fragment)
emit(len(cert).to_bytes(4,'big')+cert)
receive(conn.do_handshake)
emit(dest.read())
if receive(conn.read) != b'GET /check HTTP/1.1\r\nHost: probe.solo.test\r\nConnection: close\r\n\r\n':
    raise RuntimeError('wrong request')
if sys.argv[1] != 'blocked':
    conn.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n' + (b'no' if sys.argv[1] == 'wrong-body' else b'ok'))
    emit(dest.read())
else:
    # Only the controller may release this blocked exchange.
    if os.read(0,1):
        raise RuntimeError('unexpected input')
"""


def remaining(until):
    left = until - time.monotonic()
    if left <= 0:
        raise TimeoutError("probe deadline")
    return left


def exact(sock, length, until):
    data = bytearray()
    while len(data) < length:
        sock.settimeout(remaining(until))
        more = sock.recv(length - len(data))
        need(more, "short response")
        data.extend(more)
    return bytes(data)


def exchange(node, *, blocked=False, negative=None):
    need(node in ("prod", "edge", "extra") and node in p.NODES, "guest")
    w = p.lab.owned(p.work(node))
    need(p.lab.monitor(w, "query-status")["running"], "stopped")
    target = "blocked" if blocked else "success"
    if negative == "wrong-body":
        target = negative
    command = 'sudo -n test "$(sudo -n cat /root/.solo-vps-disposable-clean-target)" = ' + p.token(node)
    command += " && umask 077 && exec timeout 20 python3 -IBc " + shlex.quote(SERVER) + " " + target
    args = ["ssh", "-F", "/dev/null", "-p", str(p.port(node)), "-T", "-oBatchMode=yes",
            "-oIdentitiesOnly=yes", "-oIdentityAgent=none", "-oStrictHostKeyChecking=yes",
            "-oGlobalKnownHostsFile=/dev/null", "-oUserKnownHostsFile=" + str(w / "pins"),
            "-oConnectTimeout=8", "-i", str(w / "admin"), "ops@127.0.0.1", command]
    if negative == "unknown-pin":
        with tempfile.TemporaryDirectory(dir=w) as temp:
            pins = Path(temp) / "pins"
            pins.touch(mode=0o600)
            args[args.index("-oUserKnownHostsFile=" + str(w / "pins"))] = "-oUserKnownHostsFile=" + str(pins)
            result = sp.run(args, stdin=sp.DEVNULL, capture_output=True, timeout=12)
            need(not result.stdout and result.returncode == 255 and b"Host key verification failed" in result.stderr,
                 "untrusted SSH")
            return
    client, pipe = socket.socketpair()
    with closing(client), closing(pipe):
        proc = sp.Popen(args, stdin=pipe, stdout=pipe, stderr=sp.DEVNULL)
        pipe.close()
        try:
            setup_deadline = time.monotonic() + 15
            length = int.from_bytes(exact(client, 4, setup_deadline), "big")
            need(100 < length <= 4096, "bad trust response")
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cadata=exact(client, length, setup_deadline).decode("ascii"))
            start = time.monotonic()
            deadline = start + TIMEOUT_MS / 1000
            client.settimeout(remaining(deadline))
            if negative == "wrong-name":
                try:
                    with ctx.wrap_socket(client, server_hostname="different.solo.test"):
                        raise RuntimeError("untrusted TLS accepted")
                except ssl.SSLCertVerificationError as error:
                    need(error.verify_code == 62, "unexpected TLS failure")
                    return
            with ctx.wrap_socket(client, server_hostname=NAME) as tls:
                tls.settimeout(remaining(deadline))
                tls.sendall(REQUEST)
                tls.settimeout(remaining(deadline))
                if blocked:
                    try:
                        tls.recv(1)
                    except TimeoutError:
                        need(time.monotonic() - start >= TIMEOUT_MS / 1000, "unexpected short failure")
                    else:
                        raise RuntimeError("missing controlled timeout")
                    latency = None
                else:
                    result = exact(tls, len(RESPONSE), deadline)
                    if negative == "wrong-body":
                        need(result != RESPONSE and result == RESPONSE[:-2] + b"no", "wrong body control")
                        return
                    need(result == RESPONSE, "wrong application response")
                    latency = math.ceil(1000 * (time.monotonic() - start))
                    need(0 < latency <= TIMEOUT_MS, "unexpected latency")
            need(proc.wait(timeout=8) == 0, "remote probe")
            return latency
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except sp.TimeoutExpired:
                    proc.kill()
                    proc.wait()
