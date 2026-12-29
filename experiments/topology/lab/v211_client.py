"""Verify the GitHub move on an isolated controller. Never open a host connection."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from client_history import BINARY, PIN, checkout, need, register, run, verify_layout, witness
from v20_client import brief

OLD = "v2.1.0"
BASE = "c389108025ffe219428550efe2769c33011a3c26"
NEW = "v2.1.1"
PERSON = "paracosm17"
ORG = "smisla-net"

# Run with the actual imports from each release or compact bundle in a clean
# interpreter. Only the HTTP JSON responses and the host probe are simulated.
DRIVER = r"""
import argparse, sys
from pathlib import Path
root, owner, base, revision, action, *args = sys.argv[1:]
sys.path.insert(0, root)
from scripts import operator_release as r

pins = {"v2.1.0": base, "v2.1.1": revision}
uid, kind = {"paracosm17": (85677238, "User"), "smisla-net": (375163361, "Organization")}[owner]
name = owner + "/solo-vps"
api = "https://api.github.com/repos/" + name

def lookup(url, opener):
    if url in ("https://api.github.com/repositories/1385408074", api):
        return dict(id=1385408074, full_name=name, name="solo-vps", private=False, fork=False,
                    archived=False, disabled=False, visibility="public",
                    owner=dict(login=owner, id=uid, type=kind))
    tag = url.rsplit("/", 1)[-1]
    assert tag in pins
    if url == api + "/releases/tags/" + tag:
        return dict(tag_name=tag, draft=False, prerelease=False,
                    html_url="https://github.com/" + name + "/releases/tag/" + tag)
    if url == api + "/git/ref/tags/" + tag:
        return dict(ref="refs/tags/" + tag, object=dict(type="commit", sha=pins[tag]))
    raise AssertionError("unexpected API route")

r._request_json = lookup
if action == "cli":
    from scripts.solo_vps_cli import main
    sys.exit(main(args))
source, tag = Path(args[0]), args[1]
if action == "install":
    from scripts.operator_bootstrap import install
    assert install(source, tag, pins[tag]).is_file()
elif action == "switch":
    from scripts import maintenance_source as m
    m.observed = lambda directory, record: {"channel": "simulated"}
    a = argparse.Namespace(action="plan", checkout=source, tag=tag)
    plan = m.select(a)
    assert plan["reason_code"] == "SELECT_SOURCE" and plan["target_commit"] == pins[tag]
    a.action, a.approve_plan = "apply", plan["plan_id"]
    assert m.select(a)["reason_code"] == "SOURCE_SELECTED"
    a.action = "plan"
    repeat = m.select(a)
    assert repeat["reason_code"] == "NO_OP" and repeat["changes"] == 0
    a.action = "status"
    assert m.select(a)["installed_commit"] == pins[tag]
else:
    raise AssertionError("unknown operation")
"""


def offline(home, binary, tag):
    result = json.loads(run(home, binary, "versions", "--offline", "--json"))
    need(result["reason_code"] == "LOCAL_ONLY" and result["start"]["tag"] == tag, "registration unreadable")


def setup_lookup(home, tree, owner, revision):
    # Exercise the downloadable setup skill only as far as public release
    # resolution. No controller config, target address or SSH key is supplied.
    code = """
import sys
sys.path.insert(0, sys.argv[1])
import transport
assert transport.TAG == "v2.1.1"
assert transport.release_source() == ("https://github.com/" + sys.argv[2] + "/solo-vps.git", sys.argv[3])
"""
    run(home, "/usr/bin/python3", "-IB", "-c", code, tree / "skills/solo-vps-setup/scripts", owner, revision)


def exercise(home, revision, published, transferred):
    (home / "tmp").mkdir()
    old = checkout(home, OLD, BASE)
    before = checkout(home, NEW, revision)
    after = checkout(home, NEW, revision, moved=True)

    def driver(root, owner, action):
        return "/usr/bin/python3", "-IB", "-c", DRIVER, root, owner, BASE, revision, action

    initial = register(home, old, BASE, OLD, launcher=None if published else driver(old, PERSON, "cli"))
    if published:
        run(home, old / BINARY, "install", "--tag", OLD, "--commit", BASE)
    else:
        run(home, *driver(old, PERSON, "install"), old, OLD)
    binary = verify_layout(home, old, BASE, initial)
    offline(home, binary, OLD)
    diagnostic = brief(home, binary)

    if transferred:
        # A fresh checkout under the new name must recover the old registration
        # even when the previous launcher can no longer resolve a public tag.
        setup_lookup(home, after, ORG, revision)
        run(home, after / BINARY, "install", "--tag", NEW, "--commit", revision)
        verify_layout(home, after, revision, initial)
        offline(home, binary, OLD)
        for tree, tag, pin in ((old, OLD, BASE), (after, NEW, revision)):
            # Always use the new verifier, including after selecting the old client.
            run(home, after / BINARY, "install", "--fetch", "--tag", tag, "--commit", pin)
            verify_layout(home, tree, pin, initial)
            offline(home, binary, OLD)
            need(brief(home, binary) == diagnostic and witness(home) == initial, "receipt drift")
        print("PASS PUBLISHED_TRANSFERRED_FETCH SIMULATED_PRIOR_REGISTRATION", BASE, revision)
        return

    if published:
        setup_lookup(home, before, PERSON, revision)

    # The old client can update before transfer. The new client can restore the old launcher.
    for tree, tag, pin in ((before, NEW, revision), (old, OLD, BASE)):
        if published:
            run(home, binary, "install", "--fetch", "--tag", tag, "--commit", pin)
        else:
            run(home, *driver(binary.resolve().parents[1], PERSON, "install"), tree, tag)
        verify_layout(home, tree, pin, initial)
        offline(home, binary, OLD)
        need(brief(home, binary) == diagnostic and witness(home) == initial, "changed receipt")

    # Exercise recovery from the new checkout while the registration still points at the old owner.
    run(home, *driver(after, ORG, "cli"), "install", "--tag", NEW, "--commit", revision)
    verify_layout(home, after, revision, initial)
    offline(home, binary, OLD)
    need(json.loads(run(home, binary, "agent"))["release"] == NEW, "wrong launcher")
    record = ".local/share/solo-vps/state/cli/installation.json"
    original = json.loads((home / record).read_bytes())
    for tree, tag in ((after, NEW), (old, OLD)):
        run(home, *driver(after, ORG, "switch"), tree, tag)
        offline(home, binary, tag)
        current = witness(home)
        need(set(current) == set(initial) and all(current[k] == initial[k] for k in initial if k != record),
             "registration inputs or reports changed")
        selected = json.loads((home / record).read_bytes())
        need(selected["source"] == str(tree) and selected["release"]["repository"] == "paracosm17/solo-vps"
             and dict(selected, release=original["release"], source=original["source"]) == original,
             "registration drift")
    need(witness(home)[record][2] == initial[record][2], "old registration bytes not restored")
    restored = witness(home)
    run(home, *driver(after, ORG, "install"), old, OLD)
    verify_layout(home, old, BASE, restored)
    offline(home, binary, OLD)
    need(brief(home, binary) == diagnostic and witness(home) == restored, "old launcher rollback drift")
    print("PASS", "PUBLISHED_FETCH" if published else "SIMULATED_FETCH_IDENTITY",
          "SIMULATED_TRANSFER_AND_HOST", BASE, revision)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--new", required=True)
    public = parser.add_mutually_exclusive_group()
    public.add_argument("--published", action="store_true", help="public tags under the original owner")
    public.add_argument("--transferred", action="store_true", help="public tags under the new owner")
    args = parser.parse_args()
    need(os.geteuid() == os.getuid() != 0 and not sys.flags.optimize and PIN.fullmatch(args.new),
         "unprivileged home and full revision required")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="solo-owner-client-") as directory:
        exercise(Path(directory), args.new, args.published, args.transferred)
