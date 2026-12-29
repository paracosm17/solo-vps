"""Exercise the real workstation entry point on a single serial-pinned KVM guest."""
import argparse
from contextlib import contextmanager, redirect_stdout
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts import solo_lab as lab
from scripts import prove_disposable_clean_target as proof
from scripts.solo_lab_browser import browser_trust, private_lookup
from scripts.solo_lab_platform import Guest, PANEL

sys.path.insert(0, str(ROOT / "skills/solo-vps-setup/scripts"))
import install
import onboarding
import owner_config
import transport

need = lab.require
UPSTREAM = "https://github.com/smisla-net/solo-vps.git"


def revision():
    sha = lab.output("git", "rev-parse", "HEAD", cwd=ROOT)
    need(re.fullmatch("[0-9a-f]{40}", sha) and not lab.output(
        "git", "status", "--porcelain", "--ignored", cwd=ROOT), "Clean, committed lab source required")
    return sha


def pack(sha):
    """Send one commit, without Git configuration, hooks, credentials or history."""
    with tempfile.TemporaryDirectory() as tmp:
        def git(*args):
            return lab.output("git", *args, cwd=tmp)
        git("init", "--template=", "-q")
        git("fetch", "--quiet", "--no-tags", "--depth=1", ROOT.as_uri(), sha)
        need(git("rev-parse", "FETCH_HEAD") == sha and git("rev-list", "--count", sha) == "1", "Wrong source")
        return subprocess.check_output(["tar", "-cf", "-", "shallow", "objects/pack"], cwd=Path(tmp) / ".git")


class PrivateGuest(ipaddress.IPv4Address):
    @property
    def is_global(self):
        return str(self) == lab.GUEST


def adapter(command, sha):
    """Only the unpublished tag and final address check differ in this private lab."""
    expect = (f"git -c http.followRedirects=false clone -q --no-checkout --single-branch "
              f"--depth 1 --branch lab-{sha} {UPSTREAM} /root/solo-vps")
    final = "bin/solo-vps setup --check --json >/dev/null"
    need(command.count(expect) == 1 and command.endswith(final), "Unrecognized checkout flow")
    local = f"""git init -q --template= /root/solo-vps
tar --no-same-owner -C /root/solo-vps/.git -xf -
git -C /root/solo-vps remote add origin {UPSTREAM}
git -C /root/solo-vps tag lab-{sha} {sha}"""
    check = """rc=0
reply=$(bin/solo-vps setup --check --json) || rc=$?
test "$rc" = 2
printf '%s' "$reply" | python3 -IB -c 'import json,sys; assert json.load(sys.stdin)["reason_code"] == "ADDRESS"'
install -d -m 0700 /opt/solo-lab /opt/solo-lab/tests
install -m 0600 tests/lab_guided.py tests/lab_guest.py /opt/solo-lab/tests/"""
    # APT may otherwise consume standard input before tar sees the pack.
    lines = command.removesuffix(final).replace(expect, local).splitlines()
    return "\n".join(s + " </dev/null" if s.startswith("apt-get ") else s for s in lines) + "\n" + check


def exercise(guest):
    sha = revision()
    args = argparse.Namespace(target=lab.GUEST, target_id=guest.token, bootstrap_user="root", admin_user="ops",
                              bootstrap_identity=guest.initial)
    facts = proof.remote_clean_preflight(args, guest.hosts)
    need(facts["OS_VERSION"] == guest.version and facts["ARCH"] == "x86_64", "Guest mismatch")
    guest.stamp(initial=True)
    need(not guest.admin.exists() and not (guest.work / "commit").exists(), "Fresh target required")
    proof.generate_key(guest.admin, "workstation")
    (guest.work / "commit").write_text(sha)
    cfg = dict(VPS_IP=lab.GUEST, ADMIN_USER="ops", ADMIN_KEY_FILE=str(guest.admin), VPS_KEY_FILE=str(guest.initial),
               VPS_HOST_KEY_SHA256=(guest.work / "fingerprint").read_text(), RECOVERY_CONSOLE="confirmed",
               DASHBOARD_DOMAIN=PANEL, COOLIFY_EMAIL="owner@solo.test", COOLIFY_PASSWORD=secrets.token_hex(24)+"Aa1!")
    path = guest.work / "synthetic-owner"
    with path.open("x") as f:
        f.writelines(f"{k}={v}\n" for k, v in cfg.items())
    tag = "lab-" + sha
    launch = "/usr/bin/python3 -IB /opt/solo-lab/tests/lab_guided.py " + guest.token + " setup"
    original = transport.Connection.command
    save = onboarding.save_url
    stage = transport.Connection.stage
    browser_session = install.browser_session
    finish = install.finish_setup
    cut = []
    stages = []

    def command(conn, body, code, data=b"", timeout=60):
        if code == "CHECK_FRESH_HOST_OR_SOURCE":
            need(not data and conn.user.startswith("root@"), "Unexpected transfer")
            guest.stamp(initial=True)
            body, data = adapter(body, sha), pack(sha)
        return original(conn, body, code, data, timeout)

    def step(conn, name, *argv, **kwargs):
        if name == "verify" and not cut:
            cut.append(name)
            raise owner_config.Stop("LAB_INTERRUPTION_BEFORE_VERIFY")
        stage(conn, name, *argv, **kwargs)
        stages.append(name)

    def trust_after_save(page, field, url, allowed):
        save(page, field, url, allowed)
        if field == "sentinelCustomUrl" and not cut:
            guest.fixture("sentinel-trust")

    @contextmanager
    def preflight(settings):
        # Launch and close the mandatory browser probe before touching the host.
        # The private CA becomes available only after provisioning.
        with browser_session(settings):
            pass
        yield None

    def dashboard(admin, unused, settings, binding, fresh):
        if fresh:
            proof.require_root_login_denied(guest.initial, guest.hosts, lab.GUEST)
            guest.upload()
            guest.fixture("proxy", "route")
            guest.trust()
        cert = guest.work / "ca.crt"
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            browser_trust(home, cert)
            env = dict(HOME=tmp, XDG_DATA_HOME=str(home / ".local/share"),
                       XDG_CONFIG_HOME=str(home / ".config"), SSL_CERT_FILE=str(cert))
            with patch.dict(os.environ, env), browser_session(settings) as browser:
                finish(admin, browser, settings, binding, fresh)

    def call(mode, expected=0, stop=None):
        class Output(io.StringIO):
            def write(self, data):
                if data.startswith('{"event":') and re.fullmatch('[A-Z_]+', json.loads(data)["event"]):
                    print("LAB", mode, json.loads(data)["event"], file=sys.stderr, flush=True)
                return super().write(data)
        with redirect_stdout(Output()) as out:
            rc = install.main(["--config", str(path), mode])
        last = json.loads(out.getvalue().splitlines()[-1])
        reason = last.get("stop", last.get("event"))
        need(rc == expected and (not stop or reason == stop),
             "Unexpected installer result " + (reason if re.fullmatch("[A-Z_]+", reason or "") else "UNKNOWN"))

    call("--check", 2, "VPS_IP")
    try:
        transport.host_pin(cfg | dict(VPS_HOST_KEY_SHA256="SHA256:" + "A"*43), guest.work)
    except owner_config.Stop as exc:
        need(str(exc) == "HOST_KEY_MISMATCH", "Expected a pin mismatch")
    else:
        raise ValueError("Unexpected key acceptance")
    with (patch.object(owner_config, "ipaddress", SimpleNamespace(IPv4Address=PrivateGuest)),
          patch.object(socket, "getaddrinfo", private_lookup), patch.object(transport, "TAG", tag),
          patch.object(transport, "LAUNCH", launch), patch.object(install, "release_source", return_value=(UPSTREAM, sha)),
          patch.object(transport.Connection, "command", command), patch.object(transport.Connection, "stage", step),
          patch.object(onboarding, "save_url", trust_after_save), patch.object(install, "browser_session", preflight),
          patch.object(install, "finish_setup", dashboard)):
        call("--check")
        call("--apply", 2, "LAB_INTERRUPTION_BEFORE_VERIFY")
        need(stages[:4] == ["prepare", "secure", "platform", "inspect"], "Missing provisioning stage")
        guest.fixture("heartbeat")
        previous = list(stages)
        call("--finish")
        need(stages == previous + ["inspect", "verify"], "Unexpected repeat during finish")
        call("--finish", 2, "CHECK_INSPECT_STATE")
        need(stages == previous + ["inspect", "verify"], "Unexpected additional stage")
    guest.fixture("application")
    guest.witness()
    guest.check_app()
    print("PASS fresh pin, SSH hardening, private TLS, browser setup, interrupted verify, finish, refusal", sha)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["boot", "agent", "destroy", "replay", "reboot", "stable", "postcheck",
                                         "historical", "measure"])
    parser.add_argument("--system", choices=lab.VERSIONS)
    args = parser.parse_args()
    need(not sys.flags.optimize and os.environ.get("LAB") and os.getuid() == os.geteuid() != 0, "Lab only")
    os.environ["SOLO_VPS_LAB_ROOT"] = os.environ["LAB"]
    with lab.lab() as root:
        need((root / ".own-lab").is_file() and root.name.startswith("solo-p2."), "Missing lab marker")
        if args.stage == "boot":
            need(args.system is not None, "Missing guest system")
            lab.create(root, args.system, memory_mib=3584)
        elif args.stage == "destroy":
            lab.destroy(root)
        elif args.stage == "agent":
            exercise(Guest(root))
            lab.evidence(root, "workstation")
        elif args.stage == "historical":
            from experiments.topology.lab.v22_history import historical
            guest = Guest(root)
            historical(guest)
            guest.stable()
            lab.evidence(root, "historical-stable-4.7.11")
        elif args.stage == "measure":
            from experiments.topology.lab.v22_measure import benchmark
            benchmark(Guest(root))
            lab.evidence(root, "measured")
        else:
            lab.platform_action(root, "test-" + args.stage, "guided")


if __name__ == "__main__":
    main()
