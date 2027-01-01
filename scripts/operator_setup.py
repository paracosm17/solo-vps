"""Guided initial setup. The JSON and check paths never prompt or dispatch a stage."""

from __future__ import annotations

import getpass
from pathlib import Path
import secrets
import subprocess
import sys

import yaml

from scripts.configure_human_admin_key import HumanKeyError
from scripts.operator_queries import query_output
from scripts.operator_release import ReleaseError
from scripts.setup_host import (
    LOG, SetupHost, Stop, check_dashboard, new_admin, public_key, require, usable_addresses, valid_domain,
)

# The controller may already have a separate ansible-core Python package.
# Import the same target utilities by their local names without shadowing it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ansible/module_utils"))
try:
    import solo_vps_setup as setup_guard
    from solo_vps_guard import GuardError
    from solo_vps_setup import CHECKS, FirstInstall, PendingInstall
finally:
    sys.path.pop(0)


CONTINUE = "sudo -n /root/solo-vps/bin/solo-vps setup"
START = "/root/solo-vps/bin/solo-vps setup"
HINTS = {
    "FULL_SOURCE": "Run /root/solo-vps/bin/solo-vps setup from the reviewed full source on the VPS.",
    "ROOT_REQUIRED": "Start in the original root session on a fresh VPS.",
    "UNSUPPORTED_HOST": ("Нужна Ubuntu 26.04 или 24.04 LTS (amd64, arm64) либо Debian 13 (amd64). "
                         "Use Ubuntu 26.04 or 24.04 LTS (amd64, arm64) or Debian 13 (amd64). "
                         "请使用 Ubuntu 26.04 或 24.04 LTS（amd64、arm64）或 Debian 13（amd64）。"),
    "PREREQUISITES": "Check systemd, cgroup v2, make and sudo on the VPS.",
    "FAILED_HOST_UNITS": ("Выполните systemctl --failed и устраните причину сбоя до установки. "
                          "Run systemctl --failed and resolve the failure before installation. "
                          "请运行 systemctl --failed，排除故障后再安装。"),
    "CHECK_LOGROTATE": ("Проверьте правила ротации журналов до установки. "
                        "Check log rotation rules before installation. "
                        "安装前请检查日志轮转规则。"
                        " /usr/sbin/logrotate --debug --state /dev/null /etc/logrotate.conf"),
    "CAPACITY": "Use at least 2 vCPU and 2 GiB RAM.",
    "DISK": "Provide at least 30 GiB free on /.",
    "ADDRESS": "Use a VPS with a public IPv4 address directly assigned to a local interface.",
    "EXISTING_PLATFORM": "Coolify data exists. Inspect it first. For an existing release use register or status.",
    "EXISTING_STATE": "Existing host or controller data. Review it and use the manual guide or status.",
    "SOURCE_CHANGED": "Review the exact original source and the administrator copy before continuing.",
    "STATE_CHANGED": "Review the saved host identity, config, inventory and installation markers.",
    "WRONG_ACCOUNT": "Continue using the configured administrator after SSH hardening.",
    "PUBLIC_KEY": "Use the workstation Ed25519 .pub line. Keep the private key on the workstation.",
    "INTERACTIVE_REQUIRED": "Run interactively over SSH. Use setup --json for a read-only preflight.",
    "REVIEW_OPERATION": "Inspect the original operation and its log. Do not clear the guard or replay a write.",
    "DNS_PENDING": "Check the single unproxied dashboard A record. Wait for DNS and rerun the admin command.",
    "HTTPS_PENDING": "Check the dashboard URL and certificate. Wait for HTTPS and rerun the admin command.",
    "CHECK_VERIFY_SSH": "Keep the current session open. Check administrator access and SSH policy.",
    "CHECK_VERIFY_COOLIFY": "Check the dashboard, pinned runtime and Sentinel URL and sync. Retry verification.",
    "CHECK_VERIFY": "Review host verification. Correct the failing check before trying again.",
    "CHECK_AUDIT": "Review the failed audit before using the server.",
    "PAUSED": "Run the same command again when ready.",
    "CONTROLLER_IO": "Review file permissions, free space and the installation state.",
}


def ssh_tunnel(session):
    return ("ssh -o ControlPath=none -o PreferredAuthentications=publickey -o ExitOnForwardFailure=yes "
            "-L 127.0.0.1:18000:127.0.0.1:8000 "
            "-L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "
            f"{session['admin']}@{session['host']}")


def next_step(host, state):
    if not state:
        return "COLLECT_INPUTS"
    if state["completed"] == "setup":
        return "CONFIRM_BASELINE"
    if state["completed"] == "apply":
        return "PROVE_WORKSTATION_LOGIN"
    if state["verification"]:
        return "OPEN_DASHBOARD" if state["verification"]["reason_code"] == "OK" else "RETRY_VERIFICATION"
    if host.caller != state["session"]["admin"]:
        return "RECONNECT_AS_ADMIN"
    return "CONFIRM_BROWSER_READY" if state["completed"] == "secure" else "VERIFY_DASHBOARD"


def confirm(message, word):
    require(input(f"{message}\nType {word} to continue, or Enter to pause > ").strip() == word, "PAUSED")


def question(label, accept, default=""):
    while True:
        answer = input(f"{label}" + (f" [{default}]" if default else "") + " > ").strip() or default
        if accept(answer):
            return answer
        print("Check this value and try again.")


def collect(identity):
    addresses = usable_addresses()
    require(addresses, "ADDRESS")
    print("Local IPv4  " + ", ".join(addresses))
    host = question("Public VPS IPv4", addresses.__contains__, addresses[0] if len(addresses) == 1 else "")
    admin = question("New administrator name", new_admin, "ops" if new_admin("ops") else "")
    domain = question("Dashboard DNS name without https://", valid_domain)
    print(f"Set DNS now   A  {domain}  →  {host}   (DNS only)")
    print("On your workstation, copy the one PUBLIC line from ~/.ssh/id_ed25519.pub.")
    print("Linux/WSL   cat ~/.ssh/id_ed25519.pub")
    print("PowerShell  Get-Content $HOME/.ssh/id_ed25519.pub")
    while True:
        try:
            key, fingerprint = public_key(getpass.getpass("Paste the public line (hidden) > "))
            break
        except Stop:
            print(HINTS["PUBLIC_KEY"])
    session = dict(identity=identity, installation_id=secrets.token_hex(16), host=host,
                   admin=admin, domain=domain, fingerprint=fingerprint)
    return session, key


def system_name(identity):
    system = setup_guard.recorded_system(identity)
    require(system is not None, "UNSUPPORTED_HOST")
    return f"Ubuntu {system['ubuntu']}" if "ubuntu" in system else "Debian 13"


def plan(session):
    identity = session["identity"]
    print(f"\n{system_name(identity)} · {session['host']} · solo-vps-01 · UTC")
    print("Source      " + (identity["commit"] or "archive SHA256 " + identity["source"]))
    print(f"Admin       {session['admin']} · {session['fingerprint']}")
    print(f"Dashboard   https://{session['domain']} · Coolify {identity['coolify']}")
    print("First       Controller tools, admin, firewall, security updates, Docker and host checks.")
    print("Later       SSH hardening and Coolify each require a separate confirmation.")
    print("Keep this session open. Check the key fingerprint and reserve an exclusive setup window.")


def reconnect(session):
    print("\nSSH policy verified. Open a NEW terminal on your workstation.")
    print(ssh_tunnel(session))
    print("In that new VPS session run")
    print(CONTINUE)


def verify_dashboard(host, session):
    _, before = host.inspect()
    require(before and before["session"] == session and before["completed"] == "platform", "STATE_CHANGED")
    print("\n[5/5] Checking DNS, TLS and the dashboard health endpoint…", flush=True)
    try:
        check_dashboard(session["domain"], session["host"])
        for target in ("verify-coolify", "verify", "audit"):
            print("Checking  " + target, flush=True)
            host.verify(session, target)
    except Stop as exc:
        if str(exc) in CHECKS:
            host.guard.verified(before, str(exc))
        raise
    require(host.inspect()[1] == before, "STATE_CHANGED")
    host.guard.verified(before, "OK")


def guided(host, identity, state):
    stage = state["completed"] if state else None
    if stage in (None, "setup"):
        require(host.caller == "root", "ROOT_REQUIRED")
        session, key = (state["session"], None) if state else collect(identity)
        plan(session)
        confirm("Is this the intended fresh VPS with provider recovery available?", "INSTALL")
        if stage is None:
            print("\n[1/5] Preparing the controller and saving your settings…", flush=True)
            host.run(session, "setup", key)
        print("[2/5] Configuring and checking the host. Keep this SSH session open…", flush=True)
        host.run(session, "apply")
        stage = "apply"
    else:
        session = state["session"]
    if stage == "apply":
        require(host.caller == "root", "ROOT_REQUIRED")
        print("\n[3/5] Test a fresh key login from a second workstation terminal.")
        print(f"ssh -o ControlPath=none -o PreferredAuthentications=publickey {session['admin']}@{session['host']}")
        print("In that session run   sudo -n id -u   and keep it open.")
        print("Continue only if it printed 0. Direct root and password SSH login will be disabled.")
        confirm("Can you open the provider recovery console?", "RECOVERY")
        confirm("Did your workstation key login and passwordless sudo succeed?", "SECURE")
        print("Applying SSH policy and verifying a new connection…", flush=True)
        host.run(session, "secure")
        reconnect(session)
        return 0
    if host.caller != session["admin"]:
        reconnect(session)
        return 0
    print("\n[4/5] Verifying administrator access…", flush=True)
    try:
        host.verify(session, "verify-ssh")
    except Stop as exc:
        if stage == "platform" and str(exc) == "CHECK_VERIFY_SSH":
            host.guard.verified(state, str(exc))
        raise
    if stage == "secure":
        print("Keep the SSH tunnel open. Be ready to register the first owner immediately.")
        print("If you joined without forwarding, reconnect from your workstation with")
        print(ssh_tunnel(session))
        confirm(f"Using a fresh workstation login after hardening, ready for Coolify {identity['coolify']}?",
                "COOLIFY")
        print("Installing Coolify and checking its private endpoint…", flush=True)
        host.run(session, "platform")
    url = "https://" + session["domain"]
    print("\nOpen http://127.0.0.1:18000 using the SSH tunnel.")
    print("1  Create the first owner in the browser now. Choose Skip Setup.")
    print("   Check Servers → solo-vps-01 is reachable and the proxy is running.")
    print("   If registration expired, keep the panel private and consult the setup guide.")
    print(f"2  DNS only  A  {session['domain']}  →  {session['host']}")
    print(f"   Settings → Configuration → General → URL  {url}")
    print("   Save and sign in at that HTTPS address. Leave the server SSH address unchanged.")
    print(f"3  Servers → solo-vps-01 → Sentinel → Configuration → Coolify URL  {url}")
    print("   Keep debug off. Save, enable and sync. Wait for Sentinel In Sync.")
    confirm("Have you signed in over HTTPS and finished Sentinel setup?", "VERIFY")
    verify_dashboard(host, session)
    print(f"\nDashboard ready   {url}")
    print("Verified          Admin SSH · Docker · HTTPS · Coolify · Sentinel · host audit")
    print(f"Audit details     {LOG} (check warnings and evidence limits)")
    print("Off-site backup   Not configured or tested by this wizard")
    print("Next              Open Coolify → New Resource. You can close the SSH tunnel.")
    return 0


def setup_command(root, args):
    read = args.json or args.issue or args.check
    pending = None
    host = SetupHost(root, FirstInstall())
    try:
        identity, state = host.inspect()
        if not read:
            require(sys.stdin.isatty() and sys.stdout.isatty(), "INTERACTIVE_REQUIRED")
            print("Solo VPS  /  Guided setup")
            return guided(host, identity, state)
        reason = "OK"
    except (KeyboardInterrupt, EOFError):
        reason = "PAUSED"
    except Stop as exc:
        reason = str(exc)
    except (GuardError, subprocess.CalledProcessError):
        reason = "REVIEW_OPERATION"
    except ReleaseError:
        reason = "SOURCE_CHANGED"
    except OSError:
        reason = "CONTROLLER_IO"
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, yaml.YAMLError, HumanKeyError):
        reason = "STATE_CHANGED"
    if reason == "REVIEW_OPERATION" or (not read and reason in {
        "PAUSED", "CONTROLLER_IO", "SOURCE_CHANGED", "STATE_CHANGED", "PUBLIC_KEY", "EXISTING_PLATFORM",
    }):
        try:
            host.guard.inspect()
        except PendingInstall as exc:
            reason, pending = "REVIEW_OPERATION", exc
        except (GuardError, OSError):
            reason = "REVIEW_OPERATION"
    ok = reason == "OK"
    code = 0 if ok else 2
    if args.json or args.issue:
        print(query_output(dict(
            schema="solo-vps.setup.v1", request_ok=ok, exit_code=code, reason_code=reason,
            next_action=next_step(host, state) if ok else reason,
            completed=state["completed"] if ok and state else (pending.completed if pending else None),
            pending_phase=pending.stage if pending else None,
            last_verification=state["verification"] if ok and state else None,
            read_only=True,
        ), issue=args.issue))
    elif ok:
        print(f"{system_name(identity)} · Coolify {identity['coolify']} · Next  {next_step(host, state)}")
        if state and state["verification"]:
            last = state["verification"]
            print(f"Last verification  {last['checked_at']} · {last['reason_code']}")
    else:
        print(f"\n{reason}  {HINTS[reason]}", file=sys.stderr)
        if pending:
            print(f"Unconfirmed stage  {pending.stage} · service activity unknown", file=sys.stderr)
            print(f"Inspect on VPS     systemctl status {pending.unit} --no-pager", file=sys.stderr)
        if reason.startswith("CHECK_") or reason == "REVIEW_OPERATION":
            print(f"Private log on the VPS, if available  {LOG}", file=sys.stderr)
        if not read and reason in {"PAUSED", "DNS_PENDING", "HTTPS_PENDING"}:
            print(CONTINUE if host.caller != "root" else START, file=sys.stderr)
    return code
