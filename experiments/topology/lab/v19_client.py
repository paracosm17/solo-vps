"""Read each published GitHub identity. Exercise compact selection on a synthetic controller only."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from client_history import BINARY, checkout, need, register, run, verify_layout, witness

PUBLISHED = {
    "v1.2.0": "a9beb0f2e3b93c93a0e863eb6047ae3a32d6832d",
    "v1.3.0": "5e9a9f9278248ae91749f9ef195baa5c59f5a33e",
    "v1.4.0": "107e740b77fb39691bded23c5b8ce55f9be7f3a6",
    "v1.5.0": "104fc57aefef840e17d98553fefbeb2cb63ca27b",
    "v1.6.0": "946328835aa679201f3e7e78720eb9c066c86303",
    "v1.7.0": "e8cdc92464cecc65e0a3a787dde3d6baa306c580",
    "v1.8.0": "985524017e98749ffb6fd2aa27bc1c141b6e902f"
}

# Use install() from the previously selected controller. All release lookups
# use the public GitHub API. The trees themselves come from local Git objects.
INSTALL = """
import sys
from pathlib import Path
root, source, tag, pin = sys.argv[1:]
sys.path.insert(0, root)
from scripts.operator_bootstrap import install
if not install(Path(source), tag, pin).is_file():
    raise RuntimeError("launcher unavailable")
"""


def offline(home, binary):
    sample = dict(schema="solo-vps.rebuild.v1", operation="a" * 64, changes=0, exit_code=0, live_probe=True,
                  phase="PRIVATE_VERIFIED", reason_code="PRIVATE_VERIFIED", quarantine=True, services=2,
                  rollback=False, source_fencing="OWNER_ATTESTED", public_handoff=False,
                  next_action="REVIEW_EXTERNAL_HANDOFF", request_ok=True)
    output = run(home, "/usr/bin/python3", "-IBS", binary, "diagnose", "--brief", "--result", "-",
                 data=json.dumps(sample).encode())
    doc = json.loads(output)
    need(doc["schema"] == "solo-vps.receipt.v1" and doc["reason_code"] == "SNAPSHOT_ONLY"
         and doc["authority"] == "NONE" and doc["read_argv"] is None and doc["live_probe"] is False
         and doc["public_handoff"] is False and doc["next_action"] == "VERIFY_PRIVATE_DATA",
         "installed reader incorrectly classified private recovery")
    print("PASS installed offline v1.9.0 reader without site packages")


def exercise(home):
    (home / "tmp").mkdir()
    first, *rest = PUBLISHED
    previous = checkout(home, first, PUBLISHED[first])
    baseline = register(home, previous, PUBLISHED[first], first)
    binary = previous / BINARY
    for tag in [first, *rest]:
        pin = PUBLISHED[tag]
        tree = previous if tag == first else checkout(home, tag, pin)
        run(home, "/usr/bin/python3", "-IB", "-c", INSTALL, binary.resolve().parents[1], tree, tag, pin)
        binary = verify_layout(home, tree, pin, baseline)
        need(b"status" in run(home, binary, "--help"), "installed launcher cannot start")
        if tag == "v1.9.0":
            offline(home, binary)
        need(witness(home) == baseline, "read changed control state")
        print("PASS selected", tag, pin, "unchanged registration, reports, inventory and pin")
        if previous.name != first:
            shutil.rmtree(previous)
        previous = tree

    origin = home / first
    run(home, "/usr/bin/python3", "-IB", "-c", INSTALL, binary.resolve().parents[1], origin, first, PUBLISHED[first])
    restored = verify_layout(home, origin, PUBLISHED[first], baseline)
    need(b"status" in run(home, restored, "--help") and witness(home) == baseline, "rollback changed control state")
    print("PASS selected registered original", first, "after", rest[-1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--published-commit", help="optionally include the precise public v1.9.0 commit")
    args = parser.parse_args()
    if args.published_commit is not None:
        PUBLISHED["v1.9.0"] = args.published_commit
    need(os.geteuid() == os.getuid() != 0 and not sys.flags.optimize, "unprivileged lab required")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="solo-history-", dir=Path.home()) as folder:
        exercise(Path(folder))
