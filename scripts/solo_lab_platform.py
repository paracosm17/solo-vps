"""Additional integration exercises for disposable Test Lab guests only."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time

import yaml

from scripts import prove_disposable_clean_target as proof
from scripts.solo_lab import (
    GUEST, PLATFORMS, ROOT, accelerator, controller_env, matches_system, monitor, network,
    output, owned, private, require, run, system_field,
)

ORIGIN = "777da8cbba93644cac5d541cddf1fde53db50e35"
# Fixed lab experiment. A newer upstream release needs an explicit new test case.
PATCH_COMMIT = "e6e6f7aed7ccf9a84bc61e77337ef068c500a4b4"
PATCH_IMAGE = "sha256:4ed65f0c56f7e35a02059dd18d94ed9475cdfddda6fd05b778cbf456d1837002"
PANEL = "panel.solo.test"
EXPORTS = ("control-plane.tar.gz", "coolify-db.dump", "checkpoint.json", "app.dump", "canary", "release", "counts")


def check_export(raw, version):
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
        entries = tar.getmembers()
        require(len(entries) == len(EXPORTS) and {m.name for m in entries} == set(EXPORTS)
                and all(m.isreg() and m.size > 0 for m in entries), "Unexpected export files.")
        require(tar.extractfile("release").read().decode() == version, "Wrong export release.")
        hashes = json.load(tar.extractfile("checkpoint.json"))["files"]
        require(set(hashes) == set(EXPORTS[:2]), "Unexpected checkpoint metadata.")
        for name, checksum in hashes.items():
            require(hashlib.file_digest(tar.extractfile(name), "sha256").hexdigest() == checksum,
                    "Control-plane export changed.")
        for name in ("coolify-db.dump", "app.dump"):
            require(tar.extractfile(name).read(5) == b"PGDMP", "Expected a PostgreSQL archive.")
        return hashlib.file_digest(tar.extractfile("canary"), "sha256").hexdigest()


def qualified_plan(plan):
    require(plan.get("reason_code") == "STABLE_PATCH" and plan.get("installed") == "4.7.10"
            and plan.get("target") == "4.7.11" and plan.get("commit") == PATCH_COMMIT
            and plan.get("digest") == PATCH_IMAGE and plan.get("migrations") == 4
            and re.fullmatch("[a-f0-9]{64}", plan.get("plan_id") or ""),
            "The live upstream pair differs from the qualified pair. Stop before mutation.")
    return plan["plan_id"]


def wizard_dialogue(ssh, prompts, expected, status=0, timeout=2400):
    """Answer only the expected prompts on a remote PTY. Never save the transcript."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(["ssh", "-tt", *ssh[1:]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as proc:
        try:
            pending = b""
            step = 0
            while True:
                left = deadline - time.monotonic()
                require(left > 0 and select.select([proc.stdout], [], [], left)[0], "Wizard timeout.")
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    break
                pending = (pending + chunk)[-16384:]
                if pending.endswith(b" > "):
                    require(step < len(prompts), "Unexpected extra wizard prompt.")
                    prefix, reply = prompts[step]
                    require(pending.splitlines()[-1].startswith(prefix.encode()) and not re.search(r"[\r\n]", reply),
                            f"Unexpected wizard prompt at step {step + 1}.")
                    proc.stdin.write((reply + "\n").encode())
                    proc.stdin.flush()
                    step += 1
                    pending = b""
            reason = re.search(rb"(?m)^(HTTPS_PENDING|DNS_PENDING|CHECK_[A-Z_]+|REVIEW_OPERATION|PAUSED)  ", pending)
            hint = reason[1].decode() if reason else "check the private guest state"
            require(proc.wait(timeout=10) == status and step == len(prompts) and expected.encode() in pending,
                    f"Wizard did not reach the expected result after {step} prompts ({hint}).")
        finally:
            if proc.poll() is None:
                proc.kill()


class Guest:
    def __init__(self, root):
        self.root = root
        self.work = owned(root)
        self.token = (self.work / "owner").read_text()
        self.version = (self.work / "version").read_text()
        self.hosts = self.work / "known_hosts"
        self.admin = self.work / "automation"
        self.initial = self.work / "bootstrap"
        self.data = self.work / "controller"
        self.config = self.data / "config/config.yml"
        self.inventory = self.data / "config/hosts.yml"
        self.check()

    def check(self):
        network()
        require(monitor(self.work, "query-status")["running"], "Guest is stopped.")
        proof.refuse_production_or_local_target(GUEST)
        proof.ssh_keyscan(GUEST, (self.work / "fingerprint").read_text(), self.hosts)

    def ssh(self, command, *, initial=False, stdin=None, timeout=600):
        identity, user = (self.initial, "root") if initial else (self.admin, "ops")
        return output(*proof.ssh_command(identity, self.hosts, user, GUEST, command),
                      input=stdin, timeout=timeout)

    def make(self, *args, source=ROOT, initial=False, interrupt=False, replay=False, **values):
        if args[0] not in ("coolify-evaluation-init", "use-bootstrap", "use-admin"):
            self.stamp(initial=initial)
        tcg = accelerator(self.work) == "tcg"
        env = proof.make_env(self.config, self.inventory, self.initial if initial else self.admin, self.hosts,
                             tcg_lab=tcg)
        env.update(SOLO_VPS_DATA_DIR=str(self.data),
                   SOLO_VPS_TOOLCHAIN_DIR=str(Path(controller_env()["SOLO_VPS_DATA_DIR"]) / "toolchain"),
                   COOLIFY_EVALUATION_TARGET_ID=self.token,
                   COOLIFY_EVALUATION_DATA_DIR=str(self.data), COOLIFY_SENTINEL_URL="https://" + PANEL,
                   **values)
        if args[0] != "coolify-evaluation-init":
            cfg = yaml.safe_load(self.config.read_bytes())
            require(cfg["server"]["host"] == GUEST and cfg["admin"]["user"] == "ops", "Unexpected lab config.")
            if args[0] not in ("use-bootstrap", "use-admin"):
                hosts = yaml.safe_load(self.inventory.read_bytes())["all"]["hosts"]
                require(list(hosts.values()) == [{"ansible_host": GUEST,
                                                  "ansible_user": "root" if initial else "ops"}],
                        "Unexpected lab inventory.")
        print("LAB", *args, flush=True)
        timeout = 1800
        if tcg:
            timeout *= proof.TCG_TIMEOUT_SCALE
        command = ["make", "--no-print-directory", *args, "CONFIG=" + str(self.config),
                   "INVENTORY=" + str(self.inventory)]
        if interrupt:
            result = subprocess.run(command, cwd=source, env=env, timeout=timeout, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            if result.returncode != 2 or b"EXPECTED EVALUATION INTERRUPTION" not in result.stdout:
                (self.work / "interruption.log").write_bytes(result.stdout)
                raise ValueError("Missing the expected interruption. Review the private log.")
        elif replay:
            result = subprocess.run(command, cwd=source, env=env, timeout=timeout, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
            (self.work / "replay.log").write_text(result.stdout)
            recaps = list(proof.RECAP_RE.finditer(result.stdout))
            require(result.returncode == 0 and recaps and all(
                all(int(rec[key]) == 0 for key in ("changed", "unreachable", "failed")) for rec in recaps
            ), "Replay failed or changed the guest. Review the private log.")
            print("PASS platform replay with zero changes", flush=True)
        else:
            run(*command, cwd=source, env=env, timeout=timeout)

    def prepare(self, *, origin=False):
        require(not self.data.exists(), "A platform controller is already bound to this VM.")
        args = argparse.Namespace(target=GUEST, target_id=self.token, bootstrap_user="root", admin_user="ops",
                                  bootstrap_identity=self.initial)
        facts = proof.remote_clean_preflight(args, self.hosts)
        require(facts["OS_VERSION"] == self.version, "Unexpected guest version.")
        self.make("coolify-evaluation-init")
        _, public, _ = proof.generate_key(self.admin, "lab-controller")
        human, _, key = proof.generate_key(self.work / "human", "lab-workstation")
        proof.write_test_config(ROOT, self.config, self.inventory, args, public, key)
        cfg = yaml.safe_load(self.config.read_bytes())
        cfg["coolify"] = {"sentinel_url": "https://" + PANEL}
        self.config.write_text(yaml.safe_dump(cfg, sort_keys=False))
        self.make("use-bootstrap", "SSH_USER=root", initial=True)
        self.make("prepare-access", initial=True)
        self.make("bootstrap", initial=True)
        self.make("use-admin")
        self.make("verify")
        proof.exact_admin_login(human, self.hosts, "ops", GUEST, "Independent workstation login")
        self.make("secure", SSH_HARDENING_CONFIRM="I_HAVE_VERIFIED_PROVIDER_RECOVERY",
                  SSH_HARDENING_ADMIN_LOGIN_CONFIRM="I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN")
        proof.exact_admin_login(human, self.hosts, "ops", GUEST, "Reconnect after hardening")
        proof.require_root_login_denied(self.initial, self.hosts, GUEST)
        (self.work / "platform-source").write_text("previous" if origin else "current")
        self.platform()

    def stamp(self, initial=False):
        prefix = "" if initial else "sudo -n "
        require(self.ssh(prefix + "cat " + proof.MARKER_PATH, initial=initial) == self.token, "Wrong lab stamp.")

    def platform(self):
        source = ROOT
        if (self.work / "platform-source").read_text() == "previous":
            source = self.root / "previous"
            if not source.exists():
                run("git", "clone", "--quiet", "--no-hardlinks", "--branch", "v0.2.8", ROOT, source)
            require(output("git", "rev-parse", "HEAD", cwd=source) == ORIGIN
                    and not output("git", "status", "--porcelain", cwd=source), "Unexpected origin source.")
        if source != ROOT and self.version in ("26.04", "13"):
            # The historical controller only supports Noble. Use the current controller
            # and substitute just the reviewed origin manifest in a private copy.
            with tempfile.TemporaryDirectory(dir=self.work) as folder:
                tree = Path(folder)
                raw = run("git", "archive", "HEAD", cwd=ROOT, capture_output=True).stdout
                with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
                    archive.extractall(tree, filter="data")
                manifest = Path("config/coolify-release.yml")
                (tree / manifest).write_bytes((source / manifest).read_bytes())
                print("LAB origin manifest on current controller for", self.version, flush=True)
                self.make("platform", source=tree)
        else:
            self.make("platform", source=source)
        print("PASS lab platform", self.version, "4.7.10" if source == ROOT else "4.7.8")

    def upload(self):
        # Transfer the selected fixture and public helper sources only.
        self.stamp()
        helper = self.work / "guest.tar"
        with tarfile.open(helper, "w") as archive:
            for name in ("tests/lab_guest.py", "config/coolify-release.yml",
                         "ansible/roles/coolify/templates/docker-compose.solo-vps.yml.j2",
                         *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "scripts").glob("*.py")),
                         *sorted(str(p.relative_to(ROOT)) for p in (ROOT / "ansible/module_utils").glob("*.py"))):
                file = ROOT / name
                require(file.resolve() == file and file.is_file(), "Invalid helper source.")
                archive.add(file, arcname=name, recursive=False)
        command = ("sudo -n install -d -o root -g root -m 0700 /opt/solo-lab && "
                   "sudo -n tar --no-same-owner -xf - -C /opt/solo-lab")
        with helper.open("rb") as stream:
            run(*proof.ssh_command(self.admin, self.hosts, "ops", GUEST, command), stdin=stream, timeout=65)

    def fixture(self, *actions):
        print("LAB guest", *actions, flush=True)
        args = ["sudo", "-n", "/usr/bin/python3", "-IBu", "/opt/solo-lab/tests/lab_guest.py",
                self.token, *actions]
        run(*proof.ssh_command(self.admin, self.hosts, "ops", GUEST, shlex.join(args)), timeout=900)

    def onboard(self):
        self.upload()
        self.fixture("owner", "proxy", "route", "sentinel", "application")
        self.trust()
        self.witness()
        self.check_app()

    def trust(self):
        cert = self.ssh("sudo -n cat /opt/solo-lab/ca.crt")
        require(cert.startswith("-----BEGIN CERTIFICATE-----") and cert.endswith("-----END CERTIFICATE-----"),
                "Missing disposable CA certificate.")
        (self.work / "ca.crt").write_text(cert + "\n")

    def app_state(self):
        file = self.ssh("sudo -n sha256sum /opt/solo-lab/uploads/canary").split()[0]
        containers = self.ssh("sudo -n docker inspect --format '{{.Id}}' solo-lab-app solo-lab-db").splitlines()
        require(len(containers) == 2 and all(re.fullmatch("[0-9a-f]{64}", item) for item in [file, *containers]),
                "Missing workload identity.")
        return dict(file=file, containers=containers)

    def witness(self):
        path = self.work / "workload.json"
        if not path.exists():
            state = self.app_state()
            with path.open("x") as stream:
                json.dump(state, stream)

    def check_app(self):
        self.fixture("probe", "heartbeat")
        expected = json.loads((self.work / "workload.json").read_text())
        require(self.app_state() == expected, "Application file or container changed.")
        for host, path in ((PANEL, "/api/health"), ("app.solo.test", "/canary")):
            response = self.get(host, path)
            if path == "/canary":
                require(hashlib.sha256(response.encode()).hexdigest() == expected["file"], "TLS content changed.")
        print("PASS controller TLS and application response")

    def get(self, host=PANEL, path="/api/health"):
        return output("curl", "-qfsS", "--noproxy", "*", "--max-time", "3", "--resolve",
                      f"{host}:443:{GUEST}", "--cacert", self.work / "ca.crt", "https://" + host + path)

    def transfer(self, command, data=None):
        return run(*proof.ssh_command(self.admin, self.hosts, "ops", GUEST, command),
                   input=data, capture_output=True, timeout=120).stdout

    def panel_backup(self, target, key):
        from scripts import coolify_backup_export as exporter

        remote = shlex.join(["sudo", "-n", "/usr/bin/python3", "-c", exporter.LAUNCHER,
                             "--operator-data", "/home/ops/.local/share/solo-vps", "--source", "/root/solo-vps"])
        path = target / "panel.tar.gz.age"
        command = proof.ssh_command(self.admin, self.hosts, "ops", GUEST, remote)
        exporter.export(command, Path(shutil.which("age")), key, path, exporter.payload())
        raw = run("age", "-d", "-i", key, path, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as panel:
            require(json.load(panel.extractfile("manifest.json"))["source_revision"]
                    == (self.work / "commit").read_text(), "Unexpected backup source revision.")
        return raw

    def guided_export(self, target, key, app):
        raw = self.panel_backup(target, key)
        result = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as panel, \
                tarfile.open(fileobj=io.BytesIO(app), mode="r:") as data, \
                tarfile.open(fileobj=result, mode="w") as full:
            for name in EXPORTS:
                src, member = (panel, "control-plane/" + name) if name in EXPORTS[:3] else (data, name)
                item = src.getmember(member)
                require(item.isreg(), "Invalid backup member.")
                entry = tarfile.TarInfo(name)
                entry.size = item.size
                entry.mode = 0o600
                full.addfile(entry, src.extractfile(item))
        print("PASS product export, authenticated decryption and member hashes", flush=True)
        return result.getvalue()

    def backup(self, version):
        require(version in ("4.7.8", "4.7.10", "4.7.11"), "Invalid backup version.")
        parent = self.root / "backups"
        parent.mkdir(exist_ok=True)
        target = private(parent) / (self.token + "-" + version)
        target.mkdir()
        key = target / "identity"
        run("age-keygen", "-o", key, capture_output=True)
        guided = (self.work / "commit").exists()
        self.fixture("backup-app" if guided else "backup")
        names = EXPORTS[3:] if guided else EXPORTS
        raw = self.transfer("sudo -n tar -C /opt/solo-lab/export-" + version + " -cf - -- " + " ".join(names))
        if guided:
            raw = self.guided_export(target, key, raw)
        digest = check_export(raw, version)
        encrypted = target / "guest.tar.age"
        run("age", "-e", "-i", key, "-o", encrypted, input=raw, capture_output=True)
        require(run("age", "-d", "-i", key, encrypted, capture_output=True).stdout == raw,
                "Off-guest backup failed round trip.")
        (target / "evidence.json").write_text(json.dumps(dict(
            **system_field(self.version), guest=self.token, version=version, digest=digest,
            sha256=hashlib.sha256(raw).hexdigest(), host_key=(self.work / "fingerprint").read_text())))
        print("PASS independent encrypted copy and byte-for-byte decryption", version, flush=True)
        return target

    def reviewed(self):
        require((self.work / "platform-source").read_text() == "previous", "Expected the reviewed origin.")
        self.upload()
        self.make("coolify-evaluate-preflight")
        self.backup("4.7.8")
        approval = "I_HAVE_VERIFIED_A_DISPOSABLE_COOLIFY_TARGET"
        self.make("coolify-evaluate-upgrade", interrupt=True, COOLIFY_EVALUATION_CONFIRM=approval,
                  COOLIFY_EVALUATION_INTERRUPT_AFTER_MARKER="true")
        self.fixture("interrupted", "probe")
        self.make("coolify-evaluate-resume", COOLIFY_EVALUATION_CONFIRM=approval)
        self.verify()

    def verify(self):
        self.make("verify-coolify-candidate")
        self.make("verify-coolify")
        self.make("verify")
        self.make("audit")
        self.check_app()

    def replay(self):
        self.make("platform", replay=True)
        self.check_app()

    def reboot(self):
        self.stamp()
        read_id = "cat /proc/sys/kernel/random/boot_id"
        old = self.ssh(read_id)
        require(self.get(), "Dashboard unavailable before reboot.")
        started = time.monotonic()
        self.ssh("sudo -n systemd-run --quiet --on-active=2 /usr/bin/systemctl reboot")
        down = False
        deadline = time.monotonic() + 420
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                if self.get() and down and self.ssh(read_id, timeout=10) != old:
                    self.check()
                    print(f"PASS panel and pinned SSH after boot change in {time.monotonic() - started:.1f} s "
                          "from scheduling", flush=True)
                    break
            except subprocess.CalledProcessError as exc:
                if exc.cmd[0] == "curl" and exc.returncode in (7, 28, 52, 56):
                    down = True
        else:
            raise ValueError("Did not observe a dashboard outage, reboot and recovery.")
        self.fixture("heartbeat", "probe")
        self.check_app()
        print(f"PASS reboot, pinned SSH, TLS, Sentinel and application data in {time.monotonic() - started:.1f} s "
              "from scheduling")

    def guided_stage(self, stage, expected):
        request = dict(commit=(self.work / "commit").read_text(), host=GUEST, admin="ops", domain=PANEL,
                       public_key=(self.work / "automation.pub").read_text().strip(),
                       recovery=True, stage=stage, login_proved=stage != "prepare")
        initial = stage in ("prepare", "secure")
        prefix = "" if initial else "sudo -n "
        print("LAB guided", stage, flush=True)
        status = self.ssh(prefix + "/usr/bin/python3 -IB /opt/solo-lab/tests/lab_guided.py " + self.token + " setup",
                          initial=initial, stdin=json.dumps(request), timeout=3600)
        require(status == expected, "Unexpected guided step result.")
        print("PASS guided", status, flush=True)

    def guided_source(self):
        args = argparse.Namespace(target=GUEST, target_id=self.token, bootstrap_user="root", admin_user="ops",
                                  bootstrap_identity=self.initial)
        require(proof.remote_clean_preflight(args, self.hosts)["OS_VERSION"] == self.version, "Wrong guest.")
        commit = output("git", "rev-parse", "HEAD", cwd=ROOT)
        require(re.fullmatch("[a-f0-9]{40}", commit), "Expected a published commit.")
        (self.work / "commit").write_text(commit)
        proof.generate_key(self.admin, "lab-operator")
        print("LAB guided source", commit, flush=True)
        self.ssh(f"""set -eu
umask 022
export DEBIAN_FRONTEND=noninteractive GIT_TERMINAL_PROMPT=0
apt-get -q -o APT::Update::Error-Mode=any update
apt-get -y --no-remove --no-upgrade --no-install-recommends install make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
mkdir /root/solo-vps
cd /root/solo-vps
git init -q
git remote add origin https://github.com/smisla-net/solo-vps.git
git fetch -q --depth 1 --no-tags origin {commit}
git checkout -q --detach {commit}
test "$(git rev-parse HEAD)" = {commit}
test -z "$(git status --porcelain --ignored)"
install -d -m 0700 /opt/solo-lab /opt/solo-lab/tests""", initial=True, timeout=900)
        check = self.ssh("cd /root/solo-vps && (bin/solo-vps setup --check --json || test $? = 2)", initial=True)
        require(json.loads(check)["reason_code"] == "ADDRESS", "Expected the public wizard to refuse a private IP.")
        print("PASS stock private address refusal. Remaining steps use a guest-only address adapter.", flush=True)
        for name in ("lab_guided.py", "lab_guest.py"):
            self.ssh("umask 077; cat > /opt/solo-lab/tests/" + name, initial=True,
                     stdin=(ROOT / "tests" / name).read_text())

    def wizard(self):
        require(self.version in PLATFORMS, "The interactive lab scenario requires a reviewed OS image.")
        self.guided_source()
        public = (self.work / "automation.pub").read_text().strip()

        def terminal(prompts, expected, *, root=False, pause=False):
            self.stamp(initial=root)
            key, user = (self.initial, "root") if root else (self.admin, "ops")
            cmd = ("" if root else "sudo -n ") + shlex.join(
                ["/usr/bin/python3", "-IBu", "/opt/solo-lab/tests/lab_guided.py", self.token, "wizard"])
            ssh = proof.ssh_command(key, self.hosts, user, GUEST, cmd)
            wizard_dialogue(ssh, prompts, "PAUSED" if pause else expected, 2 if pause else 0)
            if pause or expected == "Dashboard ready":
                check = json.loads(self.ssh(cmd + " --check --json", initial=root))
                require(check["read_only"] and check["next_action"] == (
                    expected if pause else "OPEN_DASHBOARD"), "Unexpected wizard continuation.")
            print("PASS interactive wizard", expected, flush=True)

        terminal([("Public VPS IPv4", GUEST), ("New administrator name", "ops"),
                  ("Dashboard DNS name", PANEL), ("Paste the public line", public),
                  ("Type INSTALL ", "INSTALL"), ("Type RECOVERY ", "")],
                 "PROVE_WORKSTATION_LOGIN", root=True, pause=True)
        proof.exact_admin_login(self.admin, self.hosts, "ops", GUEST, "Independent workstation login")
        self.check()
        terminal([("Type RECOVERY ", "RECOVERY"), ("Type SECURE ", "SECURE")],
                 "SSH policy verified", root=True)
        proof.exact_admin_login(self.admin, self.hosts, "ops", GUEST, "Reconnect after hardening")
        proof.require_root_login_denied(self.initial, self.hosts, GUEST)
        terminal([("Type COOLIFY ", "COOLIFY"), ("Type VERIFY ", "")], "VERIFY_DASHBOARD", pause=True)
        self.onboard()
        terminal([("Type VERIFY ", "VERIFY")], "Dashboard ready")
        self.check_app()

    def guided(self, *, replacement=False):
        self.guided_platform()
        self.guided_dashboard(replacement=replacement)

    def guided_platform(self):
        require(self.version in PLATFORMS, "The guided lab requires a reviewed OS image.")
        self.guided_source()
        self.guided_stage("prepare", "APPLIED")
        proof.exact_admin_login(self.admin, self.hosts, "ops", GUEST, "Independent workstation login")
        self.guided_stage("secure", "SECURED")
        proof.exact_admin_login(self.admin, self.hosts, "ops", GUEST, "Reconnect after hardening")
        proof.require_root_login_denied(self.initial, self.hosts, GUEST)
        self.guided_stage("platform", "PLATFORM_READY")

    def guided_dashboard(self, *, replacement=False):
        self.upload()
        self.fixture("empty" if replacement else "owner", "proxy", "route", "sentinel")
        self.guided_stage("verify", "DASHBOARD_READY")
        self.trust()
        if not replacement:
            self.fixture("application")
            self.witness()
            self.check_app()

    def stable_cli(self, *args, status=0, interrupt=False):
        self.stamp()
        cmd = shlex.join(["sudo", "-n", "/usr/bin/python3", "-IB", "/opt/solo-lab/tests/lab_guided.py",
                          self.token, "stable-interrupt" if interrupt else "stable", *args])
        proc = subprocess.run(proof.ssh_command(self.admin, self.hosts, "ops", GUEST, cmd),
                              capture_output=True, text=True, timeout=1200)
        result = proc.stdout.strip()
        if proc.returncode != status:
            code = result.split(" ", 1)[0]
            if result.startswith("{"):
                code = json.loads(result).get("reason_code", "")
            raise ValueError("Stable command failed: " + (code if re.fullmatch("[A-Z_]{2,50}", code) else "CHECK"))
        return result

    def stable(self):
        require(self.version in PLATFORMS and (self.work / "commit").is_file(), "Missing guided source.")
        self.upload()
        plan = json.loads(self.stable_cli("--plan", "--json"))
        key = qualified_plan(plan)
        print("PASS Stable metadata and exact patch plan", flush=True)
        self.backup("4.7.10")
        require(qualified_plan(json.loads(self.stable_cli("--plan", "--json"))) == key, "Stable plan changed.")
        require(self.stable_cli("--approve-plan", key, status=2, interrupt=True).startswith("CHECK_OPERATION "),
                "Expected an interrupted service.")
        pending = json.loads(self.stable_cli("--plan", "--json", status=2))
        require(pending["reason_code"] == "TRANSACTION_PENDING" and pending["plan_id"] == key
                and pending["phase"] == "verifying", "Unexpected recovery state.")
        print("PASS interrupted after switch and before verification", flush=True)
        require(self.stable_cli("--cancel-plan", key, status=2).startswith("CANCEL_UNSAFE "),
                "Cancellation must be refused after the switch.")
        self.stable_resume(key)

    def stable_resume(self, key):
        require(self.stable_cli("--resume", key).startswith("Coolify 4.7.11 verified."), "Resume failed.")
        current = json.loads(self.stable_cli("--plan", "--json"))
        require(current["reason_code"] == "CURRENT" and current["installed"] == "4.7.11", "Stable drift.")
        self.check_app()
        self.ssh("cd /home/ops/solo-vps && make verify-coolify verify audit", timeout=1200)
        (self.work / "stable-verified").write_text(current["installed"] + "\n")
        print("PASS Stable resume, current status and independent verification", flush=True)

    def postcheck(self):
        self.upload()
        plan = json.loads(self.stable_cli("--plan", "--json"))
        require(plan["reason_code"] == "CURRENT" and plan["installed"] == "4.7.11", "Stable drift after reboot.")
        target = self.backup("4.7.11")
        raw = run("age", "-d", "-i", target / "identity", target / "guest.tar.age", capture_output=True).stdout
        check_export(raw, "4.7.11")
        self.transfer("sudo -n mkdir -m 0700 /opt/solo-lab/postcheck && sudo -n tar --no-same-owner "
                      "-xf - -C /opt/solo-lab/postcheck -- coolify-db.dump counts release", raw)
        self.fixture("database-check")
        self.stable_replay()
        return hashlib.sha256(raw).hexdigest()

    def stable_replay(self):
        self.guided_replay()
        require(json.loads(self.stable_cli("--plan", "--json"))["reason_code"] == "CURRENT",
                "Stable drift after platform replay.")
        print("PASS post-Stable platform replay, unchanged containers and current patch")

    def guided_replay(self):
        self.stamp()
        print("LAB replay guided platform", flush=True)
        identity = "sudo -n docker inspect --format '{{.Id}}' coolify coolify-db coolify-redis coolify-proxy coolify-sentinel"
        before = self.ssh(identity)
        log = self.ssh("cd /home/ops/solo-vps && make platform", timeout=1200)
        recaps = list(proof.RECAP_RE.finditer(log))
        require(recaps and all(all(int(row[key]) == 0 for key in ("changed", "unreachable", "failed"))
                               for row in recaps), "Unexpected change after guided setup.")
        require(self.ssh(identity) == before, "A guided platform component was recreated.")
        self.check_app()
        print("PASS guided platform replay with zero changes and unchanged containers")

    def read_backup(self, target, version):
        target = private(target)
        record = json.loads((target / "evidence.json").read_text())
        require(matches_system(record, self.version) and record["guest"] != self.token
                and record["host_key"] != (self.work / "fingerprint").read_text()
                and record["version"] == version and target.parent == private(self.root / "backups")
                and target.name == record["guest"] + "-" + version, "Expected a separate, matching guest.")
        raw = run("age", "-d", "-i", target / "identity", target / "guest.tar.age", capture_output=True).stdout
        require(hashlib.sha256(raw).hexdigest() == record["sha256"]
                and check_export(raw, version) == record["digest"], "Backup changed.")
        return record, raw

    def recover(self, target):
        record, raw = self.read_backup(target, "4.7.10")
        self.upload()
        newer = target.with_name(record["guest"] + "-4.7.11")
        if newer.exists():
            _, migrated = self.read_backup(newer, "4.7.11")
            self.transfer("sudo -n mkdir -m 0700 /opt/solo-lab/mismatch && "
                          "sudo -n tar --no-same-owner -xf - -C /opt/solo-lab/mismatch", migrated)
            self.fixture("mismatch")
        self.restore_export(record, raw)
        self.verify()

    def restore_export(self, record, raw):
        stable = record["version"] == "4.7.11"
        self.transfer("sudo -n mkdir -m 0700 /opt/solo-lab/restore && "
                      "sudo -n tar --no-same-owner -xf - -C /opt/solo-lab/restore", raw)
        self.fixture("restore-stable" if stable else "restore", "proxy", "route",
                     "rebind" if stable else "sentinel", "application")
        self.trust()
        self.witness()
        self.check_app()
        require(self.ssh("sudo -n sha256sum /opt/solo-lab/uploads/canary").split()[0] == record["digest"],
                "Replacement file differs from the source.")

    def recover_stable(self, target):
        # Keep the replacement's own installation and receipt. Never transplant
        # the original host's journal or overwrite its version marker.
        self.read_backup(target, "4.7.11")
        self.guided(replacement=True)
        plan = qualified_plan(json.loads(self.stable_cli("--plan", "--json")))
        self.fixture("empty")
        folder = self.root / "backups" / (self.token + "-empty")
        folder.mkdir(mode=0o700)
        key = folder / "identity"
        run("age-keygen", "-o", key, capture_output=True)
        self.panel_backup(folder, key)
        require(qualified_plan(json.loads(self.stable_cli("--plan", "--json"))) == plan,
                "Replacement Stable plan changed.")
        require(self.stable_cli("--approve-plan", plan).startswith("Coolify 4.7.11 verified."),
                "Replacement Stable upgrade failed.")
        print("PASS uninterrupted Stable apply on empty replacement", flush=True)
        self.finish_stable_recovery(target)

    def finish_stable_recovery(self, target):
        plan = json.loads(self.stable_cli("--plan", "--json"))
        require(plan["reason_code"] == "CURRENT" and plan["installed"] == "4.7.11",
                "Replacement version does not match migrated backup.")
        record, raw = self.read_backup(target, "4.7.11")
        self.upload()
        self.restore_export(record, raw)
        self.ssh("cd /home/ops/solo-vps && make verify-coolify verify audit", timeout=1200)
        (self.work / "stable-verified").write_text(plan["installed"] + "\n")
        print("PASS migrated control plane and application on separate Stable installation")
