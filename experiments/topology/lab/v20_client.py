"""Check the v2 controller selection and rollback on an isolated, unprivileged home."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from client_history import archive, bridge, BINARY, checkout, need, register, run, verify_layout, witness

PREVIOUS = "v1.9.0"
RELEASE = "v2.0.0"

EXAMPLE = b'{"schema":"solo-vps.rebuild.v1","operation":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","phase":"PRIVATE_VERIFIED","reason_code":"PRIVATE_VERIFIED","public_handoff":false,"rollback":false,"quarantine":true,"services":2,"source_fencing":"OWNER_ATTESTED","next_action":"REVIEW_EXTERNAL_HANDOFF","request_ok":true,"exit_code":0,"changes":0,"live_probe":true}'


def brief(home, binary):
    # Even an invalid document must stay offline and produce exactly one JSON.
    args = ("diagnose", "--brief", "--result", "-")
    answer = run(home, binary, *args, data=b'{"secret":"never-forward"}', status=2)
    need(answer.count(b"\n") == 1 and b"never-forward" not in answer
         and json.loads(answer)["reason_code"] == "CHECK_RECEIPT", "unexpected diagnosis")
    valid = run(home, binary, *args, data=EXAMPLE)
    need(valid.count(b"\n") == 1 and json.loads(valid)["next_action"] == "VERIFY_PRIVATE_DATA",
         "1.9 receipt not recognized")
    return answer, valid


def compare(home, source, binary):
    for action in ([], ["--task", "single"], ["--task", "worker"], ["--result", "-"]):
        def query(launcher):
            response = run(home, "/usr/bin/python3", "-IBS", launcher, "agent", *action,
                           data=EXAMPLE if "--result" in action else b"")
            need(response.count(b"\n") == 1, "more than one result")
            parsed = json.loads(response)
            need(parsed["schema"] == "solo-vps.orientation.v1" and parsed["release"] == RELEASE
                 and parsed["runtime"] == "UNKNOWN" and not parsed["live_probe"] and not parsed["executable"]
                 and parsed["authority"] == "NONE", "unsafe result")
            return parsed

        short = query(binary)
        full = query(source / BINARY)
        if not action:
            need(short.pop("layout") == "COMPACT_OR_PARTIAL" and full.pop("layout") == "SOURCE",
                 "wrong distribution")
        elif "--result" in action:
            need(short.pop("help_argv") is None and full.pop("help_argv") == ["solo-vps", "rebuild", "--help"]
                 and short["source_reason"] == "PRIVATE_VERIFIED" and short["check"] == "VERIFY_PRIVATE_DATA",
                 "1.9 receipt mismatched")
        elif "worker" in action:
            need(short.pop("help_argv") is None and full.pop("help_argv") == ["solo-vps", "worker", "--help"],
                 "missing full checkout requirement")
        need(short == full, "inconsistent orientation")


def exercise(home, previous, candidate, published):
    (home / "tmp").mkdir()
    old = checkout(home, PREVIOUS, previous)
    new = checkout(home, RELEASE, candidate)
    pins = {PREVIOUS: previous, RELEASE: candidate}
    archive.checked({PREVIOUS: previous})
    downloader = bridge(home) if published else None
    initial = register(home, old, previous, PREVIOUS)
    run(home, *archive.launcher(old, pins), "install", "--tag", PREVIOUS, "--commit", previous)
    binary = verify_layout(home, old, previous, initial)
    original = brief(home, binary)
    if published:
        run(home, downloader, "install", "--fetch", "--tag", RELEASE, "--commit", candidate)
    else:
        run(home, *archive.launcher(binary.resolve().parents[1], pins, install=True), new, RELEASE, candidate)
    verify_layout(home, new, candidate, initial)
    need(brief(home, binary) == original, "changed 1.9 response")
    compare(home, new, binary)
    if published:
        run(home, downloader, "install", "--fetch", "--tag", PREVIOUS, "--commit", previous)
    else:
        run(home, *archive.launcher(binary.resolve().parents[1], pins, install=True), old, PREVIOUS, previous)
    verify_layout(home, old, previous, initial)
    need(brief(home, binary) == original and witness(home) == initial, "failed rollback")
    print("PASS selection and rollback, registration and pin preserved",
          "BRIDGE_PUBLISHED_FETCH" if published else "SIMULATED_CANDIDATE", previous, candidate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--published", action="store_true")
    args = parser.parse_args()
    need(os.geteuid() == os.getuid() != 0 and not sys.flags.optimize, "unprivileged lab account required")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="solo-client-", dir=Path.home()) as folder:
        exercise(Path(folder), args.old, args.new, args.published)
