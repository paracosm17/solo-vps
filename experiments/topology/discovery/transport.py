"""Only fixed SSH inventory and direct TLS GET/HEAD. No ambient cloud sessions."""
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import time
from urllib.parse import quote, urlencode


class Stop(Exception):
    """Only static reason codes may cross the output boundary."""


def require(condition, code="PROFILE_INVALID"):
    if not condition:
        raise Stop(code)


def private(path):
    require(isinstance(path, str) and os.path.isabs(path))
    entry = Path(path)
    require(str(entry.resolve(strict=True)) == path)
    meta = entry.stat()
    require(stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid() and meta.st_nlink == 1
            and not meta.st_mode & 0o077 and meta.st_size <= 65536)
    for parent in entry.parents:
        info = parent.stat()
        require(info.st_uid in (0, os.getuid()) and not info.st_mode & 0o022)
    return entry


def unique(pairs):
    data = dict(pairs)
    require(len(pairs) == len(data), "AMBIGUOUS_JSON")
    return data


def hostname(value):
    require(isinstance(value, str) and len(value) <= 253 and "." in value
            and all(re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                    for part in value.split(".")) and value.split(".")[-1].isalpha())
    return value


def https(host, method, path, headers):
    require(method in ("GET", "HEAD") and path.startswith("/") and not path.startswith("//"))
    connection = http.client.HTTPSConnection(hostname(host), timeout=10)
    try:
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        data = response.read(1048577)
        require(len(data) <= 1048576, "RESPONSE_LIMIT")
        status = response.status
        if status in (403, 429, 503) and any(word in data.lower() for word in (
                b"cap_exceeded", b"capexceeded", b"quotaexceeded", b"transaction_cap", b"download_cap")):
            raise Stop("QUOTA")
        if status == 429:
            delay = response.getheader("Retry-After", "")
            if re.fullmatch("[0-9]{1,6}", delay):
                raise RateLimited(int(delay))
            raise Stop("RATE_LIMIT")
        if status in (401, 403):
            raise Stop("PERMISSION_DENIED")
        require(status == 200, "REDIRECT" if 300 <= status < 400 else "HTTP_ERROR")
        return data, response.headers
    finally:
        connection.close()


class RateLimited(Stop):
    def __init__(self, delay):
        super().__init__("RATE_LIMIT")
        self.delay = delay


def cf_get(path, token):
    require(re.fullmatch(r"/(?:zones|accounts)/[a-zA-Z0-9_/?=&-]+", path))
    body, _ = https("api.cloudflare.com", "GET", "/client/v4" + path,
                    {"Authorization": "Bearer " + token})
    doc = json.loads(body, object_pairs_hook=unique)
    require(doc.get("success") is True and not doc.get("errors") and "result" in doc,
            "CF_PARTIAL")
    return doc


def s3_request(profile, method, key="", params=None):
    # Use the SDK signer only. A Session would enable implicit credentials,
    # profile configuration, redirects and additional endpoints.
    from botocore.auth import S3SigV4Auth
    from botocore.awsrequest import AWSRequest
    from botocore.credentials import Credentials

    host = hostname(profile["endpoint"])
    bucket = profile["bucket"]
    require(re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
            and re.fullmatch("[a-z0-9-]{1,48}", profile["region"]))
    require(profile["style"] in ("path", "virtual"))
    require((method == "GET" and not key and params and params.get("list-type") == "2")
            or (method == "HEAD" and key and not params))
    if profile["style"] == "virtual":
        host = hostname(bucket + "." + host)
    path = ("/" + bucket if profile["style"] == "path" else "") + "/" + quote(key, safe="/")
    if params:
        path += "?" + urlencode(params, quote_via=quote)
    req = AWSRequest(method=method, url="https://" + host + path)
    credentials = Credentials(profile["access_key"], profile["secret_key"], profile.get("session_token"))
    S3SigV4Auth(credentials, "s3", profile["region"]).add_auth(req)
    return https(host, method, path, dict(req.headers))


# Fixed source sent on stdin. No inventory values are interpolated. No sudo,
# package installation, Docker API access or remote temp files requested.
PROBE = r"""
import hashlib, json, pathlib, platform, re, subprocess
P = pathlib.Path
raw = P('/etc/machine-id').read_bytes().strip()
if not re.fullmatch(b'[0-9a-f]{32}', raw) or int(raw, 16) == 0:
    raise ValueError()
osdata = platform.freedesktop_os_release()
packages = subprocess.run(['/usr/bin/dpkg-query', '-W', '-f=${db:Status-Status} ${Version}\\n',
                           'docker-ce', 'docker.io'], capture_output=True, timeout=4,
                          env={'PATH':'/usr/bin:/bin', 'LC_ALL':'C'}).stdout.decode()
versions = re.findall(r'(?m)^installed (?:[0-9]+:)?([0-9]+\.[0-9]+\.[0-9]+)', packages)
public, local = set(), set()
for table in ('tcp', 'tcp6'):
    for line in P('/proc/net', table).read_text().splitlines()[1:]:
        cols = line.split()
        if cols[3] != '0A':
            continue
        ip, port = cols[1].split(':')
        port = int(port, 16)
        if port in (22, 80, 443, 8000, 6001, 6002):
            (local if ip in ('0100007F', '00000000000000000000000001000000') else public).add(port)
print(json.dumps(dict(machine=hashlib.sha256(raw).hexdigest(), os=osdata['ID'],
    engine=versions[0] if len(versions)==1 else 'UNKNOWN',
    release=osdata['VERSION_ID'], arch=platform.machine(), local=sorted(local),
    bound=sorted(public), docker=P('/usr/bin/docker').is_file(),
    socket=P('/run/docker.sock').is_socket(), guide=P('/etc/solo-vps/INFRA.md').is_file())))
"""


def read_probe(child, seconds=20):
    deadline = time.monotonic() + seconds
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(child.stdout, selectors.EVENT_READ)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                raise TimeoutError()
            part = os.read(child.stdout.fileno(), 4097 - len(data))
            if not part:
                break
            data.extend(part)
            require(len(data) <= 4096, "SSH_UNKNOWN")
    require(child.wait(timeout=max(0, deadline - time.monotonic())) == 0, "SSH_UNKNOWN")
    return data


def ssh(node):
    address = str(ipaddress.ip_address(node["ip"]))
    require(re.fullmatch("[a-z_][a-z0-9_-]{0,30}", node["user"]) and node["user"] != "root")
    key, pins = private(node["key"]), private(node["known_hosts"])
    # Accept exactly one pre-verified Ed25519 pin per address.
    pin = pins.read_text().strip().split()
    require(len(pin) == 3 and pin[:2] == [address, "ssh-ed25519"]
            and re.fullmatch("[A-Za-z0-9+/=]+", pin[2]))
    options = ["BatchMode=yes", "IdentitiesOnly=yes", "IdentityAgent=none",
               "ClearAllForwardings=yes", "ForwardAgent=no", "StrictHostKeyChecking=yes",
               "UpdateHostKeys=no", "GlobalKnownHostsFile=/dev/null", "ConnectTimeout=8",
               "HostKeyAlgorithms=ssh-ed25519", "PasswordAuthentication=no"]
    require(re.fullmatch("/[a-zA-Z0-9_/.-]+", str(pins)))
    with subprocess.Popen(
        ["/usr/bin/ssh", "-F", "/dev/null", "-T", "-i", str(key),
         "-o", "UserKnownHostsFile=" + str(pins),
         *[value for item in options for value in ("-o", item)], "-l", node["user"],
         address, "/usr/bin/python3 -IB -"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={"PATH": "/usr/bin:/bin", "LANG": "C"}) as child:
        try:
            child.stdin.write(PROBE.encode())
            child.stdin.close()
            data = read_probe(child)
        finally:
            if child.poll() is None:
                child.kill()
    return json.loads(data, object_pairs_hook=unique)
