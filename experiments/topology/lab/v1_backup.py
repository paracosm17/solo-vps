"""Ensure wizard preflight is read-only even on busy schedules."""
import subprocess

from v1_checks import bind, command
from v1_pair import run
from v1_writers import invocation
import pair as p


def exercise():
    bind()
    guest, play, env = invocation("prod", "playbooks/backup-runtime.yml")
    play += ["-e", "solo_vps_backup_wizard=true", "--check", "--tags", "backup_wizard_check"]

    def receipts():
        return run("prod", "cd /var/lib/solo-vps/operation-guard; ls -iAl --full-time; sha256sum .*.lock *.json")

    def attempt(expect, *, acquire=False):
        old = receipts()
        cmd = [v for v in play if not acquire or v != "--check"]
        result = subprocess.run(cmd, capture_output=True, cwd=p.ROOT / "ansible", timeout=90, env=env)
        out = result.stdout + result.stderr
        if not (result.returncode == expect and b"changed=0" in out and b"Refuse to repoint" in out
                and (expect == 0 or b"Backup units are active" in out)):
            (guest / "wizard.log").write_bytes(out)
            raise RuntimeError("unexpected wizard result")
        p.lab.require(receipts() == old, "wizard changed the guard")
        print("PASS timer check", "refusal" if expect else "available")

    attempt(0)
    run("prod", """
test "$(systemctl show --value -p LoadState solo-vps-backup.timer)" = not-found
test "$(systemctl show --value -p LoadState solo-vps-backup.service)" = not-found
cd /run/systemd/system
printf '%s\n' '[Service]' 'Type=oneshot' 'ExecStart=/usr/bin/true' >solo-vps-backup.service
printf '%s\n' '[Timer]' 'OnActiveSec=1h' '[Install]' 'WantedBy=timers.target' >solo-vps-backup.timer
systemctl daemon-reload
systemctl enable --runtime --now solo-vps-backup.timer
systemctl is-active solo-vps-backup.timer
""")
    try:
        attempt(2)
        attempt(2, acquire=True)
    finally:
        run("prod", """
systemctl disable --runtime --now solo-vps-backup.timer
cd /run/systemd/system
rm solo-vps-backup.service solo-vps-backup.timer
systemctl daemon-reload
""")
    attempt(0)
    p.lab.require(command("plan")["reason_code"] == "READY", "blocked")


if __name__ == "__main__":
    exercise()
