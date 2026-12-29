#!/usr/bin/python3 -IB
"""Internal SSH entry point for the workstation installer. Never accepts credentials."""
from __future__ import annotations

import hashlib
import json
import platform
import secrets
import subprocess
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import operator_setup as wizard
from scripts import coolify_proxy_policy as proxy
from scripts.coolify_proxy_upgrade import replace_image
from scripts.operator_versions import OBSERVED_PROXIES
from scripts.setup_host import SetupHost, new_admin, public_key, require, usable_addresses, valid_domain


def check_platform():
    docker = "/usr/bin/docker"
    names = set(proxy.run([docker, "ps", "-a", "--format", "{{.Names}}"]).splitlines())
    require({"coolify", "coolify-db", "coolify-redis"} <= names <= {
        "coolify", "coolify-db", "coolify-redis", "coolify-proxy", "coolify-sentinel",
        "coolify-proxy-error-pages",
    }, "OTHER_WORKLOADS")


def restart_proxy(admin, *, check_only=False):
    """One native reconciliation on an empty host, never a proxy upgrade."""
    docker = "/usr/bin/docker"
    check_platform()
    before = proxy.proxy_state(docker)
    require(before and before["State"]["Running"] and proxy.safe_publications(before), "PROXY")
    payload = {"mode": "check", "admin_user": admin}
    saved = proxy.native(docker, payload)["configuration"]
    require(not proxy.policy_configuration(saved)[1], "PROXY")
    model = json.loads(proxy.run([docker, "compose", "--project-directory", "/data/coolify/proxy",
                                  "-f", "-", "config", "--format", "json"], saved))
    require(set(model["services"]) == {"traefik"}, "PROXY")
    image = model["services"]["traefik"]["image"]
    # Native StartProxy pulls. Even a previously matching floating tag could
    # now point to different bytes. Bind the already running image by digest.
    matches = [(version, ids[0]) for version, ids in OBSERVED_PROXIES.items() if before["Image"] in ids]
    require(len(matches) == 1, "IMAGE")
    version, digest = matches[0]
    tag = "traefik:v" + version
    pinned = tag + "@" + digest
    require(image in {"traefik:v3.8", tag, pinned} and image == before["Config"]["Image"] and
            proxy.run([docker, "image", "inspect", "--format", "{{.Id}}", image]).strip() == before["Image"],
            "IMAGE")
    networks = set(before["NetworkSettings"]["Networks"])
    require(networks <= {v.get("name", k) for k, v in model.get("networks", {}).items()}, "NETWORK")
    updated = replace_image(saved, pinned)
    if check_only:
        return
    check_platform()
    proxy.native(docker, {**payload, "mode": "setup-restart", "restart": True,
                          "configuration": updated,
                          "original_sha256": hashlib.sha256(saved.encode()).hexdigest()})
    for _ in range(30):
        after = proxy.proxy_state(docker)
        if after and after["State"].get("Health", {}).get("Status") == "healthy":
            require(after["Image"] == before["Image"] and after["Config"]["Image"] == pinned
                    and proxy.native(docker, payload)["configuration"] == updated
                    and proxy.safe_publications(after) and networks <= set(after["NetworkSettings"]["Networks"]),
                    "PROXY")
            return "PROXY_READY"
        time.sleep(2)
    raise ValueError("PROXY")


def step(host, request):
    require(isinstance(request, dict) and set(request) == {
        "stage", "commit", "host", "admin", "domain", "public_key", "recovery", "login_proved",
    }, "INPUT")
    require(platform.machine() == "x86_64", "UNSUPPORTED_HOST")
    identity, state = host.inspect()
    require(identity.get("ubuntu") in ("24.04", "26.04") and identity["machine"] and identity["coolify"] == "4.7.10",
            "UNSUPPORTED_HOST")
    require(identity["commit"] and identity["commit"] == request["commit"], "SOURCE_CHANGED")
    key, fingerprint = public_key(request["public_key"])
    admin, address, domain = request["admin"], request["host"], request["domain"]
    require(request["recovery"] is True and valid_domain(domain) and address in usable_addresses(), "INPUT")
    binding = dict(identity=identity, host=address, admin=admin, domain=domain, fingerprint=fingerprint)
    stage = request["stage"]
    if stage == "prepare":
        require(host.caller == "root" and state is None and new_admin(admin), "EXISTING_STATE")
        session = dict(binding, installation_id=secrets.token_hex(16))
        # Validate the full persistent config before reserving the first write.
        host.config(session, key)
        host.run(session, "setup", key)
        host.run(session, "apply")
        return "APPLIED"
    require(state is not None, "STATE_CHANGED")
    session = state["session"]
    require(all(session.get(k) == v for k, v in binding.items()), "STATE_CHANGED")
    completed = state["completed"]
    if stage == "secure":
        require(host.caller == "root" and completed == "apply" and request["login_proved"] is True,
                "ACCESS_PROOF_REQUIRED")
        host.run(session, "secure")
        return "SECURED"
    require(host.caller == admin, "WRONG_ACCOUNT")
    if stage == "platform":
        require(completed == "secure" and request["login_proved"] is True, "ACCESS_PROOF_REQUIRED")
        host.verify(session, "verify-ssh")
        host.run(session, "platform")
        return "PLATFORM_READY"
    require(completed == "platform", "STATE_CHANGED")
    check_platform()
    if stage == "inspect":
        require((state.get("verification") or {}).get("reason_code") != "OK", "ALREADY_VERIFIED")
        return "PLATFORM_READY"
    if stage == "proxy":
        restart_proxy(admin, check_only=True)
        with host.guard.dashboard_change(state) as unit:
            with host.log() as log:
                subprocess.run([
                    "/usr/bin/systemd-run", "--quiet", "--pipe", "--wait", "--collect",
                    "--property=Type=exec", "--property=ExitType=cgroup", "--property=KillMode=control-group",
                    "--unit=" + unit, "--working-directory=" + str(ROOT),
                    "/usr/bin/python3", "-IB", str(ROOT / "scripts/setup_agent.py"), "--first-proxy",
                ], check=True, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"})
        return "PROXY_READY"
    require(stage == "verify", "INPUT")
    host.verify(session, "verify-ssh")
    wizard.verify_dashboard(host, session)
    return "DASHBOARD_READY"


def main():
    try:
        host = SetupHost(ROOT, wizard.FirstInstall())
        with redirect_stdout(sys.stderr):
            if sys.argv[1:] == ["--first-proxy"]:
                session = host.guard.proxy_session()
                require(host.identity() == session["identity"], "SOURCE_CHANGED")
                host.confirm(session, "platform")
                status = restart_proxy(session["admin"])
            else:
                status = step(host, json.loads(sys.stdin.buffer.read(8193)))
    except Exception:
        # The public controller has the stage name. Preserve any pending writer.
        print("CHECK_SETUP_STATE")
        return 2
    print(status)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
