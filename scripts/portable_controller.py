"""Pin, compare and advance one direction under the owner's exclusive window."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from scripts import portable_init, portable_model as model
from scripts.existing_common import Stop, decode, digest, encode, lock, publish, read, require, same_directory, save, workspace
from scripts.operator_worker import ENV, OPTIONS, check_key

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("existing_common", "node_inventory", "worker_model", "portable_model", "portable_init",
           "portable_files", "portable_database", "portable_service", "portable_target")
REMOTE = """import json,sys,types,subprocess
files, req = json.load(sys.stdin)
modules = sys.modules["scripts"] = types.ModuleType("scripts")
for name, code in files:
    module = sys.modules["scripts."+name] = types.ModuleType("scripts."+name)
    if name.startswith("solo_vps_"):
        sys.modules[name] = module
    module.__file__ = "/run/solo-transfer/scripts/"+name+".py"
    setattr(modules, name, module)
    exec(compile(code,name+".py","exec"), module.__dict__)
try:
    out = {"result":modules.portable_target.handle(req,modules.solo_vps_stable)}
except modules.existing_common.Stop as e:
    out = {"stop":str(e)}
except (OSError,ValueError,TypeError,KeyError,IndexError,subprocess.SubprocessError):
    out = {"stop":"CHECK_SERVICE"}
sys.stdout.buffer.write(modules.existing_common.encode(out))
"""


def sources():
    modules = [(name, (ROOT / "scripts" / (name + ".py")).read_text()) for name in MODULES]
    for name in ("solo_vps_guard", "solo_vps_setup", "solo_vps_stable"):
        modules.append((name, (ROOT / "ansible/module_utils" / (name + ".py")).read_text()))
    raw = [portable_init.templates(v) for v in (True, False)]
    expected = {key: [digest(row[key]) for row in raw] for key in raw[0]}
    code = digest(encode([modules, expected, digest(Path(__file__).read_bytes()),
                          digest((ROOT / "scripts/operator_migrate.py").read_bytes()), OPTIONS]))
    return modules, expected, code


def age(recipient, data):
    encrypted = subprocess.run(["/usr/bin/age", "-r", recipient], input=data, capture_output=True, timeout=120, env=ENV)
    require(encrypted.returncode == 0 and encrypted.stdout.startswith(b"age-encryption.org/v1\n"), "AGE_FAILED")
    return encrypted.stdout


def archive(state, op, proof, *, data=None, spec=None):
    folder = state / ("transfer-" + op)
    if data is not None and not os.path.lexists(folder):
        package = dict(schema=model.FORMAT, operation=op, proof=proof, app=spec["app"],
                       image=spec["image"], postgres=spec["postgres"], data=data)
        ciphertext = age(spec["recipient"], encode(package))
        receipt = dict(operation=op, proof=proof, sha256=digest(ciphertext))
        with tempfile.TemporaryDirectory(prefix=".incomplete-", dir=state) as temp:
            stage = Path(temp) / "transfer"
            stage.mkdir(mode=0o700)
            save(stage / "data.age", ciphertext)
            save(stage / "receipt.json", encode(receipt))
            publish(stage, folder)
            portable_init.sync(state)
    require(os.path.lexists(folder), "ARCHIVE_REQUIRED")
    receipt = decode(read(folder / "receipt.json"))
    sha = digest(read(folder / "data.age", 2 * model.LIMIT))
    require(receipt == dict(operation=op, proof=proof, sha256=sha), "ARCHIVE_DRIFT")
    portable_init.sync(state)
    return sha


class Session:
    def __init__(self, args, state, fd, temp):
        self.args, self.state, self.fd = args, state, fd
        self.temp = temp
        self.raw = read(state / "profile.json")
        self.spec = model.profile(decode(self.raw), args.lab)
        self.modules, self.templates, self.code = sources()
        self.keys = {}
        for side in ("source", "target"):
            self.keys[side] = check_key(state / side)
            save(temp / side, ("solo-worker " + self.spec[side]["ssh_host_key"] + "\n").encode())

    def call(self, side, action, **request):
        same_directory(self.state, self.fd)
        require(read(self.state / "profile.json") == self.raw, "PROFILE_CHANGED")
        key = self.state / side
        require(check_key(key) == self.keys[side], "KEY_CHANGED")
        host = self.spec[side]
        req = dict(request, profile=self.spec, side=side, action=action, templates=self.templates)
        argv = ["/usr/bin/ssh", *OPTIONS, "-oUserKnownHostsFile=" + str(self.temp / side),
                "-p", str(host["port"]), "-T", "-i", key, "ops@" + host["host"],
                "test \"$(id -un)\" = ops && sudo -n /usr/bin/python3 -IBc " + shlex.quote(REMOTE)]
        try:
            result = subprocess.run(argv, input=encode([self.modules, req]), capture_output=True, timeout=600, env=ENV)
        except subprocess.TimeoutExpired:
            raise Stop("OUTCOME_UNKNOWN") from None
        require(result.returncode == 0, "PINNED_ACCESS_FAILED" if action == "observe" else "OUTCOME_UNKNOWN")
        doc = decode(result.stdout)
        if "stop" in doc:
            require(re.fullmatch("[A-Z0-9_]{1,48}", doc["stop"]), "CHECK_SERVICE")
            raise Stop(doc["stop"])
        return doc["result"]


def observe(session):
    pair = [session.call(side, "observe") for side in ("source", "target")]
    require(pair[0]["command"] == pair[1]["command"], "COMMAND_DRIFT")
    op = model.operation(session.spec, session.code, *pair)
    phase = model.progress(*pair, op)
    return op, phase, pair


def perform(session, action, op, pair):
    def mutate(index, verb, **kwargs):
        side = ("source", "target")[index]
        pair[index] = session.call(side, verb, operation=op, expected=pair[index], **kwargs)
        require(pair[index]["ticket"]["operation"] == op, "OPERATION_DRIFT")

    changes = 0
    for _ in range(6):
        phase = model.progress(*pair, op)
        if phase == model.STEPS[action][-1]:
            return changes
        if action == "stage":
            if phase == "PLANNED":
                mutate(1, "reserve")
            elif phase == "RESERVED":
                mutate(0, "close")
            elif phase == "CLOSING":
                mutate(0, "freeze")
            elif phase == "COPYING":
                data = session.call("source", "export", operation=op, expected=pair[0])
                proof = pair[0]["ticket"]["proof"]
                require(data["proof"] == proof, "DATA_DRIFT")
                archive(session.state, op, proof, data=data, spec=session.spec)
                mutate(1, "restore", proof=proof, data=data)
            else:
                raise Stop("DIRECTION_LOCKED")
        elif action == "activate":
            if phase == "STAGED":
                mutate(0, "release")
            elif phase == "RELEASED":
                mutate(1, "accept")
            elif phase == "OPENING":
                mutate(1, "start")
            else:
                raise Stop("DIRECTION_LOCKED")
        elif action == "return":
            if phase == "RESERVED":
                mutate(0, "withdraw")
            elif phase == "WITHDRAWING":
                mutate(1, "abandon", proof=pair[0]["ticket"]["proof"])
            elif phase in ("CLOSING", "COPYING", "STAGED"):
                mutate(0, "cancel")
            elif phase == "RETURNING" and pair[1]["ticket"]["phase"] != "CANCELLED":
                mutate(1, "abandon", proof=pair[0]["ticket"]["proof"])
            elif phase == "RETURNING":
                mutate(0, "reopen")
            else:
                raise Stop("DIRECTION_LOCKED")
        changes += 1
    raise Stop("CHECK_RECEIPTS")


def diagnostics(session, failure):
    rows, ids = {}, []
    for side in ("source", "target"):
        try:
            receipt = model.validate(session.call(side, "receipt"))
            rows[side] = receipt["phase"]
            ids.append(receipt["operation"])
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            rows[side] = "UNKNOWN"
    committed = (len(ids) == 2 and ids[0] == ids[1] != model.ZERO and rows["source"] == "RELEASED"
                 and rows["target"] in ("STAGED", "OPENING", "ACTIVE"))
    return dict(reason_code=failure, phase="UNVERIFIED", receipts=rows,
                direction="FORWARD_ONLY" if committed else "CHECK_REQUIRED",
                return_authorized=False, interrupted_access="UNKNOWN", changes=0,
                live_probe=True, public_handoff=False, exit_code=2)


def replace_archive(session, op, phase, pair, base):
    source = pair[0]
    require(source["ticket"]["phase"] in ("FROZEN", "RELEASED"), "FENCED_COPY_REQUIRED")
    state = session.state
    proof = source["ticket"]["proof"]
    complete = os.path.lexists(state / ("transfer-" + op))
    if complete:
        base["archive_sha256"] = archive(state, op, proof)
    plan = digest(encode(["archive", phase, op, pair, complete]))
    if session.args.action == "archive-plan":
        return dict(base, reason_code="NO_OP" if complete else "ARCHIVE", plan_id=plan, changes=int(not complete))
    require(session.args.approve_plan == plan, "PLAN_CHANGED")
    if complete:
        return dict(base, reason_code="NO_OP", changes=0)
    data = session.call("source", "export", operation=op, expected=source)
    sha = archive(state, op, proof, data=data, spec=session.spec)
    return dict(base, reason_code="ARCHIVED", changes=1, archive_sha256=sha)


def workflow(session):
    args = session.args
    try:
        op, phase, pair = observe(session)
    except Stop as error:
        if args.action == "status":
            return diagnostics(session, str(error))
        raise
    action = args.action.removesuffix("-plan")
    forward = phase in ("RELEASED", "OPENING", "PRIVATE_READY")
    base = dict(operation=op, live_probe=True, lab=args.lab, public_handoff=False, phase=phase,
                direction="FORWARD_ONLY" if forward else "NOT_RELEASED")
    if args.action == "status" or args.action.endswith("-plan"):
        for side, row in zip(("source", "target"), pair):
            if "grants" in row:
                base["interrupted_access"] = dict(side=side, **row["grants"])
    if action == "archive":
        return replace_archive(session, op, phase, pair, base)
    if action == "stage" and phase in ("PLANNED", "RESERVED"):
        require(not pair[0]["empty"], "EMPTY_SOURCE")
    if action != "return" and (phase == "STAGED" or forward):
        try:
            base["archive_sha256"] = archive(session.state, op, pair[0]["ticket"]["proof"])
        except (OSError, ValueError) as error:
            if action != "status":
                raise
            return dict(base, reason_code=str(error) if isinstance(error, Stop) else "ARCHIVE_DRIFT",
                        changes=0, exit_code=2)
    if action == "status":
        return dict(base, reason_code=phase, changes=0)
    plan, complete = model.decision(action, op, phase, pair)
    if args.action.endswith("-plan"):
        if action == "stage" and not complete:
            age(session.spec["recipient"], b"recipient probe")
        return dict(base, plan_id=plan, changes=int(not complete), reason_code="NO_OP" if complete else action.upper())
    require(plan == args.approve_plan, "PLAN_CHANGED")
    if complete:
        return dict(base, reason_code="NO_OP", changes=0)
    steps = perform(session, action, op, list(pair))
    fresh, result, after = observe(session)
    require(fresh == op and result == model.STEPS[action][-1], "CHECK_RECEIPTS")
    if result in ("STAGED", "PRIVATE_READY"):
        base["archive_sha256"] = archive(session.state, op, after[0]["ticket"]["proof"])
    return dict(base, phase=result, reason_code=result, changes=1, steps=steps,
                direction="FORWARD_ONLY" if result == "PRIVATE_READY" else "NOT_RELEASED")


def execute(args):
    state = workspace(args.state, "solo-migration")
    with lock(state) as fd, tempfile.TemporaryDirectory(dir="/tmp", prefix="solo-portable-") as temp:
        return workflow(Session(args, state, fd, Path(temp)))
