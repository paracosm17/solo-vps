"""Controller for the disposable two-guest lab. Only local QMP + pinned loopback SSH."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess as sp
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from scripts import solo_lab as lab
from archive_source import UPSTREAM, local_origin

BASE = "d19f2c2458ae6fb57ed8db0a37a2ff4d1d58b5c0"
HOME = Path(os.environ["LAB"])
os.umask(0o077)
lab.private(HOME)
lab.require((HOME / ".own-lab").is_file() and HOME.name.startswith("solo-p2."), "lab directory")
NODES = ("prod", "edge")


def work(node):
    lab.require(node in NODES, "role")
    return HOME / node


def token(node):
    return (lab.owned(work(node)) / "owner").read_text()


def port(node, tls=False):
    return (28440 if tls else 28220) + NODES.index(node)


def recorded_accelerator(w):
    profile = w / "accelerator"
    if not os.path.lexists(profile):
        return "kvm"  # Earlier pair labs launched exclusively on KVM.
    lab.require(not profile.is_symlink() and profile.is_file(), "invalid lab accelerator record")
    return profile.read_text()


def machine(node, routing, expansion):
    """Emulation is for one disposable guest at a time, never a topology or benchmark."""
    accel, cpu, _ = lab.acceleration_options()
    if accel == "tcg":
        lab.require(node == "prod" and not routing and not expansion
                    and os.environ.get("SOLO_LAB_SMALL_PAIR") == "1"
                    and os.environ.get("SOLO_LAB_SMALL_MINI") != "1"
                    and not any(os.path.lexists(HOME / role) for role in ("edge", "extra", "probe")),
                    "TCG requires one small, isolated prod guest")
    elif node != "prod" and os.path.lexists(HOME / "prod"):
        primary = lab.owned(HOME / "prod")
        lab.require(recorded_accelerator(primary) == "kvm", "Topology requires a KVM primary")
        if not lab.stopped(primary):
            lab.require(lab.accelerator(primary) == "kvm", "Topology requires a live KVM primary")
    return accel, cpu


def start(node, base, *, routing=False, expansion=False):
    lab.require(not expansion or (node in ("prod", "extra") and not routing), "worker lab network")
    lab.require(node != "extra" or expansion, "extra worker needs a dedicated link")
    accel, _ = machine(node, routing, expansion)
    root = work(node)
    root.mkdir(mode=0o700)
    w = root / "current"
    w.mkdir()
    name = "svlab-" + secrets.token_hex(8)
    (w / "owner").write_text(name)
    (w / "accelerator").write_text(accel)
    (root / ".guest").write_text(f"{w.stat().st_dev}:{w.stat().st_ino}:{name}")
    lab.seed(w, name)
    lab.proof.generate_key(w / "admin", "disposable-admin")
    if node == "edge" or expansion:
        cfg = w / "network-config"
        net = json.loads(cfg.read_text())
        links = net["ethernets"]
        if node == "prod":
            links["extra"] = {"match": {"macaddress": "52:54:00:57:13:02"}, "optional": True,
                              "addresses": ["192.168.246.2/30"]}
        else:
            mac = "52:54:00:57:14:" if node == "extra" else "52:54:00:57:12:"
            links["wan"]["match"]["macaddress"] = mac + "01"
            links["lab"]["match"]["macaddress"] = mac + "02"
            links["lab"]["addresses"] = [("192.168.246.1" if node == "extra" else "192.168.247.1") + "/30"]
        cfg.write_text(json.dumps(net))
        (w / "seed.iso").unlink()
        lab.run("cloud-localds", "--network-config=network-config", "seed.iso", "user-data", "meta-data", cwd=w)
    lab.run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", base, "os.qcow2", "50G", cwd=w)
    launch(node, routing=routing, expansion=expansion)


def launch(node, *, routing=False, before_start=None, expansion=False):
    lab.require(not expansion or (node in ("prod", "extra") and not routing), "unexpected links")
    lab.require(node != "extra" or expansion, "missing extra link")
    w = lab.owned(work(node))
    accel, cpu = machine(node, routing, expansion)
    lab.require(accel == recorded_accelerator(w), "The original lab accelerator is required")
    name = token(node)
    edge = node == "edge"
    lab.require(lab.stopped(w), "guest already running")
    mac = "52:54:00:57:12:" if edge else "52:54:00:57:11:"
    if node == "extra":
        mac = "52:54:00:57:14:"
    links = []
    if node not in ("probe", "extra"):
        links.extend(["-netdev", "stream,id=lab,addr.type=unix,addr.path=" + str(HOME / "pair.sock")
                      + (",server=off" if edge else ",server=on"),
                      "-device", "virtio-net-pci,netdev=lab,mac=" + mac + "02"])
    if expansion:
        endpoint = "server=on" if node == "prod" else "server=off"
        prefix = "13" if node == "prod" else "14"
        links.extend(["-netdev", f"stream,id=extra,addr.type=unix,addr.path={HOME}/extra.sock,{endpoint}",
                      "-device", f"virtio-net-pci,netdev=extra,mac=52:54:00:57:{prefix}:02"])
    if routing:
        for i, peer in enumerate(("edge", "prod")):
            if node in (peer, "probe"):
                endpoint = "server=on" if node == peer else "server=off"
                suffix = "01" if node == peer else "02"
                links.extend(["-netdev", f"stream,id={peer},addr.type=unix,addr.path={HOME}/{peer}.sock,{endpoint}",
                              "-device", f"virtio-net-pci,netdev={peer},mac=52:54:00:57:2{i}:{suffix}"])
    memory = {"prod": "4096" if expansion else "6144", "edge": "2304", "extra": "2304", "probe": "1536"}
    if os.environ.get("SOLO_LAB_SMALL_PAIR") == "1":
        lab.require(node in ("prod", "edge") and not routing and not expansion, "two guests only")
        memory = {"prod": "3072", "edge": "1536"}
    if os.environ.get("SOLO_LAB_SMALL_MINI") == "1":
        lab.require(node in ("prod", "edge", "probe") and routing and not expansion, "dedicated Mini lab")
        memory = {"prod": "2816", "edge": "896", "probe": "896"}
    if before_start is not None:
        before_start()
    lab.run("qemu-system-x86_64", "-name", name, "-machine", "q35,accel=" + accel, "-cpu", cpu,
            "-smp", "4" if node == "prod" else "2", "-m", memory[node],
            # Debian's generic image can loop in GRUB without a video device.
            # Keep the emulated adapter, with no display server or GUI.
            "-display", "none", "-monitor", "none", "-nodefaults", "-vga", "std",
            "-drive", "file=os.qcow2,if=virtio,format=qcow2",
            "-drive", "file=seed.iso,if=virtio,format=raw,readonly=on",
            "-netdev", f"user,id=wan,ipv6=off,hostfwd=tcp:127.0.0.1:{port(node)}-:22,"
            f"hostfwd=tcp:127.0.0.1:{port(node, True)}-:443",
            "-device", "virtio-net-pci,netdev=wan,mac=" + mac + "01",
            *links,
            *lab.reporting_device(),
            "-chardev", "socket,id=console,path=console,server=on,wait=off,logfile=serial.log",
            "-serial", "chardev:console", "-qmp", "unix:qmp,server=on,wait=off",
            "-pidfile", "qemu.pid", "-daemonize", cwd=w)
    lab.require(lab.monitor(w, "query-status")["running"], "not running")
    print("BOOT", node, "QEMU/" + lab.accelerator(w).upper())


def pin(node):
    w = lab.owned(work(node))
    for _ in range(1800 if lab.accelerator(w) == "tcg" else 180):
        match = lab.FINGERPRINT.search((w / "serial.log").read_text(errors="replace"))
        if match:
            lab.require(match[1] == token(node), "serial owner")
            line = lab.output("ssh-keyscan", "-T", "10", "-p", str(port(node)), "-t", "ed25519", "127.0.0.1")
            fingerprint = lab.output("ssh-keygen", "-lf", "-", input=line + "\n").split()[1]
            lab.require(match[2] == fingerprint, "serial pin")
            path = w / "pins"
            if path.exists():
                lab.require(path.read_text() == line + "\n", "pin changed")
            else:
                path.write_text(line + "\n")
            print("PIN", node)
            return
        time.sleep(1)
    raise RuntimeError("serial timeout")


def invoke(node, command, data=b"", *, root=False, timeout=1800, check=True):
    w = lab.owned(work(node))
    lab.require(lab.monitor(w, "query-status")["running"], "stopped")
    stamp = "test \"$(cat /root/.solo-vps-disposable-clean-target)\" = " + token(node)
    prefix = "" if root else "sudo -n "
    # A failed guard must also stop multiline scripts and later shell lists.
    cmd = prefix + "sh -c '" + stamp + "' || exit 91\n" + command
    proc = sp.run(["ssh", "-F", "/dev/null", "-p", str(port(node)), "-T", "-oBatchMode=yes",
                   "-oIdentitiesOnly=yes", "-oIdentityAgent=none", "-oStrictHostKeyChecking=yes",
                   "-oGlobalKnownHostsFile=/dev/null", "-oUserKnownHostsFile=" + str(w / "pins"),
                   "-oConnectTimeout=10", "-i", str(w / ("bootstrap" if root else "admin")),
                   ("root" if root else "ops") + "@127.0.0.1", cmd],
                  input=data, capture_output=True, timeout=timeout)
    if check and proc.returncode:
        (w / "error").write_bytes(proc.stdout[-2048:] + proc.stderr[-4096:])
        raise RuntimeError(f"{node} failed {proc.returncode} (private diagnostic)")
    return proc


def login(node):
    lab.require(invoke(node, "sudo -n true && id -un").stdout.strip() == b"ops", "admin")
    p = invoke(node, "true", root=True, check=False)
    lab.require(p.returncode == 255 and b"Permission denied" in p.stderr, "root access")
    print("PASS", node, "fresh ops sudo and root denied")


def setup(stage, expected):
    w = lab.owned(work("prod"))
    request = dict(commit=BASE, host=lab.GUEST, admin="ops", domain="panel.solo.test",
                   public_key=(w / "admin.pub").read_text().strip(), recovery=True, stage=stage,
                   login_proved=stage != "prepare")
    root = stage in ("prepare", "secure")
    cmd = ("" if root else "sudo -n ") + "/usr/bin/python3 -IB /opt/solo-lab/tests/lab_guided.py "
    out = invoke("prod", cmd + token("prod") + " setup", json.dumps(request).encode(),
                 root=root, timeout=3600).stdout.decode().strip()
    lab.require(out == expected, "unexpected setup stage")
    print("PASS", stage, out)


def fixture(*actions):
    lab.require(all(re.fullmatch("[a-z-]+", name) for name in actions), "fixture")
    result = invoke("prod", "sudo -n /usr/bin/python3 -IBu /opt/solo-lab/tests/lab_guest.py " +
                    token("prod") + " " + " ".join(actions))
    print("PASS fixture", *actions)


def source(bundle=None, *, local_pack=False):
    lab.require(lab.output("git", "rev-parse", "--verify", BASE + "^{commit}", cwd=ROOT) == BASE,
                "fetch the qualified baseline first")
    fetch = f"git -c http.followRedirects=false fetch -q --depth 1 --no-tags origin {BASE}"
    if local_pack:
        from v22_agent import pack, revision
        lab.require(bundle is None and BASE == revision(), "clean lab checkout required")
        invoke("prod", "umask 077; set -C; cat > /root/lab-source.tar", pack(BASE), root=True)
        fetch = f"""tar --no-same-owner -xf /root/lab-source.tar -C .git
git fsck --strict --no-progress {BASE}
rm /root/lab-source.tar"""
    elif bundle is not None:
        lab.require(bundle.parent == HOME and not bundle.is_symlink() and bundle.is_file(), "lab bundle")
        invoke("prod", "umask 077; set -C; cat > /root/lab.bundle", bundle.read_bytes(), root=True)
        fetch = "git fetch -q --no-tags /root/lab.bundle HEAD && rm /root/lab.bundle"
    print("install single via guided setup")
    invoke("prod", f"""set -eu
umask 077
export DEBIAN_FRONTEND=noninteractive GIT_TERMINAL_PROMPT=0
apt-get -qq -o Acquire::Retries=3 update
apt-get -y --no-install-recommends install make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
mkdir /root/solo-vps
cd /root/solo-vps
git init -q
git remote add origin {UPSTREAM}
{fetch}
git checkout -q --detach {BASE}
test "$(git rev-parse HEAD)" = {BASE}
if ! grep -Fxq 'REPOSITORY_ID = 1385408074' scripts/operator_release.py; then
    {local_origin(".")}
fi
dirty=$(git status --porcelain --ignored)
test -z "$dirty"
install -d -m 0700 /opt/solo-lab
git archive HEAD scripts ansible config tests/lab_guest.py tests/lab_guided.py | tar xf - -C /opt/solo-lab
""", root=True)
    check = invoke("prod", "cd /root/solo-vps && (bin/solo-vps setup --check --json || test $? = 2)", root=True)
    lab.require(json.loads(check.stdout)["reason_code"] == "ADDRESS", "address guard")


def provision(*, replacement=False, bundle=None, local_pack=False):
    source(bundle, local_pack=local_pack)
    setup("prepare", "APPLIED")
    invoke("prod", "sudo -n true")
    setup("secure", "SECURED")
    login("prod")
    setup("platform", "PLATFORM_READY")
    fixture("empty" if replacement else "owner", "proxy", "route", "sentinel")
    setup("verify", "DASHBOARD_READY")
    if not replacement:
        fixture("application")


if __name__ == "__main__":
    action, = sys.argv[1:]
    if action == "boot":
        base, digest = lab.image(HOME, "24.04")
        print(digest)
        for node in NODES:
            start(node, base)
    elif action == "single":
        for node in NODES:
            pin(node)
        provision()
    elif action == "destroy":
        for node in reversed(NODES):
            if work(node).exists() and (work(node) / ".guest").exists():
                lab.destroy(work(node))
    else:
        raise SystemExit(2)
