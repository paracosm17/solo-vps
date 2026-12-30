"""A trusted controller prepares one dedicated host. Registration stays separate."""
import argparse
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tempfile

from scripts import worker_model as model
from scripts.existing_common import Stop, decode, digest, encode, lock, read, reply, require, same_directory, save, workspace
from scripts.operator_installation import InstallationError, owned_path, settings

ROOT = Path(__file__).resolve().parents[1]
PLAY = ROOT / "ansible/playbooks/worker.yml"
LIBRARIES = ("existing_common", "node_inventory", "agent_guide", "worker_model", "worker_filter", "worker_target")
TARGET = """import json,sys,types
files, request = json.load(sys.stdin)
modules = sys.modules["scripts"] = types.ModuleType("scripts")
for name, code in files:
    module = sys.modules["scripts."+name] = types.ModuleType("scripts."+name)
    setattr(modules, name, module)
    exec(compile(code, name+".py", "exec"), module.__dict__)
modules.worker_target.main(request, sys.argv[1], modules.guard)
"""
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
SAFE = re.compile("[A-Za-z0-9_./-]+")
OPTIONS = ["-F", "/dev/null", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oIdentityAgent=none",
           "-oUpdateHostKeys=no", "-oCertificateFile=none", "-oIdentitiesOnly=yes", "-oGlobalKnownHostsFile=/dev/null",
           "-oHostKeyAlgorithms=ssh-ed25519", "-oHostKeyAlias=solo-worker", "-oForwardAgent=no",
           "-oClearAllForwardings=yes", "-oConnectTimeout=10", "-oControlMaster=no", "-oControlPath=none"]


def parser(commands):
    main = commands.add_parser("worker", help="prepare, verify or retire a dedicated deployment worker")
    actions = main.add_subparsers(dest="action", required=True)
    for action in ["status", *model.STAGES, *(k + "-plan" for k in model.STAGES)]:
        sub = actions.add_parser(action, help="pinned SSH to one guest" if action == "status" else
                                 ("read-only checks over SSH" if action.endswith("-plan") else "apply an approved host play"))
        sub.add_argument("--state", required=True, type=Path, help="private solo-worker directory")
        sub.add_argument("--lab", action="store_true", help="require loopback forwarding to an isolated live guest")
        if action in model.STAGES:
            sub.add_argument("--approve-plan", required=True)
            sub.add_argument("--exclusive", action="store_true", required=True, help="only this operator may change the host")
            sub.add_argument("--console", action="store_true", required=True, help="I verified independent recovery access")
            if action == "secure":
                sub.add_argument("--login-verified", required=True, action="store_true",
                                 help="I verified a separate human ops login and sudo with the approved key")
            if action in ("pause", "unpause"):
                sub.add_argument("--jobs-paused", action="store_true", required=True,
                                 help="deployments and other Coolify jobs are paused")
            if action == "retire":
                sub.add_argument("--drained", required=True, action="store_true",
                                 help="I restored a verified backup, drained jobs and removed the panel server and key")


def sources():
    modules = [(name, (ROOT / "scripts" / (name + ".py")).read_text()) for name in LIBRARIES]
    modules.append(("guard", (ROOT / "ansible/module_utils/solo_vps_guard.py").read_text()))
    inputs = [PLAY, ROOT / "ansible/ansible.cfg", ROOT / "ansible/library/solo_vps_worker_claim.py",
              ROOT / "ansible/library/solo_vps_debian_sources.py",
              ROOT / "ansible/filter_plugins/solo_vps_target.py",
              ROOT / "ansible/playbooks/group_vars/all/ubuntu.yml", Path(__file__)]
    for role in ("users", "updates", "ssh"):
        inputs.extend(p for p in (ROOT / "ansible/roles" / role).rglob("*") if p.is_file())
    versions = [(str(p.relative_to(ROOT)), digest(p.read_bytes())) for p in sorted(inputs)]
    return modules, digest(encode([modules, versions]))


def check_key(path, expected=None):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600
            and info.st_nlink == 1 and info.st_uid == os.getuid(), "KEY_PERMISSIONS")
    found = subprocess.run(["/usr/bin/ssh-keygen", "-y", "-P", "", "-f", path], env=ENV,
                           capture_output=True, timeout=5)
    public = found.stdout.decode().split()[:2]
    require(not found.returncode and len(public) == 2 and public[0] == "ssh-ed25519", "INVALID_SSH_KEY")
    if expected:
        require(public == expected.split(), "ADMIN_KEY")
    return " ".join(public)


def bootstrap_key(state, profile):
    public = check_key(state / "bootstrap")
    require(public not in {profile[key] for key in model.KEYS}, "KEY_REUSED")
    return digest(public.encode())


def probe(state, temp, sources_data, profile, request, user):
    import shlex
    key = state / ("bootstrap" if user == "root" else "admin")
    if user == "root":
        require(bootstrap_key(state, profile) == request["bootstrap"], "BOOTSTRAP_KEY")
    else:
        check_key(key, profile["admin_key"])
    remote = 'test "$(id -un)" = ' + user + " && "
    remote += ("sudo -n " if user == "ops" else "") + "/usr/bin/python3 -IBc " + shlex.quote(TARGET) + ' "$SSH_CONNECTION"'
    call = subprocess.run(["/usr/bin/ssh", *OPTIONS, "-oUserKnownHostsFile=" + str(temp / "known_hosts"),
                           "-p", str(profile["connect_port"]), "-T", "-i", key,
                           user + "@" + profile["connect_host"], remote],
                          input=encode([sources_data, request]), env=ENV, capture_output=True, timeout=100)
    require(not call.returncode, "PINNED_ACCESS_FAILED")
    result = decode(call.stdout)
    require(isinstance(result, dict) and re.fullmatch("[A-Z_]+", result["reason_code"]), "PROBE_FAILED")
    return result


def deny_bootstrap(state, temp, profile, expected):
    require(bootstrap_key(state, profile) == expected, "BOOTSTRAP_KEY")
    # A failed connection alone is insufficient. Require the pinned SSH daemon
    # to reject authentication with the previously successful bootstrap key.
    checked = subprocess.run(["/usr/bin/ssh", *OPTIONS, "-oUserKnownHostsFile=" + str(temp / "known_hosts"),
                              "-p", str(profile["connect_port"]), "-T", "-i", state / "bootstrap",
                              "root@" + profile["connect_host"], "/usr/bin/true"],
                             env=ENV, capture_output=True, timeout=20)
    require(checked.returncode == 255 and b"Permission denied (publickey)" in checked.stderr,
            "CHECK_BOOTSTRAP_ACCESS")
    require(bootstrap_key(state, profile) == expected, "BOOTSTRAP_KEY")


def tools():
    try:
        _, paths = settings(argparse.Namespace())
        binary = owned_path(Path(paths["playbook"]))
    except (InstallationError, OSError):
        raise Stop("RUNTIME_TOOLS") from None
    require(os.access(binary, os.X_OK) and SAFE.fullmatch(str(binary)), "RUNTIME_TOOLS")
    result = subprocess.run([binary, "--version"], env=ENV, capture_output=True, timeout=15)
    require(not result.returncode and result.stdout.startswith(b"ansible-playbook [core 2.21.4]"), "RUNTIME_TOOLS")
    return binary


def play(binary, stage, profile, state, temp, capability, revision):
    login = "root" if stage == "prepare" else "ops"
    key = state / ("bootstrap" if login == "root" else "admin")
    save(temp / "ops.pub", (profile["admin_key"] + "\n").encode())
    save(temp / "inventory.yml", encode({"all": {"hosts": {"worker_target": {
        "ansible_host": profile["connect_host"], "ansible_port": profile["connect_port"],
        "ansible_user": login, "ansible_ssh_private_key_file": str(key),
        "ansible_python_interpreter": "/usr/bin/python3", "ansible_become_flags": "-n -H",
    }}}}))
    values = dict(worker_stage=stage, worker_capability=capability, worker_revision=revision,
                  worker_membership=digest(encode(profile)), worker_port=profile["port"],
                  worker_system=model.system(profile), worker_files=model.files(profile),
                  admin=dict(user="ops", ssh_public_key_file=str(temp / "ops.pub"), human_ssh_public_key=profile["human_key"]),
                  solo_vps_ssh_hardening_confirm="I_HAVE_VERIFIED_PROVIDER_RECOVERY",
                  solo_vps_ssh_human_login_confirm="I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN")
    save(temp / "vars.json", encode(values))
    # Loading project filters must leave a verified source checkout untouched.
    env = dict(ENV, ANSIBLE_CONFIG=str(ROOT / "ansible/ansible.cfg"), HOME=str(temp), PYTHONDONTWRITEBYTECODE="1",
               ANSIBLE_SSH_ARGS=" ".join([*OPTIONS, "-oUserKnownHostsFile=" + str(temp / "known_hosts")]),
               ANSIBLE_LOCAL_TEMP=str(temp / "ansible"), ANSIBLE_HOST_KEY_CHECKING="True")
    result = subprocess.run([binary, "-i", temp / "inventory.yml", PLAY, "-e", "@" + str(temp / "vars.json")],
                            cwd=ROOT, env=env, capture_output=True, timeout=2400)
    if result.returncode:
        # No task output or arguments in the protocol. Preserve the remote claim.
        last = re.findall(rb"^TASK \[([A-Za-z0-9 :._-]{1,120})\]", result.stdout, re.M)
        return dict(reason_code="PLAY_INTERRUPTED", pending=stage, exit_code=2,
                    last_task=last[-1].decode() if last else "UNKNOWN", live_probe=True)


def execute(args):
    state = workspace(args.state, "solo-worker")
    require(SAFE.fullmatch(str(state)), "UNSAFE_PATH")
    stage = args.action.removesuffix("-plan")
    mutate = args.action in model.STAGES
    if mutate:
        require(args.exclusive and args.console, "EXCLUSIVE_WINDOW_REQUIRED")
        require(stage != "secure" or args.login_verified, "LOGIN_REQUIRED")
        require(stage != "retire" or args.drained, "DRAIN_REQUIRED")
        require(stage not in ("pause", "unpause") or args.jobs_paused, "JOBS_ACTIVE")
    with lock(state) as fd, tempfile.TemporaryDirectory(dir=state) as folder:
        raw = read(state / "worker.json")
        profile = model.validate(decode(raw), args.lab)
        modules, revision = sources()
        temp = Path(folder)
        save(temp / "known_hosts", ("solo-worker " + profile["ssh_host_key"] + "\n").encode())
        capability = secrets.token_hex(32)
        bootstrap = None
        if stage == "prepare" or (stage == "secure" and os.path.lexists(state / "bootstrap")):
            bootstrap = bootstrap_key(state, profile)

        def request(action, user):
            same_directory(state, fd)
            require(read(state / "worker.json") == raw and sources()[1] == revision, "PLAN_CHANGED")
            message = dict(action=action, stage=stage, profile=profile, lab=args.lab, bootstrap=bootstrap,
                           code=revision, owner=digest(capability.encode()), approval=getattr(args, "approve_plan", None))
            return probe(state, temp, modules, profile, message, user)

        user = "root" if stage == "prepare" else "ops"
        current = request("show", user)
        if not mutate or current.get("exit_code") or current["reason_code"] == "NO_OP":
            return current
        require(current["plan_id"] == args.approve_plan, "PLAN_CHANGED")
        binary = tools()
        check_key(state / "admin", profile["admin_key"])
        if stage == "secure":
            require(bootstrap_key(state, profile) == bootstrap, "BOOTSTRAP_KEY")
        claim = request("claim", user)
        if claim["reason_code"] != "CLAIMED":
            return claim
        failure = play(binary, stage, profile, state, temp, capability, revision)
        if failure:
            return failure
        if stage == "secure":
            deny_bootstrap(state, temp, profile, bootstrap)
        return request("finish", "ops")


def command(args):
    return reply("worker", lambda: execute(args))
