"""Exercise the configured updater once on the marked disposable Debian guest."""
import hashlib
import inspect
import json
import os

from scripts import solo_lab as lab
from scripts.solo_lab_platform import check_export


def logged_installs(delta, changed):
    """Require a fresh, exact installed-state entry for each observed version."""
    events = set()
    for line in delta.splitlines():
        fields = line.split()
        if len(fields) == 6 and fields[2:4] == ["status", "installed"]:
            events.add((fields[4], fields[5]))
    for name, version in changed.items():
        aliases = [name] if ":" in name else [name, name + ":amd64", name + ":all"]
        if not any((pkg, version) in events for pkg in aliases):
            return False
    return True


def inactive_start(snapshot):
    lines = snapshot.splitlines()
    fields = dict(line.split("=", 1) for line in lines)
    stamp = fields.get("ExecMainStartTimestampMonotonic", "")
    if len(lines) != 2 or fields.get("ActiveState") != "inactive" or not stamp.isascii() or not stamp.isdigit():
        raise ValueError("Cannot exclude scheduled upgrade")
    return stamp


def unattended(token, dry):
    """Sent as source to a new isolated interpreter on the serial-pinned VM."""
    import json
    import os
    from pathlib import Path
    import platform
    import subprocess

    import apt_pkg

    def read(*command):
        return subprocess.run(command, check=True, text=True, capture_output=True).stdout.strip()

    def check(condition):
        if not condition:
            raise SystemExit(2)

    def installed():
        pattern = r"${binary:Package}\t${Version}\t${db:Status-Status}\n"
        rows = read("/usr/bin/dpkg-query", "-W", "-f=" + pattern)
        return {name: version for name, version, state in (line.split("\t") for line in rows.splitlines())
                if state == "installed"}

    def audit():
        state = subprocess.run(["/usr/bin/dpkg", "--audit"], capture_output=True, check=True)
        check(not (state.stdout or state.stderr))

    def timer_job():
        return inactive_start(read("systemctl", "show", "apt-daily-upgrade.service", "--all",
                                   "-p", "ActiveState", "-p", "ExecMainStartTimestampMonotonic"))

    info = platform.freedesktop_os_release()
    check(os.geteuid() == 0 and [info[k] for k in ("ID", "VERSION_ID", "VERSION_CODENAME")] ==
          ["debian", "13", "trixie"] and read("/usr/bin/dpkg", "--print-architecture") == "amd64")
    check(Path("/root/.solo-vps-disposable-clean-target").read_text().strip() == token)
    apt_pkg.init()
    config = apt_pkg.config
    check(not config.value_list("Unattended-Upgrade::Allowed-Origins"))
    check(config.value_list("Unattended-Upgrade::Origins-Pattern") ==
          ["origin=Debian,codename=trixie-security,label=Debian-Security"])
    for key in ("Automatic-Reboot", "Automatic-Reboot-WithUsers"):
        check(config.find("Unattended-Upgrade::" + key) == "false")
    for key in ("Update-Package-Lists", "Unattended-Upgrade"):
        check(config.find("APT::Periodic::" + key) == "1")
    for unit in ("apt-daily.timer", "apt-daily-upgrade.timer"):
        check(read("systemctl", "is-enabled", unit) == "enabled")
        check(read("systemctl", "is-active", unit) == "active")
    audit()
    automatic = timer_job()
    boot = Path("/proc/sys/kernel/random/boot_id")
    start = boot.read_text()
    before = installed()
    log = Path("/var/log/dpkg.log")
    prior = log.stat()
    if dry:
        read("/usr/bin/apt-get", "-o", "APT::Update::Error-Mode=any", "update")
    command = ["/usr/bin/unattended-upgrade", "-v"] + (["--dry-run"] if dry else [])
    run = subprocess.run(command, env=dict(os.environ, LC_ALL="C"), capture_output=True, text=True, check=True)
    announced = [line.split("Packages that will be upgraded: ", 1)[1].split()
                 for line in (run.stdout + "\n" + run.stderr).splitlines()
                 if "Packages that will be upgraded: " in line]
    audit()
    after = installed()
    check(before.keys() <= after.keys() and (not dry or before == after))
    changed = {key: value for key, value in after.items() if before.get(key) != value}
    with log.open("rb") as stream:
        current = os.fstat(stream.fileno())
        check(os.path.samestat(prior, current) and current.st_size >= prior.st_size)
        stream.seek(prior.st_size)
        check(logged_installs(stream.read().decode(), changed))
    sources = apt_pkg.SourceList()
    sources.read_main_list()
    cache = apt_pkg.Cache(None)

    def security(entry):
        if (entry.origin, entry.label, entry.codename, entry.component, entry.architecture) != (
                "Debian", "Debian-Security", "trixie-security", "main", "amd64"):
            return False
        index = sources.find_index(entry)
        return index and index.is_trusted and index.exists and index.has_packages

    check(any(security(f) for f in cache.file_list))
    for name, value in changed.items():
        version = cache[name].current_ver
        check(version.ver_str == value and any(security(f) for f, _ in version.file_list))
        check(not name.startswith(("docker", "containerd")))
        check(name not in before or apt_pkg.version_compare(before[name], value) < 0)
    result = dict(changed=changed, announced=announced, reboot_requested=Path("/run/reboot-required").exists())
    check(boot.read_text() == start and timer_job() == automatic)
    print(json.dumps(result))


def verified_archive(guest, sha, receipt):
    lab.require(guest.version in lab.PLATFORMS and lab.ID.fullmatch(guest.token)
                and receipt.get("step") == "test-postcheck" and receipt.get("guided_commit") == sha
                and lab.matches_system(receipt, guest.version)
                and (guest.work / "commit").read_text() == sha
                and (guest.work / "stable-verified").read_text().strip() == "4.7.11", "Missing verified postcheck")
    backup = lab.private(lab.private(guest.root / "backups") / (guest.token + "-4.7.11"))
    record = json.loads((backup / "evidence.json").read_text())
    lab.require(lab.matches_system(record, guest.version) and record["guest"] == guest.token
                and record["host_key"] == (guest.work / "fingerprint").read_text()
                and record["version"] == "4.7.11", "Wrong source backup")
    raw = lab.run("age", "-d", "-i", backup / "identity", backup / "guest.tar.age", capture_output=True).stdout
    lab.require(hashlib.sha256(raw).hexdigest() == record["sha256"] == receipt.get("archive_sha256")
                and check_export(raw, "4.7.11") == record["digest"], "Source archive changed")
    return record["sha256"]


def verified_source(guest, sha):
    lab.require(guest.version == "13" and lab.ID.fullmatch(guest.token), "Debian lab only")
    folder = lab.private(lab.private(guest.root / "results") / guest.token)
    rows = (folder / "lab.jsonl").read_text().splitlines()
    lab.require(rows, "Missing postcheck")
    return verified_archive(guest, sha, json.loads(rows[-1]))


def exercise_updates(guest, sha):
    archive = verified_source(guest, sha)
    attempt = guest.work / "security-attempt"
    lab.require(not os.path.lexists(attempt), "Do not repeat an attempted package update")
    guest.check_app()
    for dry in (True, False):
        guest.stamp()
        if not dry:
            lab.require(verified_source(guest, sha) == archive, "Different source after dry run")
            with attempt.open("x") as marker:
                marker.write(sha)
                marker.flush()
                os.fsync(marker.fileno())
            directory = os.open(guest.work, os.O_DIRECTORY | os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        code = "\n".join(inspect.getsource(fn) for fn in (logged_installs, inactive_start, unattended))
        code += f"\nunattended({guest.token!r}, {dry!r})\n"
        result = json.loads(guest.ssh("sudo -n /usr/bin/python3 -IB -", stdin=code, timeout=1800))
        lab.require(type(result.get("changed")) is dict and type(result.get("reboot_requested")) is bool
                    and type(result.get("announced")) is list and (not dry or not result["changed"]),
                    "Unexpected updater response")
        if dry:
            dry_selection = result["announced"]
        print("PASS Debian unattended", "dry run" if dry else "run", len(result["changed"]),
              "package changes, reboot requested", result["reboot_requested"], flush=True)
    guest.check_app()
    guest.reboot()
    guest.stable_replay()
    with (guest.work / "security-result.json").open("x") as record:
        json.dump(dict(result, dry_selection=dry_selection), record, sort_keys=True)
