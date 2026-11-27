#!/usr/bin/python3
"""Fail-closed read-only interlock for mutation entrypoints."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat

DEFAULT_PATH = "/var/lib/solo-vps/operation-guard/reservation.json"
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def read_state(path: str = DEFAULT_PATH, *, owner_uid: int = 0):
    """Read a sanitized state enum; never return protected reservation identity."""
    target = Path(path)
    try:
        directory = target.parent.lstat()
    except FileNotFoundError:
        return {"state": "empty"}
    except OSError:
        return {"state": "unknown"}
    if (
        not stat.S_ISDIR(directory.st_mode)
        or directory.st_uid != owner_uid
        or stat.S_IMODE(directory.st_mode) != 0o700
    ):
        return {"state": "unknown"}
    try:
        fd = os.open(
            target, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        )
    except FileNotFoundError:
        return {"state": "empty"}
    except OSError:
        return {"state": "unknown"}
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != owner_uid
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_nlink != 1
        ):
            return {"state": "unknown"}
        chunks = []
        size = 0
        while size <= 65536:
            chunk = os.read(fd, min(4096, 65537 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
        if size > 65536:
            return {"state": "unknown"}
    finally:
        os.close(fd)
    try:
        record = json.loads(b"".join(chunks))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"state": "unknown"}
    keys = {"schema_version", "state", "installation_id", "operation_id", "scope_id", "generation"}
    if (
        not isinstance(record, dict)
        or set(record) != keys
        or type(record["schema_version"]) is not int
        or record["schema_version"] != 1
        or record["state"] not in ("active", "released")
        or type(record["generation"]) is not int
        or record["generation"] < 1
    ):
        return {"state": "unknown"}
    for key in ("installation_id", "operation_id", "scope_id"):
        value = record[key]
        if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
            return {"state": "unknown"}
    return {"state": record["state"]}


def inspect(path: str = DEFAULT_PATH, *, owner_uid: int = 0):
    """Mutation gate: block on active or unknown state, even for claimed owners."""
    result = read_state(path, owner_uid=owner_uid)
    if result["state"] in {"active", "unknown"}:
        raise ValueError("target operation reservation is active or cannot be verified")
    return result


def main():
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(
        argument_spec={
            "mode": {"type": "str", "choices": ["gate", "observe"], "default": "gate"},
        },
        supports_check_mode=True,
    )
    if module.params["mode"] == "observe":
        result = read_state()
    else:
        try:
            result = inspect()
        except ValueError as exc:
            module.fail_json(msg=str(exc), changed=False)
    module.exit_json(changed=False, **result)


if __name__ == "__main__":
    main()
