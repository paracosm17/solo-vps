"""Select a compatible staged checkout for the ordinary administrator CLI."""
import os
from pathlib import Path
import re

from scripts import operator_installation as registration, operator_release as releases
from scripts.existing_common import digest, encode, lock, require, same_directory

# This selector is deliberately narrower than the release inspector.
TAG = re.compile(r"v(?:1\.[2-9]\.0|2\.0\.0|2\.1\.[01]|2\.[23]\.0|2\.4\.[01])")
CHECKS = {"managed_marker", "coolify_container", "traefik_container", "target_operation_guard"}


def inputs(record):
    values = [registration.owned_path(Path(record[name])).read_bytes() for name in ("config", "inventory")]
    target = registration.target_bytes(*values, ssh_host_pin=record["ssh_host_pin"])
    require(target.binding == record["target_binding"], "TARGET_CHANGED")
    return [digest(v) for v in values]


def observed(directory, record):
    from scripts.solo_vps_cli import status
    info = status(directory, record)
    checks = info["checks"]
    require(info["reason_code"] == "OK" and info["freshness"] == "FRESH"
            and info["source"] == {"tag": record["release"]["tag"],
                                   "commit": record["release"]["commit"], "verified": True}
            and not info["pending_host"] and not info["pending_phase"] and info["reservation"] == "empty"
            and not info["drift"] and not checks["failed"] and set(checks["skipped"]) <= {"audit"}
            and set(checks["passed"]) == CHECKS, "CHECK_REGISTERED_HOST")
    return dict(coolify=info["coolify"]["observed"], traefik=info["traefik"]["observed"],
                channel=info.get("channel", "reviewed"), skipped=checks["skipped"])


def active(directory):
    record = registration.load(directory)
    old = record["release"]
    require(TAG.fullmatch(old["tag"]) and record["registration_reported"]
            and record.get("ssh_host_pin") and directory.parent.name == "state", "ORDINARY_PINNED_REGISTRATION")
    require(not registration._has_pending_operation(directory, record), "OPERATION_ACTIVE")
    releases.registered_manifest(registration.owned_path(Path(record["source"]), directory=True), old)
    return record


def choose(args, directory, record):
    previous = record["release"]
    current = Path(record["source"])
    require(TAG.fullmatch(args.tag or "") and args.checkout, "SELECT_RELEASE")
    dest = registration.owned_path(args.checkout, directory=True)
    require(dest.parent == current.parent and not directory.is_relative_to(dest)
            and not any(Path(record[k]).is_relative_to(dest)
                        for k in ("inventory", "config", "playbook", "collections")), "SIBLING_REQUIRED")
    target = releases.verify_release(dest, args.tag)
    require(all(target[k] == previous[k] for k in ("repository", "manifest_sha256", "fingerprint", "coolify_version")),
            "HOST_MIGRATION_REQUIRED")
    require((current == dest) == (previous["commit"] == target["commit"])
            == (previous["tag"] == target["tag"]), "SOURCE_ALIAS")
    return dict(record, release=target, source=str(dest))


def select(args):
    require(os.geteuid() != 0, "ADMIN_REQUIRED")
    directory, _ = registration.settings(args)
    registration.owned_path(directory, directory=True)
    # Same flock inode as registration.installation_lock, non-blocking here.
    with lock(directory) as fd:
        record = active(directory)
        config = inputs(record)
        old = record["release"]
        result = dict(component="solo", installed=old["tag"], installed_commit=old["commit"],
                      changes=0, live_probe=True, scope="REGISTERED_SOURCE")
        if args.action == "status":
            status = observed(directory, record)
            same_directory(directory, fd)
            require(active(directory) == record and inputs(record) == config, "STATE_CHANGED")
            return dict(result, reason_code="SOURCE_OK", observed=status)
        updated = choose(args, directory, record)
        next_release = updated["release"]
        observed_old = observed(directory, record)
        require(observed(directory, updated) == observed_old, "CHECK_STAGED_HOST")
        plan = digest(encode(["source.v1", record, config, updated, observed_old]))
        releases.verify_checkout(Path(updated["source"]), next_release["commit"])
        same_directory(directory, fd)
        require(inputs(record) == config and active(directory) == record, "STATE_CHANGED")
        changed = record != updated
        result.update(target=next_release["tag"], target_commit=next_release["commit"],
                      observed=observed_old, plan_id=plan, changes=int(changed))
        if args.action == "plan":
            return dict(result, reason_code="SELECT_SOURCE" if changed else "NO_OP")
        require(args.action == "apply" and args.approve_plan == plan, "PLAN_CHANGED")
        if not changed:
            return dict(result, reason_code="NO_OP")
        same_directory(directory, fd)
        try:
            registration.save(directory, updated)
            same_directory(directory, fd)
            require(registration.load(directory) == updated, "CHECK_SELECTION")
        except (OSError, ValueError):
            return dict(result, reason_code="CHECK_SELECTION", exit_code=2, next_action="READ_REGISTERED_SOURCE")
        try:
            require(inputs(updated) == config and observed(directory, updated) == observed_old, "CHECK_SELECTION")
        except (OSError, KeyError, TypeError, ValueError):
            return dict(result, installed=next_release["tag"], installed_commit=next_release["commit"],
                        reason_code="SELECTED_RECHECK", exit_code=2, next_action="CHECK_REGISTERED_HOST")
        return dict(result, reason_code="SOURCE_SELECTED", installed=next_release["tag"],
                    installed_commit=next_release["commit"], previous=old["tag"])
