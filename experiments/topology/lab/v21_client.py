"""Test a compact CLI change without granting it access to hosts or charts."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from client_history import BINARY, PIN, checkout, need, register, run, verify_layout, witness
from v20_client import brief

PREVIOUS = "v2.0.0"
BASE = "4639cada427ac8f084cf73352b933a0d5a9e318a"
RELEASE = "v2.1.0"

# Before publication only the new tag's upstream resolution is simulated.
SELECT = """
from pathlib import Path
import sys
root, src, tag, commit = sys.argv[1:]
sys.path.insert(0, root)
from scripts import operator_bootstrap as b, operator_release as r
if tag == 'v2.1.0':
    def resolution(requested, opener):
        assert requested == tag
        return commit
    r._resolve_remote_tag = resolution
else:
    assert tag == 'v2.0.0'
assert b.install(Path(src), tag, commit).is_file()
"""


def orientation(home, binary, source):
    def read(exe, *args, data=b"", status=0):
        raw = run(home, "/usr/bin/python3", "-IBS", exe, *args, data=data, status=status)
        need(raw.count(b"\n") == 1, "expected a single reply")
        return json.loads(raw)
    need(read(binary, "charts", "status", status=2)["reason_code"] == "FULL_SOURCE", "unsafe help")
    data = json.dumps(dict(schema="solo-vps.charts.v1", reason_code="LOCAL_CHARTS", changes=0,
                           request_ok=True, exit_code=0, live_probe=True, offsite="UNCHECKED",
                           first=17, second=19, matched=19, archive_pairs=20, step_seconds=10,
                           history_days=7)).encode()
    for args, text, code in ((["--task", "charts"], b"", "TASK_GUIDE"),
                             (["--result", "-"], data, "SNAPSHOT_ONLY")):
        short = read(binary, "agent", *args, data=text)
        full = read(source / BINARY, "agent", *args, data=text)
        need(short.pop("help_argv") is None and full.pop("help_argv") == ["solo-vps", "charts", "--help"]
             and short == full and full["task"] == "charts" and full["release"] == RELEASE
             and full["reason_code"] == code and not full["live_probe"] and full["authority"] == "NONE"
             and not full["executable"] and full["runtime"] == "UNKNOWN", "inconsistent guide")
        if text:
            need(full["check"] == "VERIFY_CHART_BACKUP", "no backup has been proven")


def exercise(home, revision, published):
    (home / "tmp").mkdir()
    old, new = checkout(home, PREVIOUS, BASE), checkout(home, RELEASE, revision)
    initial = register(home, old, BASE, PREVIOUS)
    run(home, old / BINARY, "install", "--tag", PREVIOUS, "--commit", BASE)
    binary = verify_layout(home, old, BASE, initial)
    prior = brief(home, binary)
    for tree, version, pin in ((new, RELEASE, revision), (old, PREVIOUS, BASE)):
        if published:
            run(home, binary, "install", "--fetch", "--tag", version, "--commit", pin)
        else:
            run(home, "/usr/bin/python3", "-IB", "-c", SELECT, binary.resolve().parents[1], tree, version, pin)
        verify_layout(home, tree, pin, initial)
        need(brief(home, binary) == prior, "changed diagnostic")
        if tree == new:
            orientation(home, binary, tree)
        need(witness(home) == initial, "registration or report changed")
    print("PASS compact CLI and rollback", "PUBLISHED_FETCH" if published else "SIMULATED_CANDIDATE",
          BASE, revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--new", required=True)
    parser.add_argument("--published", action="store_true")
    args = parser.parse_args()
    need(os.geteuid() == os.getuid() != 0 and not sys.flags.optimize and PIN.fullmatch(args.new),
         "isolated unprivileged home and full revision required")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="solo-charts-client-", dir=Path.home()) as folder:
        exercise(Path(folder), args.new, args.published)
