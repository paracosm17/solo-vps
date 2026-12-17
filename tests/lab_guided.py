"""Guest-only experiment for an unroutable address. No production code imports this file."""
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

SOURCE = Path("/root/solo-vps")
FIXTURE = Path("/opt/solo-lab/tests/lab_guided.py")
SETUP = str(SOURCE / "scripts/setup_agent.py")


def proxy_argv(argv, token):
    """Keep the real unit and reservation. Only its Python entry needs the private address."""
    if argv[0] == "/usr/bin/systemd-run" and argv[-4:] == ["/usr/bin/python3", "-IB", SETUP, "--first-proxy"]:
        return [*argv[:-2], str(FIXTURE), token, "proxy-worker"]
    return argv


def main():
    if Path(__file__).resolve() != FIXTURE or os.getuid() != 0 or not sys.flags.isolated:
        raise SystemExit("Expected the isolated guest fixture.")
    sys.path.insert(0, str(FIXTURE.parent))
    from lab_guest import GUEST, check_guest, need
    token, action, *args = sys.argv[1:]
    check_guest(token)
    sys.path.insert(0, str(SOURCE))
    from scripts import setup_host
    need(setup_host.SOURCE == SOURCE and not setup_host.usable_addresses(), "expected private lab addresses")

    def lab_addresses():
        check_guest(token)
        return [ip for ip in map(str, setup_host.local_addresses()) if ip == GUEST]

    with patch.object(setup_host, "usable_addresses", lab_addresses):
        if action == "wizard":
            from scripts.solo_vps_cli import main as cli
            need(args in ([], ["--check", "--json"]), "unexpected wizard arguments")
            return cli(["setup", *args])
        if action in ("setup", "proxy-worker"):
            from scripts import setup_agent
            need(not args, "unexpected setup arguments")
            if action == "proxy-worker":
                sys.argv = [SETUP, "--first-proxy"]
                return setup_agent.main()
            sys.argv = [SETUP]
            execute = subprocess.run

            def setup_dispatch(argv, *rest, **kwargs):
                return execute(proxy_argv(argv, token), *rest, **kwargs)

            with patch.object(subprocess, "run", setup_dispatch):
                return setup_agent.main()

        from scripts import operator_stable as stable
        if action in ("worker", "worker-interrupt"):
            mode, plan = args
            sys.argv = [str(SOURCE / "scripts/operator_stable.py"), mode, plan]
            if action == "worker-interrupt":
                need(mode == "apply", "interrupt only a new apply")
                # Simulate loss of this worker after promotion but before any verification.
                # Only the real worker in the matching transient service can reach this call.
                def interrupt(*_args, **_kwargs):
                    need(stable.reservation.in_scope(plan), "wrong service")
                    os._exit(75)

                with patch.object(stable.host, "verify", interrupt):
                    result = stable.safe(stable.worker)
            else:
                result = stable.safe(stable.worker)
            print(json.dumps(result))
            return result["exit_code"]

        need(action in ("stable", "stable-interrupt"), "wrong fixture action")
        from scripts.solo_vps_cli import main as cli
        run = subprocess.run

        def dispatch(argv, *rest, **kwargs):
            # Keep the real systemd unit, lease, plan and source. Carry only
            # the address adapter and the one fault into the private guest worker.
            if argv[0] == "/usr/bin/systemd-run":
                need(argv[-3] == str(SOURCE / "scripts/operator_stable.py")
                     and argv[-2] in ("apply", "resume"), "unexpected guest worker")
                worker = "worker-interrupt" if action == "stable-interrupt" else "worker"
                argv = [*argv[:-3], str(FIXTURE), token, worker, *argv[-2:]]
            return run(argv, *rest, **kwargs)

        with patch.object(subprocess, "run", dispatch):
            return cli(["update", "--channel", "stable", *args])


if __name__ == "__main__":
    raise SystemExit(main())
