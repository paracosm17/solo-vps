"""Private, single-guest test lab. Runs as an unprivileged Linux user."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time

from scripts import prove_disposable_clean_target as proof

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ("26.04", "24.04")
# Keep --ubuntu specific to Ubuntu. Debian uses a dated generic image and
# its own pin, never a mutable latest.
PLATFORMS = (*VERSIONS, "13")
DEBIAN_BUILD = "20261217-2695"
DEBIAN_IMAGE = f"debian-13-generic-amd64-{DEBIAN_BUILD}.qcow2"
DEBIAN_SHA512 = ("9f1a8c1fbca490070086a4c815400a9e6da6815aabe14cc855f295177feb51b4"
                 "d24eb88beeafcd8979231f7b0571b03cea264aa4a1c4eb8e18fcbcf8fb953c96")
TAP = "svlab0"
GUEST = proof.LAB_GUEST
KEYRING = "/usr/share/keyrings/ubuntu-cloudimage-keyring.gpg"
ID = re.compile(r"svlab-[0-9a-f]{16}")
FINGERPRINT = re.compile(r"SVLAB-READY (svlab-[0-9a-f]{16}) (SHA256:[A-Za-z0-9+/]{43})")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def private(path):
    info = path.lstat()
    require(path.absolute() == path.resolve() and stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
            "Use a private, owned directory without symbolic links.")
    return path


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def controller_env():
    tools = Path(os.environ["SOLO_VPS_DATA_DIR"]).absolute()
    require(re.fullmatch(r"[/a-zA-Z0-9_.+-]+", str(tools)), "Unsafe QA path.")
    return dict(HOME=str(Path.home()), PATH=os.environ["PATH"], LANG="C.UTF-8",
                PYTHONDONTWRITEBYTECODE="1", SOLO_VPS_DATA_DIR=str(tools))


def output(*cmd, **kwargs):
    return run(*cmd, capture_output=True, text=True, **kwargs).stdout.strip()


def system_field(version):
    require(version in PLATFORMS, "Unsupported lab release.")
    return {"debian" if version == "13" else "ubuntu": version}


def matches_system(record, version):
    return {k: record[k] for k in ("ubuntu", "debian") if k in record} == system_field(version)


def image(root, version):
    system_field(version)
    parent = root / "images"
    parent.mkdir(exist_ok=True)
    folder = private(parent) / version
    folder.mkdir(exist_ok=True)
    private(folder)
    if version == "13":
        url = f"https://cdimage.debian.org/images/cloud/trixie/{DEBIAN_BUILD}/"
        name = DEBIAN_IMAGE
    else:
        url = f"https://cloud-images.ubuntu.com/releases/{version}/release/"
        name = f"ubuntu-{version}-server-cloudimg-amd64.img"

    def obtain(filename):
        dest = folder / filename
        if not os.path.lexists(dest):
            addr = url + filename
            with tempfile.TemporaryDirectory(dir=folder) as staging:
                tmp = Path(staging) / filename
                with tmp.open("xb") as file:
                    run("curl", "-qfsSL", "--proto", "=https", "--retry", "2", "--max-time", "1200",
                        addr, stdout=file)
                os.link(tmp, dest)
        info = dest.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid(),
                "Invalid image cache.")
        return dest

    if version == "13":
        manifest = obtain("SHA512SUMS")
        entries = [s[:128] for s in manifest.read_text().splitlines()
                   if re.fullmatch(r"[a-f0-9]{128} [ *]" + re.escape(name), s)]
        require(entries == [DEBIAN_SHA512], "Unexpected Debian image manifest.")
        disk = obtain(name)
        sha512, sha256 = hashlib.sha512(), hashlib.sha256()
        with disk.open("rb") as file:
            while block := file.read(1024 * 1024):
                sha512.update(block)
                sha256.update(block)
        require(sha512.hexdigest() == DEBIAN_SHA512, "Cloud image digest mismatch.")
        disk.chmod(0o400)
        return disk, sha256.hexdigest()

    manifest = obtain("SHA256SUMS")
    run("gpgv", "--keyring", KEYRING, obtain("SHA256SUMS.gpg"), manifest, capture_output=True)
    entries = [s[:64] for s in manifest.read_text().splitlines()
               if re.fullmatch(r"[a-f0-9]{64} [ *]" + re.escape(name), s)]
    require(len(entries) == 1, "Expected one signed cloud image entry.")
    disk = obtain(name)
    with disk.open("rb") as file:
        require(hashlib.file_digest(file, "sha256").hexdigest() == entries[0], "Cloud image digest mismatch.")
    disk.chmod(0o400)
    return disk, entries[0]


def network():
    link = Path("/sys/class/net") / TAP
    require((link / "ifalias").read_text().strip() == "solo-vps-disposable-lab"
            and not (link / "master").exists()
            and Path(f"/proc/sys/net/ipv4/conf/{TAP}/forwarding").read_text().strip() == "0",
            "Use a dedicated, unbridged lab TAP without forwarding.")
    routes = json.loads(output("ip", "-j", "route", "get", GUEST))
    require(len(routes) == 1 and routes[0].get("dev") == TAP and not routes[0].get("gateway")
            and routes[0].get("prefsrc") == "192.168.247.1", "Unexpected guest route.")


def seed(work, token):
    _, _, key = proof.generate_key(work / "bootstrap", "disposable-bootstrap")
    config = {
        "disable_root": False, "ssh_pwauth": False, "ssh_deletekeys": True,
        "users": [{"name": "root", "lock_passwd": True, "ssh_authorized_keys": [key]}],
        "write_files": [{"path": proof.MARKER_PATH, "owner": "root:root",
                         "permissions": "0600", "content": token + "\n"}],
        "runcmd": [f"echo SVLAB-READY {token} $(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub "
                   "-E sha256 | cut -d' ' -f2) >/dev/ttyS0"],
    }
    nics = {"version": 2, "ethernets": {
        "wan": {"match": {"macaddress": "52:54:00:57:11:01"}, "dhcp4": True, "dhcp6": False},
        "lab": {"match": {"macaddress": "52:54:00:57:11:02"}, "addresses": [GUEST + "/30"]}}}
    (work / "user-data").write_text("#cloud-config\n" + json.dumps(config))
    (work / "network-config").write_text(json.dumps(nics))
    (work / "meta-data").write_text(json.dumps({"instance-id": token, "local-hostname": "solo-lab"}))
    run("cloud-localds", "--network-config=network-config", "seed.iso", "user-data", "meta-data", cwd=work)


def monitor(work, command, *, before_command=None):
    """Check the guest name over the private QMP socket before sending any command."""
    token = (private(work) / "owner").read_text()
    require(ID.fullmatch(token), "Unknown lab owner.")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(str(work / "qmp"))
        with client.makefile("rb") as stream:
            require("QMP" in json.loads(stream.readline()), "Expected QMP.")

            def request(name):
                client.sendall(json.dumps({"execute": name}).encode() + b"\n")
                while True:
                    response = json.loads(stream.readline())
                    if "event" not in response:
                        return response["return"]

            request("qmp_capabilities")
            require(request("query-name").get("name") == token, "Wrong VM owner.")
            if before_command is not None:
                before_command()
            return request(command)


def owned(root):
    work = private(root / "current")
    record = root / ".guest"
    token = (work / "owner").read_text()
    info = work.stat()
    require(ID.fullmatch(token) and not record.is_symlink()
            and record.read_text() == f"{info.st_dev}:{info.st_ino}:{token}",
            "No matching VM creation record.")
    return work


def accelerator(work):
    """Distinguish the requested software emulator from a real KVM run."""
    expected = (work / "accelerator").read_text() if (work / "accelerator").exists() else "kvm"
    require(expected in ("kvm", "tcg"), "Unknown lab accelerator.")
    require(monitor(work, "query-kvm").get("enabled") is (expected == "kvm"),
            "The live accelerator differs from the lab profile.")
    return expected


def evidence(root, step, *, archive_sha256=None):
    """Retain only completed steps and their provenance outside disposable overlays."""
    if step == "test-postcheck":
        require(isinstance(archive_sha256, str) and re.fullmatch("[a-f0-9]{64}", archive_sha256),
                "Missing checked export digest.")
    else:
        require(archive_sha256 is None, "Unexpected archive witness.")
    work = owned(root)
    results = root / "results"
    results.mkdir(mode=0o700, exist_ok=True)
    folder = private(results) / (work / "owner").read_text()
    folder.mkdir(mode=0o700, exist_ok=True)
    path = private(folder) / "lab.jsonl"
    row = dict(guest="QEMU/" + accelerator(work).upper(), address_scope="private TAP", ssh_pin="serial console",
               **system_field((work / "version").read_text()), cloud_image_sha256=(work / "image-sha256").read_text(),
               step=step, completed_utc=proof.now_utc(), source=proof.tree_fingerprint(ROOT))
    if (work / "commit").exists():
        row.update(guided_commit=(work / "commit").read_text(), address_adapter=True)
    if (work / "platform-source").exists():
        row.update(platform_source=(work / "platform-source").read_text())
    if step == "test-install":
        row.update(core_sha256=hashlib.sha256((folder / "clean-target-evidence.json").read_bytes()).hexdigest())
    if step == "test-postcheck":
        row.update(archive_sha256=archive_sha256)
    with path.open("a") as stream:
        stream.write(json.dumps(row, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def reporting_device():
    """Let a guest return unused pages without changing its configured RAM."""
    if os.environ.get("SOLO_LAB_PAGE_REPORTING") == "1":
        return ("-device", "virtio-balloon-pci,free-page-reporting=on")
    return ()


def acceleration_options():
    mode = os.environ.get("SOLO_LAB_TCG", "0")
    require(mode in ("0", "1"), "Use SOLO_LAB_TCG=1 for software emulation or unset it for KVM.")
    if mode == "1":
        return "tcg", "max", 900
    require(os.access("/dev/kvm", os.R_OK | os.W_OK), "KVM access required for the lab process.")
    return "kvm", "host", 120


def create(root, version, *, memory_mib=6144):
    require(memory_mib in (3072, 3584, 4096, 6144), "Unsupported guest memory.")
    work = root / "current"
    require(not os.path.lexists(work) and not os.path.lexists(root / ".guest"),
            "A lab already exists. Inspect it before destroying it.")
    network()
    accel, cpu, attempts = acceleration_options()
    base, digest = image(root, version)
    work.mkdir(mode=0o700)
    token = "svlab-" + secrets.token_hex(8)
    (work / "owner").write_text(token)
    info = work.stat()
    with (root / ".guest").open("x") as record:
        record.write(f"{info.st_dev}:{info.st_ino}:{token}")
    (work / "version").write_text(version)
    (work / "accelerator").write_text(accel)
    (work / "image-sha256").write_text(digest)
    device = reporting_device()
    (work / "page-reporting").write_text("1" if device else "0")
    seed(work, token)
    run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", base, work / "os.qcow2", "50G")
    run("qemu-system-x86_64", "-name", token, "-machine", "q35,accel=" + accel, "-cpu", cpu,
        "-smp", "4", "-m", str(memory_mib), "-display", "none", "-monitor", "none",
        "-drive", "file=os.qcow2,if=virtio,format=qcow2",
        "-drive", "file=seed.iso,if=virtio,format=raw,readonly=on",
        "-netdev", "user,id=wan,ipv6=off", "-device", "virtio-net-pci,netdev=wan,mac=52:54:00:57:11:01",
        "-netdev", f"tap,id=lab,ifname={TAP},script=no,downscript=no",
        "-device", "virtio-net-pci,netdev=lab,mac=52:54:00:57:11:02",
        *device,
        "-chardev", "socket,id=console,path=console,server=on,wait=off,logfile=serial.log",
        "-serial", "chardev:console", "-qmp", "unix:qmp,server=on,wait=off",
        "-pidfile", "qemu.pid", "-daemonize", cwd=work)
    require(monitor(work, "query-status")["running"], "Guest did not start.")
    require(accelerator(work) == accel, "Guest accelerator changed.")
    distro = next(iter(system_field(version)))
    print(f"Booting {distro.title()} {version} with a verified base and private serial console.", flush=True)
    for _ in range(attempts):
        match = FINGERPRINT.search((work / "serial.log").read_text(errors="replace"))
        if match and match[1] == token:
            (work / "fingerprint").write_text(match[2])
            proof.ssh_keyscan(GUEST, match[2], work / "known_hosts")
            os_id = output(*proof.ssh_command(work / "bootstrap", work / "known_hosts", "root", GUEST,
                                              '. /etc/os-release; echo "$ID $VERSION_ID"'))
            require(os_id == f"{distro} {version}", "Guest OS mismatch.")
            evidence(root, "boot")
            print(f"PASS {distro.title()} {version} boot and console-pinned SSH.")
            return
        time.sleep(2)
    raise ValueError("Guest readiness timeout. Inspect the private console.")


def core(root):
    work = owned(root)
    network()
    require(monitor(work, "query-status")["running"], "Guest stopped.")
    token = (work / "owner").read_text()
    options = ["--tcg-lab"] if accelerator(work) == "tcg" else []
    run(sys.executable, "-IB", ROOT / "scripts/prove_disposable_clean_target.py", "--root", ROOT,
        "--target", GUEST, "--target-id", token, "--bootstrap-user", "root", "--admin-user", "ops",
        "--bootstrap-identity", work / "bootstrap", "--host-key-sha256", (work / "fingerprint").read_text(),
        "--confirm", proof.CONFIRMATION, "--provider-recovery-confirm", proof.PROVIDER_RECOVERY_CONFIRMATION,
        "--evidence-dir", root / "results" / token, *options, cwd=ROOT, env=controller_env())
    evidence(root, "test-install")


def replacement_export(root, system, version):
    candidates = []
    for folder in private(root / "backups").glob("svlab-*-" + version):
        meta = private(folder) / "evidence.json"
        require(meta.is_file() and not meta.is_symlink(), "Missing lab export evidence.")
        if matches_system(json.loads(meta.read_bytes()), system):
            candidates.append(folder)
    require(len(candidates) == 1, "Use a lab with one export for this OS and Coolify version.")
    return candidates[0]


def platform_action(root, action, profile):
    from scripts.solo_lab_platform import Guest

    guest = Guest(root)
    if action == "prepare-platform":
        guest.prepare(origin=profile == "reviewed")
    elif action == "platform":
        guest.platform()
    elif action == "onboard":
        guest.onboard()
    elif action == "test-upgrade":
        guest.reviewed()
    elif action == "test-reboot":
        guest.reboot()
    elif action == "test-verify":
        guest.verify()
    elif action == "test-replay":
        if not (guest.work / "commit").exists():
            guest.replay()
        elif (guest.work / "stable-verified").is_file():
            guest.stable_replay()
        else:
            guest.guided_replay()
    elif action == "test-guided":
        guest.guided()
    elif action == "test-wizard":
        guest.wizard()
    elif action == "test-browser":
        from scripts.solo_lab_browser import browser_setup
        browser_setup(guest)
    elif action == "test-stable":
        guest.stable()
    elif action == "test-postcheck":
        return evidence(root, action, archive_sha256=guest.postcheck())
    elif action == "test-backup":
        guest.upload()
        guest.backup("4.7.10")
    elif action in ("test-recovery", "test-stable-recovery"):
        stable = action == "test-stable-recovery"
        version = "4.7.11" if stable else "4.7.10"
        target = replacement_export(root, guest.version, version)
        if stable:
            guest.recover_stable(target)
        else:
            guest.recover(target)
    else:
        raise ValueError("Unknown platform action.")
    evidence(root, action)


def suite(root, profile):
    """Keep a failed guest for diagnosis. Never tear down a VM we didn't create."""
    from scripts.solo_lab_platform import Guest

    if profile in ("core", "full"):
        for version in PLATFORMS:
            create(root, version)
            core(root)
            destroy(root)
    if profile in ("reviewed", "full"):
        create(root, "26.04")
        for step in ("prepare-platform", "onboard", "test-upgrade", "test-reboot", "test-replay"):
            platform_action(root, step, "reviewed")
        Guest(root).make("coolify-evaluate-preflight")
        evidence(root, "reviewed-preflight-after-replay")
        destroy(root)
    if profile == "full":
        create(root, "24.04")
        for step in ("test-guided", "test-stable", "test-reboot", "test-postcheck"):
            platform_action(root, step, profile)
        original = (owned(root) / "owner").read_text()
        destroy(root)
        create(root, "24.04")
        platform_action(root, "prepare-platform", profile)
        Guest(root).recover(root / "backups" / (original + "-4.7.10"))
        evidence(root, "test-recovery")
        for step in ("test-reboot", "test-replay"):
            platform_action(root, step, profile)
        destroy(root)
        create(root, "24.04")
        Guest(root).recover_stable(root / "backups" / (original + "-4.7.11"))
        evidence(root, "test-stable-recovery")
        for step in ("test-reboot", "test-replay"):
            platform_action(root, step, profile)
        destroy(root)


def destroy(root):
    work = owned(root)
    if (work / "qmp").is_socket():
        try:
            monitor(work, "system_powerdown")
        except ConnectionRefusedError:
            pass
        # Allow systemd to finish stopping live-restore containers before releasing the disk.
        for _ in range(300):
            if not (work / "qemu.pid").exists() or stopped(work):
                break
            time.sleep(1)
    if (work / "os.qcow2").exists():
        run("qemu-img", "info", "--output=json", work / "os.qcow2", capture_output=True)
    require(not (work / "qemu.pid").exists() or stopped(work), "Guest still running. Preserve the disk.")
    owned(root)
    shutil.rmtree(work)
    (root / ".guest").unlink()
    print("Removed the disposable guest and its keys.")


def stopped(work):
    try:
        pid = (work / "qemu.pid").read_text().strip()
    except FileNotFoundError:
        return True
    require(re.fullmatch("[1-9][0-9]*", pid), "Invalid VM process record.")
    return not (Path("/proc") / pid).exists()


@contextmanager
def lab():
    require(os.geteuid() != 0, "Run the lab as a regular user.")
    os.umask(0o077)
    root = Path(os.environ.get("SOLO_VPS_LAB_ROOT", ""))
    require(root.is_absolute() and not root.resolve().is_relative_to(ROOT)
            and re.fullmatch(r"[/a-zA-Z0-9_.+-]+", str(root)) and len(str(root)) <= 85,
            "Set SOLO_VPS_LAB_ROOT to a short absolute, shell-safe path outside the checkout.")
    root.mkdir(parents=True, exist_ok=True)
    private(root)
    with (root / ".lab.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "test-install", "destroy", "test-all", "test-guided",
                                           "prepare-platform", "platform", "onboard", "test-upgrade",
                                           "test-stable", "test-reboot", "test-recovery", "test-backup", "test-replay",
                                           "test-postcheck", "test-verify", "test-stable-recovery", "test-wizard",
                                           "test-browser"))
    system = parser.add_mutually_exclusive_group()
    system.add_argument("--ubuntu", choices=VERSIONS)
    system.add_argument("--system", choices=PLATFORMS)
    parser.add_argument("--memory-mib", choices=(3072, 3584, 4096, 6144), type=int)
    parser.add_argument("--profile", choices=("core", "reviewed", "full"), default="core")
    args = parser.parse_args()
    if args.action != "create" and (args.system or args.memory_mib):
        parser.error("--system and --memory-mib only apply to create")
    with lab() as root:
        if args.action == "test-all":
            suite(root, args.profile)
        elif args.action == "create":
            create(root, args.system or args.ubuntu or VERSIONS[0], memory_mib=args.memory_mib or 6144)
        elif args.action == "destroy":
            destroy(root)
        elif args.action == "test-install":
            core(root)
        else:
            platform_action(root, args.action, args.profile)


if __name__ == "__main__":
    main()
