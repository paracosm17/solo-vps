"""Disposable P4 vault. Fixed loopback TLS endpoint. No ambient cloud profiles."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time

from botocore.config import Config
from botocore.exceptions import ClientError
from botocore.session import Session

import pair

need = pair.lab.require
ROOT = pair.lab.private(pair.HOME / "vault")
KEYS = ROOT / "owner"
CA = ROOT / "tls/public.crt"
BUCKET = "p4-vault-"
HOST = "127.0.0.1:9000"
ROLES = ("prod", "edge", "station")
RPO = 7200
RTO = 5400


def local(cmd, env, data=None):
    # Never expose command arguments, credentials, stderr or archive bytes.
    try:
        result = subprocess.run(cmd, env=env, input=data, capture_output=True, timeout=150)
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("vault command unavailable or timed out") from None
    if result.returncode:
        raise VaultError(cmd[0], result.returncode, result.stderr)
    return result.stdout


class VaultError(RuntimeError):
    """Classify injected failures without logging CLI arguments or stderr."""

    def __init__(self, command, code, stderr):
        super().__init__(f"vault command failed: {command} {code}")
        self.bad_key = b"wrong password or no key found" in stderr.lower()
        self.damaged = (b"damaged pack files" in stderr.lower()
                        and b"repository contains errors" in stderr.lower())


def bootstrap():
    KEYS.mkdir(mode=0o700, exist_ok=True)
    env = dict(PATH="/usr/bin:/bin", HOME=str(ROOT), MC_CONFIG_DIR=str(ROOT / "mc"))

    def admin(*args):
        local(["minio-client", "admin", *args], env)

    for role in ROLES:
        password = KEYS / (role + ".password")
        if not password.exists():
            password.write_text(secrets.token_hex(32))
        arn = f"arn:aws:s3:::{BUCKET}{role}"
        local(["minio-client", "mb", "--ignore-existing", "lab/" + BUCKET + role], env)
        prefix = arn + "/" + role
        for write in (False, True):
            name = "test-" + role + ("-writer" if write else "-restore")
            keyfile = KEYS / name
            if not keyfile.exists():
                keyfile.write_text(secrets.token_hex(24))
            rules = [
                dict(Effect="Allow", Resource=[arn], Action=["s3:GetBucketLocation"]),
                dict(Effect="Allow", Resource=[arn], Action=["s3:ListBucket"]),
                dict(Effect="Allow", Resource=[prefix + "/*"], Action=["s3:GetObject"]),
            ]
            if write:
                rules += [dict(Effect="Allow", Resource=[prefix + "/*"],
                               Action=["s3:PutObject", "s3:AbortMultipartUpload", "s3:ListMultipartUploadParts"]),
                          dict(Effect="Allow", Resource=[prefix + "/locks/*"], Action=["s3:DeleteObject"])]
            policy = KEYS / (name + ".json")
            policy.write_text(json.dumps(dict(Version="2012-10-17", Statement=rules)))
            admin("user", "add", "lab", name, keyfile.read_text())
            admin("policy", "create", "lab", name, str(policy))
            admin("policy", "attach", "lab", name, "--user", name)
    if not (KEYS / "auth").exists():
        (KEYS / "auth").write_bytes(secrets.token_bytes(32))
    print("PASS separate S3 roles")


def credentials(role, write):
    need(role in ROLES, "role")
    name = "test-" + role + ("-writer" if write else "-restore")
    return name, (KEYS / name).read_text()


def client(role, write=False):
    user, secret = credentials(role, write)
    return Session().create_client("s3", region_name="us-east-1", endpoint_url="https://" + HOST,
        aws_access_key_id=user, aws_secret_access_key=secret, verify=str(CA),
        config=Config(signature_version="s3v4", proxies={}, connect_timeout=3, read_timeout=8,
                      retries={"max_attempts": 0}, s3={"addressing_style": "path"}))


def repo(role, *args, write=False, data=None, wrong=False):
    user, secret = credentials(role, write)
    env = dict(PATH="/usr/bin:/bin", HOME=str(KEYS), AWS_ACCESS_KEY_ID=user, AWS_SECRET_ACCESS_KEY=secret,
               AWS_DEFAULT_REGION="us-east-1", AWS_REGION="us-east-1", AWS_EC2_METADATA_DISABLED="true",
               RESTIC_REPOSITORY=f"s3:https://{HOST}/{BUCKET}{role}/{role}",
               RESTIC_PASSWORD_FILE=str(KEYS / (("station" if wrong else role) + ".password")))
    return local(["restic", "--no-cache", "--cacert", str(CA), "--retry-lock", "0s",
                  "-o", "s3.bucket-lookup=path", *([] if write else ["--no-lock"]), *args], env, data)


def denied(fn):
    try:
        fn()
    except ClientError as exc:
        need(exc.response["ResponseMetadata"]["HTTPStatusCode"] == 403, "expected forbidden")
        return
    raise ValueError("S3 authorization failure")


def rights():
    witnesses = {}
    for role in ROLES:
        actor = client(role, True)
        key = role + "/checks/" + secrets.token_hex(10)
        packet = secrets.token_bytes(64)
        obj = dict(Bucket=BUCKET + role, Key=key)
        actor.put_object(**obj, Body=packet)
        witnesses[role] = obj, packet
    for role, (obj, packet) in witnesses.items():
        actor, reader = client(role, True), client(role)
        denied(lambda: actor.delete_object(**obj))
        denied(lambda: reader.put_object(**obj, Body=b"blocked"))
        denied(lambda: reader.delete_object(**obj))
        other = "edge" if role == "prod" else "prod"
        for foreign, (existing, _) in witnesses.items():
            if role != foreign:
                denied(lambda: actor.get_object(**existing))
                denied(lambda: reader.get_object(**existing))
                denied(lambda: actor.put_object(**existing, Body=b"blocked"))
        denied(lambda: actor.put_object(Bucket=BUCKET + role, Key=other + "/checks/test", Body=b"blocked"))
        need(reader.get_object(**obj)["Body"].read() == packet, "wrong readback")
        lock = dict(Bucket=BUCKET + role, Key=role + "/locks/" + secrets.token_hex(32))
        actor.put_object(**lock, Body=packet)
        actor.delete_object(**lock)
        need(actor.list_objects_v2(Bucket=BUCKET + role, Prefix=role + "/locks/")["KeyCount"] == 0, "lock left")
    print("PASS TLS readback, cross-prefix, delete denials, lock cleanup")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def seal(doc):
    return hmac.digest((KEYS / "auth").read_bytes(), json.dumps(doc, sort_keys=True).encode(), "sha256").hex()


def authenticate(receipt, now):
    doc = receipt["set"]
    need(hmac.compare_digest(receipt["tag"], seal(doc)), "unauthenticated manifest")
    need(0 <= now - doc["created"] <= RPO, "stale recovery set")
    need(set(doc["members"]) == set(ROLES), "incomplete recovery set")
    return doc


def save(members, created):
    need(set(members) == set(ROLES), "missing member")
    doc = dict(created=created, generation=secrets.token_hex(16), members={})
    for role in ROLES:
        body = members[role]
        store = client(role, True)
        if not store.list_objects_v2(Bucket=BUCKET + role, Prefix=role + "/config")["KeyCount"]:
            repo(role, "init", write=True)
        raw = repo(role, "backup", "--stdin", "--stdin-filename", role, "--json",
                   "--tag", doc["generation"], write=True, data=body)
        snap = json.loads(raw.splitlines()[-1])["snapshot_id"]
        need(len(snap) == 64, "short id")
        doc["members"][role] = dict(snapshot=snap, sha256=digest(body))
        need(store.list_objects_v2(Bucket=BUCKET + role, Prefix=role + "/locks/")["KeyCount"] == 0, "lock")
    receipt = dict(set=doc, tag=seal(doc))
    need(read(receipt) == members, "S3 readback")
    return receipt


def read(receipt):
    doc = authenticate(receipt, time.time())
    result = {}
    for role, meta in doc["members"].items():
        raw = repo(role, "dump", meta["snapshot"], "/" + role)
        need(digest(raw) == meta["sha256"], "member mismatch")
        result[role] = raw
    return result


def negative(receipt):
    role = "prod"
    doc = receipt["set"]
    for sample, when in ((dict(receipt, tag="0"*64), time.time()), (receipt, doc["created"] + RPO + 1)):
        try:
            authenticate(sample, when)
        except ValueError:
            continue
        raise RuntimeError("bad manifest accepted")
    try:
        repo("prod", "dump", doc["members"]["prod"]["snapshot"], "/prod", wrong=True)
    except VaultError as exc:
        need(exc.bad_key, "ambiguous key failure")
    else:
        raise RuntimeError("wrong key accepted")
    # Dedicated disposable generation. Save exact encrypted pack bytes for repair before fault injection.
    writer = client("prod", True)
    listing = writer.list_objects_v2(Bucket=BUCKET + role, Prefix="prod/data/")
    need(not listing["IsTruncated"], "unexpectedly large lab repository")
    pack = max(listing["Contents"], key=lambda entry: entry["Size"])["Key"]
    obj = dict(Bucket=BUCKET + role, Key=pack)
    original = writer.get_object(**obj)["Body"].read()
    with tempfile.TemporaryDirectory(dir=KEYS) as temp:
        repair = Path(temp) / "encrypted-pack"
        repair.write_bytes(original)
        try:
            writer.put_object(**obj, Body=b"deliberate lab corruption")
            try:
                repo("prod", "check", "--read-data")
            except VaultError as exc:
                need(exc.damaged, "ambiguous pack failure")
                print("PASS corrupt S3 pack, wrong password, stale set and manifest rejected")
            else:
                raise RuntimeError("corruption undetected")
        finally:
            writer.put_object(**obj, Body=repair.read_bytes())
    for role in ROLES:
        repo(role, "check", "--read-data")
    read(receipt)
    print("PASS repaired repositories checked, no immutability claim")
