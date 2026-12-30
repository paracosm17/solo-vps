"""Security package rehearsal on an owned Debian KVM guest. No real host accepts this fixture."""
import inspect
import os
import sys

import copy_data
import pair as p
from v15_control import need, package_inventory, security_component
from v17_agent import real_guest, root
from v22_agent import pack, revision


def initial():
    p.BASE = revision()
    occupied = ("prod", "edge", ".guest", "pair.sock", "copy.age", "copy.agekey", "issuer", "candidate.bundle")
    need(not any(os.path.lexists(p.HOME / file) for file in occupied), "occupied lab")
    base, digest = p.lab.image(p.HOME, "13")
    p.start("prod", base)
    p.pin("prod")
    p.invoke("prod", 'set -eu; test ! -e /usr/bin/docker; test ! -e /data/coolify; '
             '. /etc/os-release; test "$ID:$VERSION_ID" = debian:13', root=True)
    print("Pinned clean Debian for package tests", digest)
    p.provision(local_pack=True)
    p.fixture("probe", "heartbeat")
    copy_data.backup()


def old_unzip(token):
    """Only on a synthetic, backed up lab guest. Never unpack any user data."""
    import hashlib
    import lzma
    from pathlib import Path
    import subprocess as sp
    import sys
    import tempfile

    import apt
    sys.path.insert(0, "/opt/solo-lab/tests")
    import lab_guest
    lab_guest.check_guest(token)
    if not __debug__ or Path("/var/lib/solo-vps/operation-guard/reservation.json").exists():
        raise RuntimeError("unavailable lab")
    def sources():
        folders = (Path("/etc/apt"), Path("/var/lib/apt/lists"))
        return {file: hashlib.sha256(file.read_bytes()).digest()
                for folder in folders for file in folder.rglob("*")
                if file.is_file() and not file.is_symlink() and file.name != "lock"}

    original = sources()
    expected = "6.0-29+deb13u1"
    package = apt.Cache()["unzip"]
    assert package.candidate.version == expected and any(
        o.trusted and o.codename == "trixie-security" for o in package.candidate.origins)
    assert package.installed is None or package.installed.version == expected
    base = "https://snapshot.debian.org/archive/debian/20250915T000000Z/"

    def fetch(relative, name, size, digest):
        path = Path(folder) / name
        sp.run(["/usr/bin/curl", "-q", "--proto", "=https", "--proto-redir", "=https", "--fail",
                "--max-time", "180", "--max-filesize", str(size), "--location", "-sS",
                "-o", str(path), base + relative], check=True)
        if digest:
            assert path.stat().st_size == size and hashlib.sha256(path.read_bytes()).hexdigest() == digest
        return path

    with tempfile.TemporaryDirectory(dir="/var/tmp") as folder:
        release = fetch("dists/trixie/InRelease", "signed", 512000, None)
        verified = Path(folder) / "Release"
        # A minimal trixie guest installs sqv with APT and can omit gpgv.
        sp.run(["/usr/bin/sqv", "--keyring", "/usr/share/keyrings/debian-archive-keyring.pgp",
                "--output", str(verified), "--cleartext", str(release)], check=True)
        fields = verified.read_text().splitlines()
        assert {"Origin: Debian", "Codename: trixie", "Version: 13.1"} <= set(fields)
        index = "main/binary-amd64/Packages.xz"
        sha = "050a55979081f6f34de6cdba5fbbcda11ff47309596471bfb777d1c7e83f1d45"
        assert [sha, "9668632", index] in [line.split() for line in fields]
        path = fetch("dists/trixie/" + index, "index.xz", 9668632, sha)
        with lzma.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                if line == "Package: unzip\n":
                    record = set()
                    for row in stream:
                        if not row.strip():
                            break
                        record.add(row.rstrip())
                    break
            else:
                raise RuntimeError("missing package")
        package_path = "pool/main/u/unzip/unzip_6.0-29_amd64.deb"
        digest = "618df477d5b704e437cf8e6606d03af291ad0b33dcfb964d408f78d307933a95"
        assert {"Version: 6.0-29", "Architecture: amd64", "Filename: " + package_path,
                "SHA256: " + digest, "Size: 172708"} <= record
        deb = fetch(package_path, "unzip.deb", 172708, digest)
        lab_guest.check_guest(token)
        sp.run(["/usr/bin/dpkg", "--install", str(deb)], check=True)
        assert not sp.check_output(["/usr/bin/dpkg", "--audit"])
        assert sources() == original


def fixture():
    """Present a real security candidate without modifying APT sources, keys or indexes."""
    real_guest()
    need(security_component() == "debian" and copy_data.ARCHIVE.is_file() and copy_data.PRIVATE.is_file(),
         "Debian and a tested independent backup required")
    before = package_inventory()
    script = inspect.getsource(old_unzip) + "\nold_unzip(" + repr(p.token("prod")) + ")\n"
    result = p.invoke("prod", "sudo -n /usr/bin/python3 -IB -", script.encode(), timeout=660, check=False)
    if result.returncode:
        # Keep tracebacks, signed package metadata and guest credentials private.
        line = next((row.strip() for row in reversed(result.stderr.decode(errors="replace").splitlines())
                     if row.strip().startswith('File "<stdin>", line ')), "")
        where = line.split(", line ")[1].split(",")[0] if ", line " in line else ""
        raise RuntimeError("archived package check " + (where if where.isdigit() else "unavailable"))
    need(package_inventory() == dict(before, unzip="6.0-29"), "unexpected fixture package set")
    p.fixture("probe", "heartbeat")
    print("PASS one original Debian 13.1 package from the signed snapshot, current APT indexes unchanged")


def stage():
    real_guest()
    pin = revision()
    root(f"""cd /root
test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e /var/lib/solo-vps-maintenance/package.json
test ! -e solo-maintenance && test ! -L solo-maintenance || exit 1
git init -q --template= solo-maintenance
cd solo-maintenance
git remote add origin https://github.com/smisla-net/solo-vps.git
tar -xf - --no-same-owner -C .git
git fsck --strict --no-progress {pin}
git checkout -q --detach {pin}
test "$(git rev-parse HEAD)" = {pin}
dirty=$(git status --porcelain --ignored)
test -z "$dirty"
install -m 600 experiments/topology/lab/v15_probe.py /opt/solo-lab/tests/
""", pack(pin))
    print("PASS separate maintenance checkout", pin)


if __name__ == "__main__":
    for step in sys.argv[1:]:
        {"initial": initial, "fixture": fixture, "stage": stage}[step]()
