"""Exercise a 2.4 client upgrade and rollback without credentials or a VPS."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

from client_history import BINARY, PIN, checkout, need, register, run, verify_layout, witness
from v20_client import brief
from v211_client import DRIVER, ORG, offline, setup_lookup

PREVIOUS = "v2.3.0"
BASE = "bf5f76c80310edd37199edc8a3f6e2dc02ff317f"
RELEASE = "v2.4.0"
RECORD = ".local/share/solo-vps/state/cli/installation.json"


def exercise(home, revision, published, *, moved):
    (home / "tmp").mkdir()
    previous = checkout(home, PREVIOUS, BASE, moved=moved)
    after = checkout(home, RELEASE, revision, moved=True)
    identity = "published" if published else "simulated"

    def driver(root, action):
        return ("/usr/bin/python3", "-IB", "-c", DRIVER, root, ORG, BASE, revision,
                action, PREVIOUS, RELEASE, identity)

    def install(tree, tag, digest):
        if published:
            run(home, after / BINARY, "install", "--fetch", "--tag", tag, "--commit", digest)
        else:
            run(home, *driver(after, "install"), tree, tag)

    if published:
        setup_lookup(home, after, ORG, revision, RELEASE)
    initial = register(home, previous, BASE, PREVIOUS, launcher=driver(previous, "cli"))
    run(home, *driver(previous, "install"), previous, PREVIOUS)
    binary = verify_layout(home, previous, BASE, initial)
    offline(home, binary, PREVIOUS)
    diagnostic = brief(home, binary)
    original = json.loads((home / RECORD).read_bytes())
    install(after, RELEASE, revision)
    verify_layout(home, after, revision, initial)
    offline(home, binary, PREVIOUS)
    need(json.loads(run(home, binary, "agent"))["release"] == RELEASE, "wrong compact release")

    # Real tag resolution in --published. Only host observation is simulated.
    for tree, tag, pin in ((after, RELEASE, revision), (previous, PREVIOUS, BASE)):
        run(home, *driver(after, "switch"), tree, tag)
        offline(home, binary, tag)
        current = witness(home)
        need(set(current) == set(initial) and all(current[k] == initial[k] for k in initial if k != RECORD),
             "a key, config or report changed")
        record = json.loads((home / RECORD).read_bytes())
        need(record["source"] == str(tree) and record["release"]["tag"] == tag
             and record["release"]["commit"] == pin
             and record["release"]["repository"] == original["release"]["repository"]
             and dict(record, source=original["source"], release=original["release"]) == original,
             "wrong selection or registration changed")
        verify_layout(home, after, revision, current)
    restored = witness(home)
    need(restored[RECORD][2] == initial[RECORD][2], "registration bytes differ after rollback")
    install(previous, PREVIOUS, BASE)
    verify_layout(home, previous, BASE, restored)
    offline(home, binary, PREVIOUS)
    need(brief(home, binary) == diagnostic and witness(home) == restored, "rollback drift")
    print("PASS", "PUBLISHED_FETCH" if published else "SIMULATED_IDENTITY",
          "SIMULATED_HOST", "ORG_ORIGIN" if moved else "HISTORICAL_ORIGIN",
          "compact CLI, registered source, rollback, preserved setup and reports", BASE, revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new", required=True)
    parser.add_argument("--published", action="store_true")
    parser.add_argument("--patch", action="store_true", help="Exercise the 2.4.0 to 2.4.1 transition and return")
    args = parser.parse_args()
    if args.patch:
        PREVIOUS, BASE, RELEASE = RELEASE, "17579198c76a2b77c7531448129fa0404f7261ad", "v2.4.1"
    need(os.geteuid() == os.getuid() != 0 and not sys.flags.optimize and PIN.fullmatch(args.new),
         "unprivileged controller, assertions and full candidate pin required")
    os.umask(0o077)
    # Historical origins are local compatibility inputs only. There is only
    # one public publisher, and the published exercise contacts that one.
    for moved in ((True,) if args.published else (False, True)):
        with tempfile.TemporaryDirectory(prefix="solo-systems-client-", dir=Path.home()) as folder:
            exercise(Path(folder), args.new, args.published, moved=moved)
