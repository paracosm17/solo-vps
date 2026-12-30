"""Exercise the real workstation entry point on a single serial-pinned KVM guest."""
import argparse
from contextlib import contextmanager, redirect_stdout
import importlib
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
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts import solo_lab as lab
from scripts import prove_disposable_clean_target as proof
from scripts.solo_lab_browser import browser_trust, private_lookup
from scripts.solo_lab_platform import Guest, PANEL

need = lab.require
UPSTREAM = "https://github.com/smisla-net/solo-vps.git"


def revision():
    sha = lab.output("git", "rev-parse", "HEAD", cwd=ROOT)
    need(re.fullmatch("[0-9a-f]{40}", sha) and not lab.output(
        "git", "status", "--porcelain", "--ignored", cwd=ROOT), "Clean, committed lab source required")
    return sha


def lifecycle(root, token, version, *, replacement):
    folder = lab.private(lab.private(root / "results") / token)
    steps = [json.loads(row) for row in (folder / "lab.jsonl").read_text().splitlines()]
    sha = revision()
    required = ["workstation", "test-reboot"]
    if replacement:
        required.extend(("historical-stable-4.7.11", "test-reboot", "test-postcheck"))
    relevant = set(required) | {"historical-stable-4.7.11", "test-postcheck"}
    observed = [row for row in steps if row["step"] in relevant]
    need([row["step"] for row in observed] == required and all(
        row.get("guided_commit") == sha and lab.matches_system(row, version) for row in observed
    ), "Missing matched source evidence or unexpected order")


@contextmanager
def packaged_skill():
    """Run the modules from the unmodified, locally assembled release ZIP."""
    from scripts import release_assets
    kind = "solo-vps-setup"
    modules = ("install", "onboarding", "owner_config", "transport")
    need(not set(modules) & sys.modules.keys() and Path.cwd() == ROOT, "Use a fresh lab interpreter at repo root")
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "setup.zip"
        files = release_assets.payload(revision(), kind)
        release_assets.write(kind, archive, files)
        with zipfile.ZipFile(archive) as z:
            need(z.namelist() == [kind + "/" + name for name in sorted(files)], "Unexpected setup ZIP")
            z.extractall(folder)
        source = Path(folder) / kind / "scripts"
        with patch.object(sys, "path", [str(source), *sys.path]):
            collected = {}
            try:
                for name in modules:
                    module = importlib.import_module(name)
                    path = source / (name + ".py")
                    need(Path(module.__file__) == path and path.read_bytes() == files["scripts/" + path.name],
                         "Wrong skill source")
                    collected[name] = module
                yield SimpleNamespace(**collected)
            finally:
                for name in modules:
                    sys.modules.pop(name, None)


@contextmanager
def local_release(skill, sha, tag):
    """Use real release_source with synthetic GitHub replies for this unpublished commit."""
    name = "smisla-net/solo-vps"
    repo = dict(id=1385408074, name="solo-vps", full_name=name, visibility="public",
                private=False, fork=False, disabled=False, archived=False,
                owner=dict(login="smisla-net", id=375163361, type="Organization"))
    responses = {"/repositories/1385408074": repo, "/repos/" + name: repo,
                 f"/repos/{name}/releases/tags/{tag}": dict(
                     tag_name=tag, draft=False, prerelease=False, published_at="lab",
                     html_url=f"https://github.com/{name}/releases/tag/{tag}")}
    transport = skill.transport
    run = transport.run
    ref = "refs/tags/" + tag

    def serve(argv, code, *args, **kwargs):
        if code == "RELEASE_UNAVAILABLE":
            need(argv == ["git", "-c", "http.followRedirects=false", "ls-remote", "--exit-code",
                          UPSTREAM, ref, ref + "^{}"], "Unexpected ref resolution")
            return f"{sha}\t{ref}\n".encode()
        return run(argv, code, *args, **kwargs)

    with (patch.object(transport, "TAG", tag), patch.object(transport, "_github", responses.__getitem__),
          patch.object(transport, "run", serve)):
        need(skill.install.release_source() == (UPSTREAM, sha), "Unexpected source binding")
        yield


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


def fresh(guest):
    args = argparse.Namespace(target=lab.GUEST, target_id=guest.token, bootstrap_user="root", admin_user="ops",
                              bootstrap_identity=guest.initial)
    facts = proof.remote_clean_preflight(args, guest.hosts, debian_lab=guest.version == "13")
    need(facts["OS_VERSION"] == guest.version and facts["ARCH"] == "x86_64", "Guest mismatch")
    guest.stamp(initial=True)
    need(not guest.admin.exists() and not (guest.work / "commit").exists(), "Fresh target required")
    sha = revision()
    proof.generate_key(guest.admin, "workstation")
    with (guest.work / "commit").open("x") as record:
        record.write(sha)
    return sha


class Replacement(Guest):
    """The same private checkout as the source and a new guided registration."""

    def __init__(self, root, skill):
        super().__init__(root)
        self.skill = skill

    def guided_source(self):
        sha = fresh(self)
        guest = self
        transport = self.skill.transport

        class Loader(transport.Connection):
            def command(self, body, code, data=b"", timeout=60):
                guest.stamp(initial=True)
                need(not data and code in ("CHECK_FRESH_HOST_OR_SOURCE", "CHECK_FRESH_HOST"), "Unexpected task")
                if code == "CHECK_FRESH_HOST_OR_SOURCE":
                    body, data = adapter(body, sha), pack(sha)
                cmd = proof.ssh_command(guest.initial, guest.hosts, "root", lab.GUEST, body)
                return lab.run(*cmd, input=data, capture_output=True, timeout=timeout).stdout

        with patch.object(transport, "TAG", "lab-" + sha):
            Loader([], "root@" + lab.GUEST, "unused").prepare(UPSTREAM, sha)
        print("PASS fresh guest with lab-only address and local source", sha, flush=True)

    def guided(self, *, replacement=False):
        from experiments.topology.lab.v22_history import historical
        need(replacement, "Replacement only")
        super().guided(replacement=True)
        historical(self)

    def restore_selected(self, token, patched):
        need(isinstance(token, str) and lab.ID.fullmatch(token) and token != self.token, "Source guest required")
        lifecycle(self.root, token, self.version, replacement=True)
        backups = lab.private(self.root / "backups")
        target = backups / (token + "-4.7.11")
        self.read_backup(target, "4.7.11")
        origin = backups / (token + "-4.7.10")
        self.read_backup(origin, "4.7.10")
        if patched:
            self.recover_stable(target)
        else:
            self.guided(replacement=True)
            self.fixture("empty")
            self.recover(origin)

    def verify(self):
        self.ssh("cd /home/ops/solo-vps && make verify-coolify verify audit", timeout=1200)
        self.check_app()


def exercise(guest, skill):
    sha = fresh(guest)
    install, transport = skill.install, skill.transport
    owner_config, onboarding = skill.owner_config, skill.onboarding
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
          patch.object(socket, "getaddrinfo", private_lookup), local_release(skill, sha, tag),
          patch.object(transport, "LAUNCH", launch),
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
                                         "historical", "measure", "security", "restore", "restore-stable"])
    parser.add_argument("--system", choices=lab.PLATFORMS)
    parser.add_argument("--source-guest")
    args = parser.parse_args()
    need(not sys.flags.optimize and os.environ.get("LAB") and os.getuid() == os.geteuid() != 0, "Lab only")
    os.environ["SOLO_VPS_LAB_ROOT"] = os.environ["LAB"]
    with lab.lab() as root:
        need((root / ".own-lab").is_file() and root.name.startswith("solo-p2."), "Missing lab marker")
        if args.stage == "boot":
            from experiments.topology.lab.v22_measure import MEMORY_MIB
            need(args.system is not None, "Missing guest system")
            lab.create(root, args.system, memory_mib=MEMORY_MIB)
        elif args.stage == "destroy":
            lab.destroy(root)
        elif args.stage == "agent":
            with packaged_skill() as skill:
                exercise(Guest(root), skill)
            lab.evidence(root, "workstation")
        elif args.stage == "historical":
            from experiments.topology.lab.v22_history import historical
            guest = Guest(root)
            historical(guest)
            guest.stable()
            lab.evidence(root, "historical-stable-4.7.11")
        elif args.stage == "measure":
            from experiments.topology.lab.v22_measure import benchmark
            guest = Guest(root)
            lifecycle(root, guest.token, guest.version, replacement=False)
            need(not os.path.lexists(guest.work / "stable-verified"), "Measure before the Stable patch")
            benchmark(guest)
            lab.evidence(root, "measured")
        elif args.stage == "security":
            from experiments.topology.lab.v22_updates import exercise_updates
            guest = Guest(root)
            need(guest.version == "13", "Debian lab only")
            lifecycle(root, guest.token, guest.version, replacement=True)
            exercise_updates(guest, revision())
            lab.evidence(root, "debian-security")
        elif args.stage in ("restore", "restore-stable"):
            with packaged_skill() as skill:
                Replacement(root, skill).restore_selected(args.source_guest, args.stage == "restore-stable")
            lab.evidence(root, args.stage)
        else:
            lab.platform_action(root, "test-" + args.stage, "guided")


if __name__ == "__main__":
    main()
