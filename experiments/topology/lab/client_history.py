"""Exercise controller selection in a disposable home, with no target SSH or writer."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

import archive_source as archive

ROOT = Path(__file__).resolve().parents[3]
PIN = re.compile("[a-f0-9]{40}")
BINARY = "bin/solo-vps"

MANIFEST = r"""
import json,sys
sys.path.insert(0,sys.argv[1])
from scripts import operator_bootstrap as b
print(json.dumps(b.BUNDLE + b.STABLE_FILES + b.MINI_FILES + b.EXISTING_FILES))
"""


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def run(home, *argv, data=b"", timeout=180, status=0):
    env = dict(PATH="/usr/bin:/bin", HOME=str(home), LANG="C.UTF-8", GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", TMPDIR=str(home / "tmp"))
    result = subprocess.run(argv, cwd=home, env=env, input=data, capture_output=True, timeout=timeout)
    if result.returncode != status:
        hint = next((key for key in ("rate limit", "release", "installation path", "unreachable", "network")
                     if key.encode() in result.stderr.lower()), "unexpected exit")
        raise RuntimeError(f"{Path(argv[0]).name} returned {result.returncode}, {hint}")
    return result.stdout


def checkout(home, tag, pin, *, moved=False):
    need(PIN.fullmatch(pin) and (re.fullmatch(r"v[12]\.\d\.0", tag)
                                or tag in {"v2.1.1", "v2.4.1"}), "unverified pin")
    tree = home / (tag + "-org" if moved else tag)
    upstream = archive.UPSTREAM if moved else archive.HISTORICAL
    run(home, "git", "init", "-q", tree)
    run(home, "git", "-C", tree, "config", "protocol.https.allow", "never")
    run(home, "git", "-C", tree, "remote", "add", "origin", upstream)
    run(home, "git", "-C", tree, "fetch", "--no-tags", "-q", "--depth", "1", str(ROOT), pin)
    run(home, "git", "-C", tree, "checkout", "-q", "--detach", pin)
    # A private tag is meaningful only after comparing to the pinned SHA.
    run(home, "git", "-C", tree, "tag", tag, pin)
    need(run(home, "git", "-C", tree, "rev-parse", "HEAD").decode().strip() == pin, "foreign tree")
    return tree


def bridge(home):
    """Old binaries cannot discover downloads at the new address. Use the fixed bridge only."""
    pin = "5da170be7bc3c5a79fe305cfddefb8ed73d84396"
    archive.checked({"v2.1.1": pin})
    return checkout(home, "v2.1.1", pin, moved=True) / BINARY


def witness(home):
    directory = home / ".local/share/solo-vps"
    item = directory / "state/cli/installation.json"
    need(item.is_file() and json.loads(item.read_bytes())["ssh_host_pin"], "missing registration or pin")
    return {str(p.relative_to(home)): (p.stat().st_ino, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).digest())
            for p in directory.rglob("*") if p.is_file()}


def register(home, source, pin, tag, *, launcher=None):
    # Documentation-only address and synthetic public bytes. Never contact this host.
    cfg = home / ".local/share/solo-vps/config"
    cfg.mkdir(parents=True)
    (cfg / "config.yml").write_bytes((source / "config/config.example.yml").read_bytes())
    (cfg / "hosts.yml").write_text(
        "all:\n  hosts:\n    example:\n      ansible_host: 203.0.113.10\n      ansible_user: ops\n")
    raw = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"r" * 32
    public = cfg / "host.pub"
    public.write_text("ssh-ed25519 " + base64.b64encode(raw).decode() + "\n")
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip("=")
    run(home, *(launcher or archive.launcher(source, {tag: pin})), "register", "--source", source, "--tag", tag, "--commit", pin,
        "--host-public-key", public, "--confirm-host-key", fingerprint)
    record = json.loads((cfg.parent / "state/cli/installation.json").read_bytes())
    need(record["registration_reported"] and record["release"]["commit"] == pin, "missing report")
    return witness(home)


def verify_layout(home, source, pin, baseline):
    base = home / ".local/lib/solo-vps-cli"
    binary = home / ".local/bin/solo-vps"
    target = base / ("v4-" + pin)
    need((base / "current").readlink() == Path(target.name) and binary.resolve(strict=True) == target / BINARY,
         "incorrect selection")
    manifest = set(json.loads(run(home, "/usr/bin/python3", "-IB", "-c", MANIFEST, source)))
    need(manifest and BINARY in manifest and not any(p.is_symlink() for p in target.rglob("*"))
         and {str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()} == manifest, "wrong files")
    for name in manifest:
        path = target / name
        need(path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o777 == (0o700 if name == BINARY else 0o600)
             and path.read_bytes() == (source / name).read_bytes(), "bundle drift")
    need(witness(home) == baseline, "changed registration")
    return binary
