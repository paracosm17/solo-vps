"""Disposable private guest adapter. Never imported by the product."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

TOOL = Path("/opt/solo-lab/tests/v15_probe.py")
HERE = Path("/root/solo-maintenance")


def main():
    if Path(__file__).resolve() != TOOL or os.geteuid() or not sys.flags.isolated:
        raise SystemExit("Use only in a private guest")
    sys.path.insert(0, str(TOOL.parent))
    from lab_guest import GUEST, check_guest, need
    token, feed, fault, action, *args = sys.argv[1:]
    check_guest(token)
    need(feed in ("4.7.11", "4.7.13"), "historical Stable replies")
    need(fault in ("clean", "before", "after", "journal", "armed", "verified", "stable", "pause", "failed", "drift", "lost", "stop"), "injection")
    sys.path.insert(0, str(HERE))
    from scripts import setup_host, stable_release, operator_stable, maintenance_host as h
    need(h.ROOT == HERE and not setup_host.usable_addresses(), "guest code or address")
    fetch = stable_release.fetch
    run = subprocess.run

    def fixture_addresses():
        check_guest(token)
        return [ip for ip in map(str, setup_host.local_addresses()) if ip == GUEST]

    def previous_feed(domain, path, *rest, **kwargs):
        if (domain, path) == ("cdn.coollabs.io", "/coolify/versions.json"):
            return {"stable": {"coolify": {"version": feed}}}
        return fetch(domain, path, *rest, **kwargs)

    def dispatch(argv, *rest, **kwargs):
        if argv[0] == "/usr/bin/systemd-run":
            for name, size in (("operator_stable", 2), ("maintenance_host", 3)):
                if argv[-size - 1] == str(HERE / "scripts" / (name + ".py")):
                    argv = [*argv[:-size - 1], str(TOOL), token, feed, fault, name, *argv[-size:]]
                    break
            else:
                raise RuntimeError("unexpected test unit")
        return run(argv, *rest, **kwargs)

    with patch.object(setup_host, "usable_addresses", fixture_addresses), \
            patch.object(stable_release, "fetch", previous_feed):
        if action == "cli":
            from scripts.solo_vps_cli import main as cli
            with patch.object(subprocess, "run", dispatch):
                return cli(["maintenance", *args])
        sys.argv = [str(HERE / "scripts" / (action + ".py")), *args]
        if action == "operator_stable":
            if fault == "stable":
                def abort(*_a, **_kw):
                    need(operator_stable.reservation.in_scope(args[-1]), "unexpected platform unit")
                    os._exit(77)
                operator_stable.host.verify = abort
            result = operator_stable.safe(operator_stable.worker)
            print(json.dumps(result))
            return result["exit_code"]
        need(action == "maintenance_host", "wrong worker")
        if fault == "lost":
            restart = h.clients.restart

            def lost(identifier):
                restart(identifier)
                os._exit(77)

            h.clients.restart = lost
        elif fault == "stop":
            def stop(_session):
                raise h.Stop("TEST_ROUTE_UNAVAILABLE")

            h.clients.confirm_proxy = stop
        if fault == "drift":
            # Change only the effective hook in memory, with no installation.
            # Refuse even a hypothetical attempt to write a new reservation.
            _, api = h.packages.system()
            api.config.set("DPkg::Pre-Invoke::", "/usr/bin/true")
            h.write = lambda *_: need(False, "stale plan reached reservation")
            h.packages.commit = lambda *_: need(False, "stale plan reached commit")
        if fault in ("before", "after", "pause", "failed"):
            apt, _ = h.packages.system()
            install = apt.Cache.install_archives

            def interrupted(cache, *a, **kw):
                if fault == "before":
                    os._exit(77)
                if fault == "pause":
                    import time
                    time.sleep(15)
                code = install(cache, *a, **kw)
                if fault == "after":
                    os._exit(77)
                if fault == "failed":
                    need(code == a[0].RESULT_COMPLETED, "fixture installer did not finish")
                    with (TOOL.parent / "v15-result").open("x") as marker:
                        marker.write("RESULT_COMPLETED " + args[-1])
                        marker.flush()
                        os.fsync(marker.fileno())
                    return a[0].RESULT_FAILED
                return code

            apt.Cache.install_archives = interrupted
        elif fault == "armed":
            sync = h.sync_claim

            def interrupted_claim(fd, job):
                sync(fd, job)
                if job["state"] == "ARMED":
                    os._exit(77)

            h.sync_claim = interrupted_claim
        elif fault in ("journal", "verified"):
            save = h.write

            def interrupted_write(doc, previous):
                save(doc, previous)
                if doc["state"] == ("ARMED" if fault == "journal" else "VERIFIED"):
                    os._exit(77)

            h.write = interrupted_write
        return h.worker()


if __name__ == "__main__":
    raise SystemExit(main())
