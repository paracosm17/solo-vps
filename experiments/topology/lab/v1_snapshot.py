"""Cold checkpoint of our disposable, console-pinned single and empty ingress."""
import json
import sys
import time

import pair as p


def checkpoint(reset, *, routing=False):
    guests = {n: p.lab.owned(p.work(n)) for n in p.NODES}
    for node, folder in guests.items():
        p.lab.require((folder / "single.qcow2").exists() == reset, "checkpoint state")
        p.lab.require(p.lab.monitor(folder, "query-status")["running"], "stopped")
        if not reset:
            p.invoke(node, "sudo -n test ! -e /var/lib/solo-vps/operation-guard/reservation.json")
    for folder in reversed(list(guests.values())):
        p.lab.monitor(folder, "system_powerdown")
    for folder in guests.values():
        for _ in range(300):
            if p.lab.stopped(folder):
                break
            time.sleep(1)
        p.lab.require(p.lab.stopped(folder), "busy")
    for node, folder in guests.items():
        p.lab.require(p.lab.owned(p.work(node)) == folder, "owner changed")
        disk = folder / "os.qcow2"
        base = folder / "single.qcow2"
        p.lab.run("qemu-img", "info", "--output=json", disk, capture_output=True)
        if reset:
            image = json.loads(p.lab.output("qemu-img", "info", "--output=json", disk))
            p.lab.require(image["full-backing-filename"] == str(base) and not base.is_symlink(), "wrong disk")
            disk.unlink()
        else:
            disk.rename(base)
        p.lab.run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", base, disk)
        p.launch(node, routing=routing)
    for node in guests:
        for _ in range(100):
            try:
                p.login(node)
                break
            except (ValueError, RuntimeError):
                time.sleep(2)
        else:
            raise RuntimeError("login timeout")
    p.fixture("probe")
    print("PASS cold single baseline", "restored" if reset else "created")


if __name__ == "__main__":
    p.lab.require(sys.argv[1:] in (["create"], ["reset-disposable-overlays"], ["reset-with-private-link"]), "action")
    checkpoint(sys.argv[1] != "create", routing=sys.argv[1] == "reset-with-private-link")
