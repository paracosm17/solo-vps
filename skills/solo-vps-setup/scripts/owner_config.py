"""Private workstation inputs. Values are literal, never shell expressions."""

from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import time
from http.client import HTTPSConnection
from urllib.parse import urlencode

FIELDS = {
    "VPS_IP", "VPS_USER", "VPS_HOST_KEY_SHA256", "VPS_PASSWORD", "VPS_KEY_FILE",
    "ADMIN_USER", "ADMIN_KEY_FILE", "DASHBOARD_DOMAIN", "COOLIFY_EMAIL", "COOLIFY_PASSWORD",
    "RECOVERY_CONSOLE", "CLOUDFLARE_ZONE_ID", "CLOUDFLARE_TOKEN",
}
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class Stop(Exception):
    """Pass only constant public codes or names from FIELDS."""


def need(condition, code):
    if not condition:
        raise Stop(code)


def read_config(path):
    path = Path(path).expanduser()
    need(path.is_absolute(), "USE_ABSOLUTE_CONFIG_PATH")
    actual = path.resolve()
    need(not actual.is_relative_to(Path(__file__).resolve().parents[1])
         and not any((p / ".git").exists() for p in actual.parents), "CONFIG_INSIDE_PROJECT")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        raise Stop("CONFIG_UNREADABLE") from None
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        need(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
             and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) in (0o400, 0o600)
             and info.st_size <= 32768, "PRIVATE_CONFIG_REQUIRED")
        raw = f.read(32769)
    need(len(raw) <= 32768 and b"\0" not in raw, "CONFIG_FORMAT")
    values = {}
    for line in raw.decode("utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, sign, v = line.partition("=")
        need(sign and k in FIELDS and k not in values and len(v) <= 2048, "CONFIG_FORMAT")
        values[k] = v
    return values


def validate(cfg, finish=False):
    required = {"VPS_IP", "VPS_HOST_KEY_SHA256", "ADMIN_KEY_FILE", "RECOVERY_CONSOLE",
                "DASHBOARD_DOMAIN", "COOLIFY_EMAIL", "COOLIFY_PASSWORD"}
    missing = [k for k in sorted(required) if not cfg.get(k)]
    if not finish and not (cfg.get("VPS_PASSWORD") or cfg.get("VPS_KEY_FILE")):
        missing.append("VPS_PASSWORD_OR_VPS_KEY_FILE")
    if missing:
        raise Stop("MISSING " + " ".join(missing))
    need(cfg.get("VPS_USER", "root") == "root", "VPS_USER")
    need(not (cfg.get("VPS_PASSWORD") and cfg.get("VPS_KEY_FILE")), "CHOOSE_ONE_ROOT_LOGIN")
    need(cfg["RECOVERY_CONSOLE"] == "confirmed", "RECOVERY_CONSOLE")
    need(re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", cfg["VPS_HOST_KEY_SHA256"]), "VPS_HOST_KEY_SHA256")
    try:
        address = ipaddress.IPv4Address(cfg["VPS_IP"])
    except ValueError:
        raise Stop("VPS_IP") from None
    need(address.is_global and not address.is_multicast, "VPS_IP")
    admin = cfg.get("ADMIN_USER", "ops")
    need(admin != "root" and re.fullmatch("[a-z_][a-z0-9_-]{0,31}", admin), "ADMIN_USER")
    domain = cfg["DASHBOARD_DOMAIN"]
    need(3 <= len(domain) <= 253 and domain.count(".") >= 2 and domain.split(".")[-1].isalpha()
         and all(LABEL.fullmatch(v) for v in domain.split(".")), "DASHBOARD_DOMAIN")
    need(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cfg["COOLIFY_EMAIL"]), "COOLIFY_EMAIL")
    password = cfg["COOLIFY_PASSWORD"]
    need(12 <= len(password.encode()) <= 72 and all(re.search(p, password) for p in (
        "[A-Z]", "[a-z]", "[0-9]", r"[^A-Za-z0-9\s]")) and password != cfg.get("VPS_PASSWORD"),
        "COOLIFY_PASSWORD")
    if cfg.get("CLOUDFLARE_TOKEN") or cfg.get("CLOUDFLARE_ZONE_ID"):
        need(re.fullmatch("[a-f0-9]{32}", cfg.get("CLOUDFLARE_ZONE_ID", ""))
             and re.fullmatch("[A-Za-z0-9_-]{20,256}", cfg.get("CLOUDFLARE_TOKEN", "")),
             "CLOUDFLARE_CONFIG")


def identity(value, label):
    path = Path(value).expanduser()
    need(path.is_absolute() and not path.is_symlink() and path.is_file(), label)
    info = path.stat()
    need(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) in (0o400, 0o600)
         and info.st_nlink == 1, label)
    return str(path)


def admin_public_key(cfg):
    path = identity(cfg["ADMIN_KEY_FILE"], "ADMIN_KEY_FILE")
    result = subprocess.run(["ssh-keygen", "-y", "-P", "", "-f", path], capture_output=True,
                            stdin=subprocess.DEVNULL, timeout=10)
    fields = result.stdout.split()
    need(result.returncode == 0 and len(fields) >= 2 and fields[0] == b"ssh-ed25519", "ADMIN_KEY_FILE")
    return b" ".join(fields[:2]).decode("ascii")


def addresses(domain):
    try:
        return {row[4][0] for row in socket.getaddrinfo(domain, 443, type=socket.SOCK_STREAM)}
    except socket.gaierror as exc:
        if exc.errno == socket.EAI_NONAME:
            return set()
        raise Stop("DNS_UNAVAILABLE") from None


def cloudflare(cfg, method, params):
    con = HTTPSConnection("api.cloudflare.com", timeout=15)
    path = "/client/v4/zones/" + cfg["CLOUDFLARE_ZONE_ID"] + "/dns_records"
    headers = {"Authorization": "Bearer " + cfg["CLOUDFLARE_TOKEN"], "Content-Type": "application/json"}
    try:
        if method == "GET":
            con.request("GET", path + "?" + urlencode(params), headers=headers)
        else:
            con.request("POST", path, body=json.dumps(params), headers=headers)
        response = con.getresponse()
        need(200 <= response.status < 300, "DNS_API")
        envelope = json.loads(response.read(256000))
        need(envelope.get("success") is True, "DNS_API")
        return envelope["result"]
    finally:
        con.close()


def ensure_dns(cfg, create=False):
    domain, host = cfg["DASHBOARD_DOMAIN"], cfg["VPS_IP"]
    resolved = addresses(domain)
    if resolved == {host}:
        return
    need(not resolved, "DNS_CONFLICT")
    need(create and cfg.get("CLOUDFLARE_TOKEN"), "DNS_REQUIRED")
    need(cloudflare(cfg, "GET", {"name": domain}) == [], "DNS_RECORD_EXISTS")
    record = cloudflare(cfg, "POST", {"name": domain, "type": "A", "content": host, "proxied": False, "ttl": 1})
    need(record.get("content") == host and record.get("proxied") is False, "DNS_API")
    for _ in range(30):
        resolved = addresses(domain)
        if resolved == {host}:
            return
        need(not resolved, "DNS_CONFLICT")
        time.sleep(4)
    raise Stop("DNS_PROPAGATING")
