"""Use console-pinned disposable guests for Mini with explicit per-role systems."""
import argparse
import os
from pathlib import Path

import pair as p
from v22_agent import revision


def image(version):
    root = p.lab.private(Path(os.environ.get("SOLO_VPS_LAB_ROOT", p.HOME)))
    p.lab.require(root in (p.HOME, p.HOME.parent) and root.name.startswith("solo-p2.")
                  and (root / ".own-lab").is_file(), "not the same disposable lab")
    return p.lab.image(root, version)


def fresh(node, version):
    base, digest = image(version)
    p.start(node, base, routing=True)
    p.pin(node)
    p.invoke(node, "set -eu; test ! -e /usr/bin/docker; test ! -e /data/coolify; "
             ". /etc/os-release; test \"$VERSION_ID\" = " + version, root=True)
    print("Verified", node, version, digest, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=("13", "26.04", "24.04"))
    parser.add_argument("steps", nargs="+", choices=("boot", "panel", "edge", "probe", "destroy"))
    args = parser.parse_args()
    p.NODES += ("probe",)
    p.BASE = revision()
    for step in args.steps:
        if step == "boot":
            occupied = (*p.NODES, "current", ".guest", "pair.sock", "prod.sock", "edge.sock", "profile.json")
            p.lab.require(not any(os.path.lexists(p.HOME / x) for x in occupied), "occupied lab")
            fresh("prod", args.version)
        elif step == "panel":
            p.pin("prod")
            p.provision(local_pack=True)
            p.fixture("probe")
        elif step == "destroy":
            for name in reversed(p.NODES):
                if (p.work(name) / ".guest").exists():
                    p.lab.destroy(p.work(name))
        else:
            p.pin("prod")
            p.login("prod")
            if step == "probe":
                p.pin("edge")
                p.login("edge")
            fresh(step, args.version)


if __name__ == "__main__":
    main()
