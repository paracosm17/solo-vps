"""Offline inventory of recovery inputs for one VPS. Never execute a transfer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
import tempfile
import tomllib
import zlib

import yaml

from scripts.operator_installation import InstallationError, owned_path, settings
from scripts.operator_queries import query_output
from scripts.recovery_kit import RecoveryKitError, read_verified_kit


ALIAS = re.compile(r"[a-z][a-z0-9_-]{0,31}")
VERSION = re.compile(r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}")
REVISION = re.compile(r"v[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}|[0-9a-f]{40}")
DIGEST = re.compile("sha256:[0-9a-f]{64}")
HASH = re.compile("[0-9a-f]{64}")
MAX_SIZE = 128 * 1024
KIT_LIMIT = 32 * 1024**2
MAX_RESOURCES = 100
SYSTEMS = {"ubuntu-24.04-amd64": "Ubuntu 24.04 amd64", "ubuntu-26.04-amd64": "Ubuntu 26.04 amd64",
           "debian-13-amd64": "Debian 13 amd64"}


def language(ru, en, zh):
    from scripts.solo_vps_cli import _language
    return {"ru": ru, "en": en, "zh": zh}[_language()]


REVIEW = {
    "source": language("Подготовьте точную ревизию Solo VPS и те же версии ОС и Coolify.",
                       "Obtain the exact Solo VPS source and matching OS and Coolify versions.",
                       "准备相同的 Solo VPS 源码版本、操作系统和 Coolify 版本。"),
    "access": "Confirm workstation SSH, provider recovery and DNS access.",
    "keys": "Check the separate age backup and access to the previous Coolify key.",
    "credentials": "Confirm the kit's SOPS bundle decrypts and gives access to the restic repository.",
    "mounts": "Account for every volume and bind mount, including uploads.",
    "dependencies": "Review external services and application configuration.",
    "jobs": "Account for background jobs and identify where writes must stop.",
}
HINTS = {
    "INVENTORY_MISSING": "Run solo-vps move --init on the workstation.",
    "INVENTORY_EXISTS": "Edit the existing file or select a new --inventory path.",
    "INVENTORY_INVALID": "Check the private TOML file against the move guide.",
    "PRIVATE_FILE_REQUIRED": "Use a private regular file outside the source tree, owned by you with mode 0600.",
    "INIT_INTERACTIVE": "Create the inventory interactively without output or verification options.",
    "INIT_CANCELLED": "No inventory was created.",
    "KIT_MISSING": "Copy the recovery kit to the workstation and select it with --kit.",
    "KIT_INVALID": "Check the private kit and verify the original export again.",
    "KIT_REVISION": "Match the kit to the reviewed Solo VPS source revision.",
    "KIT_CREDENTIALS": "Check the SOPS structure of the kit's backup bundle.",
    "KIT_OFFSITE": "Confirm the independent copy and record its SHA-256 in kit_sha256.",
    "MISSING_COPY": "Obtain and check an external copy for this resource.",
    "LOCAL_ONLY": "Copy this resource outside the VPS and verify it there.",
    "STALE_COPY": "Obtain a newer external copy within the selected age limit.",
    "NO_RESTORE": "Record a successful isolated restore and application readback.",
    "OTHER_COPY_TESTED": "The restore used a different copy. Rehearse the listed copy.",
    "COPY_ID_MISSING": "Record the SHA-256 of the archive or the full snapshot ID.",
    "COPY_SELECTION_INVALID": "Select each dump or archived volume once, using its resource name from the report.",
    "COPY_FILE_UNAVAILABLE": "Check that the selected file is private, nonempty, readable and unchanged.",
    "COPY_HASH_MISMATCH": "The selected file differs from copy_id. Locate the original verified copy.",
    "VOLUME_METHOD": "Record the application-specific volume backup method.",
    "IMAGE_MISSING": "Record the immutable image digest.",
    "IMAGE_UNCHECKED": "Confirm this exact digest can be pulled from an independent environment.",
    "REVIEW_REQUIRED": "Review the outstanding owner checks.",
    "REHEARSAL_CANDIDATE": "Plan the isolated rehearsal. Keep the source in service.",
}


class InventoryError(ValueError):
    def __init__(self, reason="INVENTORY_INVALID"):
        self.reason = reason
        super().__init__(reason)


def require(ok, reason="INVENTORY_INVALID"):
    if not ok:
        raise InventoryError(reason)


def table(value, allowed=None):
    require(isinstance(value, dict))
    if allowed is not None:
        require(value.keys() <= set(allowed))
    return value


def aliases(values):
    require(isinstance(values, list) and len(values) <= MAX_RESOURCES)
    for value in values:
        require(isinstance(value, str) and ALIAS.fullmatch(value))
    require(len(values) == len(set(values)))
    return values


def timestamp(raw, now):
    if raw == "":
        return None
    if isinstance(raw, str):
        require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})", raw))
        raw = datetime.fromisoformat(raw)
    require(isinstance(raw, datetime) and raw.tzinfo is not None)
    value = raw.astimezone(timezone.utc)
    require(value <= now)
    return value


def utc(value):
    return value.isoformat().replace("+00:00", "Z") if value else None


def backup_metadata(blob):
    """Recognize the expected bundle shape only. The owner verifies actual decryption."""
    if not blob or len(blob) > MAX_SIZE:
        return False
    try:
        parsed = yaml.safe_load(blob)
    except (yaml.YAMLError, ValueError, RecursionError, OverflowError):
        return False
    if not isinstance(parsed, dict) or not isinstance(parsed.get("sops"), dict):
        return False
    meta = parsed["sops"]
    age = meta.get("age")
    if not isinstance(age, list) or not any(
        isinstance(entry, dict) and entry.get("recipient") and entry.get("enc") for entry in age
    ):
        return False
    fields = ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "RESTIC_PASSWORD"]
    if "AWS_SESSION_TOKEN" in parsed:
        fields.append("AWS_SESSION_TOKEN")
    values = [meta.get("mac"), *(parsed.get(key) for key in fields)]
    return all(isinstance(v, str) and v.startswith("ENC[") and v.endswith("]") for v in values)


def inspect_kit(path, revision, attestation, now):
    """The kit's own checksums prove integrity, never the physical location of a copy."""
    row = {"resource": "kit", "status": "KIT_INVALID", "integrity": "UNKNOWN"}
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o077 or info.st_size > KIT_LIMIT):
            return row
        manifest, contents = read_verified_kit(path, max_payload_bytes=KIT_LIMIT, max_members=1024)
        created = timestamp(manifest["created_at_utc"], now)
        require(created)
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        after = path.lstat()
        require(os.path.samestat(info, after) and info.st_ctime_ns == after.st_ctime_ns)
    except FileNotFoundError:
        return dict(row, status="KIT_MISSING")
    except (OSError, ValueError, KeyError, TypeError, EOFError, OverflowError, RecursionError,
            tarfile.TarError, RecoveryKitError, zlib.error):
        return row
    if manifest.get("source_revision") != revision:
        reason = "KIT_REVISION"
    elif not backup_metadata(contents.get("secrets/backup.enc.yaml")):
        reason = "KIT_CREDENTIALS"
    elif actual != attestation:
        reason = "KIT_OFFSITE"
    else:
        reason = "OK"
    return dict(row, status=reason, integrity="PASS", created_at=utc(created))


def copy_row(kind, name, item, now, limit):
    fields = {"location", "backup_at", "copy_id", "restored_id", "restored_at"}
    table(item, fields | ({"method"} if kind == "volume" else set()))
    location = item.get("location", "")
    require(location in ("", "vps", "workstation", "object_storage", "external"))
    method = item.get("method", "")
    require(method in ("", "archive", "snapshot", "file_copy"))
    backup = timestamp(item.get("backup_at", ""), now)
    copy_id, restored_id = item.get("copy_id", ""), item.get("restored_id", "")
    for value in (copy_id, restored_id):
        require(isinstance(value, str) and (not value or HASH.fullmatch(value)))
    restored = timestamp(item.get("restored_at", ""), now)
    require(bool(restored_id) == bool(restored))
    tested = bool(copy_id and copy_id == restored_id)
    if tested and backup:
        require(backup <= restored)
    if location == "vps":
        reason = "LOCAL_ONLY"
    elif not backup or not location:
        reason = "MISSING_COPY"
    elif kind == "volume" and not method:
        reason = "VOLUME_METHOD"
    elif now - backup > limit:
        reason = "STALE_COPY"
    elif not copy_id:
        reason = "COPY_ID_MISSING"
    elif not restored:
        reason = "NO_RESTORE"
    elif not tested:
        reason = "OTHER_COPY_TESTED"
    else:
        reason = "OK"
    row = {
        "resource": f"{kind}/{name}" if name else kind, "status": reason,
        "location": location or None, "backup_at": utc(backup), "restored_at": utc(restored),
        "age_hours": int((now - backup) // timedelta(hours=1)) if backup else None,
        "tested_copy": tested,
    }
    if kind == "volume":
        row["method"] = method or None
    return row


def compare_file(path, expected):
    """Hash a caller-selected file. Never take paths from the inventory or open the archive."""
    if not expected:
        return "COPY_ID_MISSING"
    try:
        path = owned_path(Path(path))
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.geteuid()
                    or before.st_mode & 0o077 or before.st_nlink != 1 or not before.st_size):
                return "COPY_FILE_UNAVAILABLE"
            digest = hashlib.sha256()
            remaining = before.st_size
            while remaining:
                block = stream.read(min(remaining, 1024 * 1024))
                if not block:
                    return "COPY_FILE_UNAVAILABLE"
                digest.update(block)
                remaining -= len(block)
            for after in (os.fstat(fd), path.lstat()):
                if (not os.path.samestat(before, after) or before.st_size != after.st_size
                        or before.st_ctime_ns != after.st_ctime_ns):
                    return "COPY_FILE_UNAVAILABLE"
    except (OSError, InstallationError, ValueError, RuntimeError):
        return "COPY_FILE_UNAVAILABLE"
    return "MATCH" if digest.hexdigest() == expected else "COPY_HASH_MISMATCH"


def check_local_copies(data, copies, selected):
    allowed = {row["resource"]: row for row in copies
               if row["resource"] == "coolify_db" or row["resource"].startswith("postgres/")
               or row.get("method") == "archive"}
    require(len(dict(selected)) == len(selected) and all(key in allowed for key, _ in selected),
            "COPY_SELECTION_INVALID")
    matched = 0
    for key, path in selected:
        kind, _, name = key.partition("/")
        item = data.get(kind, {})
        if name:
            item = item.get(name, {})
        result = compare_file(path, item.get("copy_id"))
        row = allowed[key]
        row["local_file_check"] = result
        if result == "MATCH":
            matched += 1
        elif row["status"] == "OK":
            row["status"] = result
    return {"selected": len(selected), "matched": matched}


def image_row(name, app, now):
    digest, pulled = app.get("image", ""), app.get("pulled_image", "")
    for value in (digest, pulled):
        require(isinstance(value, str) and (not value or DIGEST.fullmatch(value)))
    date = timestamp(app.get("pulled_at", ""), now)
    require(bool(pulled) == bool(date))
    reason = "IMAGE_MISSING" if not digest else ("OK" if digest == pulled else "IMAGE_UNCHECKED")
    return {"resource": f"image/{name}", "status": reason, "pulled_at": utc(date)}


def response(reason):
    ok = reason == "REHEARSAL_CANDIDATE"
    if reason.startswith("KIT_"):
        action = "CHECK_KIT"
    elif reason in ("MISSING_COPY", "LOCAL_ONLY", "STALE_COPY", "VOLUME_METHOD", "COPY_ID_MISSING",
                    "COPY_SELECTION_INVALID", "COPY_FILE_UNAVAILABLE", "COPY_HASH_MISMATCH"):
        action = "CHECK_COPY"
    elif reason in ("OTHER_COPY_TESTED", "NO_RESTORE"):
        action = "REVIEW_RESTORE"
    elif reason.startswith("IMAGE_"):
        action = "CHECK_IMAGE"
    elif reason == "REVIEW_REQUIRED":
        action = "REVIEW_INPUTS"
    else:
        action = "PLAN_REHEARSAL" if ok else "CHECK_INVENTORY"
    return {
        "schema": "solo-vps.move.v1", "request_ok": ok, "exit_code": 0 if ok else 2,
        "reason_code": reason, "next_action": action, "cutover_ready": False,
    }


def report(data, kit, *, now=None, selected=()):
    now = now or datetime.now(timezone.utc)
    require(type(table(data).get("version")) is int and data["version"] in (1, 2))
    legacy = data["version"] == 1
    field = "ubuntu" if legacy else "system"
    table(data, {"version", field, "coolify", "source_revision", "kit_sha256", "max_age_hours",
                 "review", "app", "restic", "coolify_db", "postgres", "volume"})
    require(isinstance(data.get(field), str) and data[field] in (("24.04", "26.04") if legacy else SYSTEMS)
            and VERSION.fullmatch(data["coolify"]))
    revision = data["source_revision"]
    require(REVISION.fullmatch(revision))
    attestation = data.get("kit_sha256", "")
    require(isinstance(attestation, str) and (not attestation or HASH.fullmatch(attestation)))
    hours = data["max_age_hours"]
    require(type(hours) is int and 1 <= hours <= 8760)
    limit = timedelta(hours=hours)
    review = table(data.get("review", {}), REVIEW)
    require(all(type(v) is bool for v in review.values()))
    missing = [key for key in REVIEW if not review.get(key)]
    apps = table(data["app"])
    require(apps)
    required = {"postgres": set(), "volume": set()}
    images = []
    for name in aliases(list(apps)):
        app = table(apps[name], ("image", "pulled_image", "pulled_at", "postgres", "volumes"))
        required["postgres"].update(aliases(app["postgres"]))
        required["volume"].update(aliases(app["volumes"]))
        images.append(image_row(name, app, now))
    require(len(images) + sum(map(len, required.values())) <= MAX_RESOURCES)
    copies = [copy_row(k, "", data.get(k, {}), now, limit) for k in ("restic", "coolify_db")]
    for kind, expected in required.items():
        entries = table(data.get(kind, {}), expected)
        for name in sorted(expected):
            copies.append(copy_row(kind, name, entries.get(name, {}), now, limit))

    checks = check_local_copies(data, copies, selected) if selected else None
    rows = [inspect_kit(kit, revision, attestation, now), *copies, *images]
    blockers = [r for r in rows if r["status"] != "OK"]
    reason = blockers[0]["status"] if blockers else ("REVIEW_REQUIRED" if missing else "REHEARSAL_CANDIDATE")
    return {
        **response(reason), "checked_at": utc(now), "scope": "OWNER_DECLARED",
        "schema": f"solo-vps.move.v{data['version']}", field: data[field],
        "coolify": data["coolify"], "max_age_hours": hours,
        "resource_count": len(rows), "blocked_count": len(blockers),
        "first_blocker": blockers[0]["resource"] if blockers else None,
        "review_required": missing, "resources": rows,
        **({"file_checks": checks} if checks else {}),
    }


def platform_label(doc):
    return SYSTEMS[doc["system"]] if "system" in doc else "Ubuntu " + doc["ubuntu"]


def rehearsal(data, doc):
    """Derive steps only from a validated inventory and its complete report."""
    if not doc["request_ok"]:
        fixes = [{"action": "RESOLVE", "resource": row["resource"], "reason": row["status"],
                  "instruction": HINTS[row["status"]]}
                 for row in doc["resources"] if row["status"] != "OK"]
        fixes.extend({"action": "REVIEW", "resource": key, "instruction": REVIEW[key]}
                     for key in doc["review_required"])
        return fixes
    steps = []

    def step(action, resource, instruction, **details):
        steps.append(dict(action=action, resource=resource, instruction=instruction, **details))

    versions = f"{platform_label(doc)}, Coolify {doc['coolify']}, Solo VPS {data['source_revision']}"
    step("ISOLATE", "target", language(
         f"Подготовьте отдельную машину с {versions}. Сохраните DNS. Перед восстановлением закройте доступ "
         "к источнику и рабочим сервисам, включая SSH, обработчики выкладки, почту и фоновые задания.",
         f"Prepare a separate target with {versions}. Keep DNS unchanged. Before restoring, block access to the "
         "source and production services, including SSH, deployment hooks, mail and background jobs.",
         f"为 {versions} 准备独立的目标主机。保持 DNS 不变。恢复前，请阻断对源主机和生产服务的访问，"
         "包括 SSH、部署钩子、邮件和后台任务。"))
    step("VERIFY_KIT", "kit", "Verify the independent kit and keys. Keep the age identity off the target.")
    step("STAGE_FILES", "restic", "Restore into isolated staging. Review individual files before use.")
    step("RESTORE_PANEL", "coolify_db", "Recover the panel and its key. Keep application workers stopped.")
    for row in doc["resources"]:
        key = row["resource"]
        if key.startswith("postgres/"):
            step("RESTORE_DATABASE", key, "Use an empty database. Check a known row and its file reference.")
        elif key.startswith("volume/"):
            method = data["volume"][key.split("/")[1]]["method"]
            step("RESTORE_FILES", key, f"Restore by {method} into empty storage. Compare a known file hash.")
    for name, app in data["app"].items():
        dependencies = [f"postgres/{db}" for db in app["postgres"]] + [f"volume/{v}" for v in app["volumes"]]
        step("CHECK_APP", "image/" + name, "Run the exact image in isolation. Check HTTPS and read back data.",
             depends_on=dependencies)
    step("OWNER_REVIEW", "source", "Stop here. Review the write freeze, final copies and rollback before any DNS change.")
    return steps


def brief_report(doc):
    # Project only after checking the entire inventory, including shared dependencies.
    brief = {k: v for k, v in doc.items() if k not in ("resources", "ubuntu", "system", "coolify", "max_age_hours")}
    # Neither the OS field nor the inventory version belongs to the compact contract.
    return dict(brief, schema="solo-vps.move.v1")


def render(doc):
    hint = HINTS[doc["reason_code"]]
    if "resource_count" not in doc:
        return f"BLOCKED  {doc['reason_code']}\n{hint}"
    title = "Rehearsal candidate" if doc["request_ok"] else "Move blocked"
    summary = (f"{title} · {doc['blocked_count']}/{doc['resource_count']} resources blocked"
               f" · {len(doc['review_required'])} owner checks open")
    if checks := doc.get("file_checks"):
        summary += f" · {checks['matched']}/{checks['selected']} selected files match"
    if "resources" not in doc:
        first = doc["first_blocker"] or ", ".join(doc["review_required"]) or "owner inventory"
        return f"{summary}\n{first} · {doc['reason_code']}\n{hint}\nKeep the original VPS."
    lines = [
        summary,
        language(f"Сохраните {platform_label(doc)} и Coolify {doc['coolify']} · возраст копии до {doc['max_age_hours']} ч",
                 f"Keep {platform_label(doc)} and Coolify {doc['coolify']} · copy limit {doc['max_age_hours']} h",
                 f"保留 {platform_label(doc)} 和 Coolify {doc['coolify']} · 备份时限为 {doc['max_age_hours']} 小时"),
        ("Local file hashes do not prove a restore. Inventory and tests are owner-reported." if checks
         else "Inventory and tests are owner-reported. Only the local kit is inspected."),
    ]
    for item in doc["resources"]:
        line = f"{item['resource']:<24} {item['status']}"
        if "integrity" in item:
            line += f" · integrity {item['integrity']} · created {item.get('created_at', 'unknown')}"
        elif "backup_at" in item:
            line += f" · {item['location'] or 'unknown'} · backup {item['backup_at'] or '—'}"
            if item["backup_at"]:
                line += f" ({item['age_hours']} h)"
            line += f" · restored {item['restored_at'] or '—'}"
            if item["restored_at"] and not item["tested_copy"]:
                line += " (different or unidentified copy)"
        else:
            line += f" · pulled {item['pulled_at'] or '—'}"
        if "local_file_check" in item:
            line += f" · file {item['local_file_check']}"
        lines.append(line)
    lines.extend(f"Review  {REVIEW[key]}" for key in doc["review_required"])
    if "steps" in doc:
        lines.append("Isolated rehearsal" if doc["request_ok"] else "Resolve before rehearsing")
        for index, step in enumerate(doc["steps"], 1):
            needs = ", ".join(step.get("depends_on", []))
            suffix = f" Requires {needs}." if needs else ""
            lines.append(f"{index}. {step['resource']} · {step['instruction']}{suffix}")
    lines.append("Next    " + hint)
    lines.append("Cutover is not assessed. Keep the original VPS.")
    return "\n".join(lines)


def prompt(label, accept, hint, *, default=""):
    while True:
        value = input(label + (f" [{default}]" if default else "") + ": ").strip() or default
        if accept(value):
            return value
        print(hint)


def ask_aliases(label):
    while True:
        text = input(label + " (comma-separated aliases, - for none): ").strip()
        if text == "-":
            return []
        try:
            return aliases([part.strip() for part in text.split(",")])
        except InventoryError:
            print("Use unique short aliases or enter - explicitly.")


def collect():
    print("Prepare a move · one VPS · workstation only")
    print("Use public aliases, never keys, credentials, URLs or actual private identifiers.")
    release = prompt(language("Версия ОС источника", "Source OS version", "源主机系统版本"),
                     lambda s: s in ("24.04", "26.04", "13"),
                     language("Введите 13 для Debian или 24.04 либо 26.04 для Ubuntu.",
                              "Enter 13 for Debian, or 24.04 or 26.04 for Ubuntu.",
                              "Debian 请输入 13，Ubuntu 请输入 24.04 或 26.04。"))
    coolify = prompt("Source Coolify", VERSION.fullmatch, "Enter the installed version, e.g. 4.7.10.")
    revision = prompt("Solo VPS revision in the kit", REVISION.fullmatch,
                      "Enter a release tag (vX.Y.Z) or the full lowercase Git commit.")
    hours = prompt("Oldest acceptable copy in hours",
                   lambda s: bool(re.fullmatch("[0-9]{1,4}", s)) and 1 <= int(s) <= 8760,
                   "Enter an integer from 1 to 8760.", default="24")
    lines = [
        "# Private move inventory. Keep it off the VPS. No credentials or private identifiers.",
        "# Fill only verified facts. Leave unknown values empty. Use UTC, e.g. 2026-01-01T12:00:00Z.",
        *(["version = 2", 'system = "debian-13-amd64"'] if release == "13"
          else ["version = 1", f'ubuntu = "{release}"']), f'coolify = "{coolify}"',
        f'source_revision = "{revision}"', f'max_age_hours = {int(hours)}',
        "# SHA-256 of the independently checked off-VPS kit (64 lowercase hex characters).",
        'kit_sha256 = ""', "", "[review]",
    ]
    for key, explanation in REVIEW.items():
        lines.append(f"{key} = false  # {explanation}")
    apps, dbs, volumes = set(), set(), set()
    print("Aliases start with a lowercase letter, then lowercase letters, digits, _ or - (32 max).")
    while True:
        name = prompt("Application alias", lambda s: ALIAS.fullmatch(s) and s not in apps,
                      "Enter a new short alias, e.g. blog.")
        databases = ask_aliases("PostgreSQL databases")
        files = ask_aliases("Persistent volumes and bind mounts")
        apps.add(name)
        dbs.update(databases)
        volumes.update(files)
        require(len(apps) + len(dbs) + len(volumes) <= MAX_RESOURCES)
        lines.extend([
            "", f"[app.{name}]", f"postgres = {json.dumps(databases)}", f"volumes = {json.dumps(files)}",
            "# Expected and independently pulled sha256: digests, plus the pull time.",
            'image = ""', 'pulled_image = ""', 'pulled_at = ""',
        ])
        if prompt("Add another application? (y/n)", lambda s: s in ("y", "n"),
                  "Enter y or n.", default="n") == "n":
            break
    lines += [
        "", "# Record each independent copy and the last successful isolated restore.",
        "# location = vps, workstation, object_storage or external.",
        "# backup_at = original snapshot or dump time, regardless of later transfers.",
        "# copy_id and restored_id = listed and tested SHA-256 or full snapshot ID (64 lowercase hex).",
        "# restored_at = time you verified the restore.",
    ]
    for section in ["restic", "coolify_db", *("postgres." + k for k in sorted(dbs)),
                    *("volume." + k for k in sorted(volumes))]:
        lines.extend(["", f"[{section}]"])
        if section.startswith("volume."):
            lines.append('method = ""  # archive, snapshot or file_copy')
        lines += ['location = ""', 'backup_at = ""', 'copy_id = ""', 'restored_id = ""', 'restored_at = ""']
    return "\n".join(lines) + "\n"


def create_inventory(path):
    require(not path.exists(), "INVENTORY_EXISTS")
    text = collect()
    require(len(text.encode()) <= MAX_SIZE)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    owned_path(path, missing=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, path)
        except FileExistsError:
            raise InventoryError("INVENTORY_EXISTS") from None
    print("Created private inventory:", ascii(str(path)))
    print("Fill in the verified evidence, then run solo-vps move with the same inventory.")
    print("Empty fields block the rehearsal. No data was moved.")


def read_inventory(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise InventoryError("INVENTORY_MISSING") from None
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(fd)
        require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_uid == os.geteuid()
                and not meta.st_mode & 0o077, "PRIVATE_FILE_REQUIRED")
        data = stream.read(MAX_SIZE + 1)
    require(len(data) <= MAX_SIZE)
    return tomllib.loads(data.decode("utf-8"))


def move_command(root, args):
    try:
        if args.init:
            require(not args.json and not args.issue and not args.brief and not args.kit
                    and not args.check_copy and sys.stdin.isatty() and sys.stdout.isatty(),
                    "INIT_INTERACTIVE")
        path = args.inventory or Path(settings(None)[1]["config"]).with_name("move.toml")
        path = owned_path(path, missing=True)
        require(not path.is_relative_to(root.resolve()), "PRIVATE_FILE_REQUIRED")
        for parent in path.parents:
            checkout = (parent / "bin/solo-vps").is_file() and (parent / "scripts/solo_vps_cli.py").is_file()
            require(not checkout and not (parent / ".git").exists(), "PRIVATE_FILE_REQUIRED")
        if args.init:
            create_inventory(path)
            return 0
        data = read_inventory(path)
        kit = args.kit or Path.home() / "solo-vps-recovery-kit.tar.gz"
        doc = report(data, kit.expanduser(), selected=args.check_copy)
        if getattr(args, "plan", False):
            doc["steps"] = rehearsal(data, doc)
        if args.brief:
            doc = brief_report(doc)
    except (KeyboardInterrupt, EOFError):
        if not args.init:
            raise
        doc = response("INIT_CANCELLED")
    except InventoryError as error:
        doc = response(error.reason)
    except (InstallationError, OSError):
        doc = response("PRIVATE_FILE_REQUIRED")
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError, RuntimeError):
        # Never include a path, user value, parser diagnostic or archive detail in the response.
        doc = response("INVENTORY_INVALID")
    print(query_output(doc, issue=args.issue) if args.json or args.issue else render(doc))
    return doc["exit_code"]
