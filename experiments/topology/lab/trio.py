"""Two workload guests plus an independent dual-stack test client, never a host bridge."""
import sys

import pair as p


def main(action):
    p.NODES += ("probe",)
    if action == "boot":
        base, digest = p.lab.image(p.HOME, "24.04")
        print(digest)
        for role in p.NODES:
            p.start(role, base, routing=True)
        p.pin("probe")
    elif action == "destroy":
        for role in reversed(p.NODES):
            if (p.work(role) / ".guest").exists():
                w = p.lab.owned(p.work(role))
                if role == "edge" and (w / "qmp").is_socket():
                    try:
                        if p.lab.monitor(w, "query-status")["status"] == "paused":
                            p.lab.monitor(w, "cont")
                    except ConnectionRefusedError:
                        pass  # destroy still verifies process death and disk ownership
                p.lab.destroy(p.work(role))
    else:
        raise SystemExit(2)


if __name__ == "__main__":
    main(*sys.argv[1:])
