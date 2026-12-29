"""Offline identity adapter for pinned, pre-transfer code in disposable labs only."""

from pathlib import Path
import json
import re
import shlex
import sys

# New network locators always come from the checked-in controller. Installed
# releases before v2.1.1 compare the literal local origin even offline.
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts import operator_release as current

UPSTREAM = current.clone_url(current.PUBLISHER)
HISTORICAL = f"https://github.com/{current.REPOSITORY}.git"


def checked(pins):
    if not pins:
        raise ValueError("expected a pinned test fixture")
    for tag, sha in pins.items():
        result = current.resolve_release(tag)
        if result != dict(repository=current.PUBLISHER, tag=tag, commit=sha):
            raise RuntimeError("historical tag did not match the organization")
    print("PASS organization tag pins. Historical CLI uses offline resolution.", flush=True)


def local_origin(tree):
    """On a *newly created* lab checkout, only after fetching from the organization."""
    return f"""git -C "{tree}" config protocol.https.allow never
git -C "{tree}" remote set-url origin {HISTORICAL}"""


# Only archived versions with the old verifier use this. Their source, tag,
# manifest, identity, registration, reports and SSH checks are unchanged.
PINNED = """
from pathlib import Path
import json, sys
root, pins, *argv = sys.argv[1:]
pins = json.loads(pins)
sys.path.insert(0, root)
from scripts import operator_release as r
def offline(tag, opener):
    return pins[tag]
def refuse(*a, **kw):
    raise RuntimeError("unexpected API request from an archived launcher")
r._request_json = refuse
r._resolve_remote_tag = offline
"""


def launcher(tree, pins, *, install=False):
    if not pins or any(not re.fullmatch(r"v[0-2]\.\d+\.\d+", tag) or
                       not re.fullmatch("[0-9a-f]{40}", pin) for tag, pin in pins.items()):
        raise ValueError("expected pinned lab releases")
    code = PINNED + ("""
from scripts.operator_bootstrap import install
source, tag, sha = argv
if sha != pins[tag] or not install(Path(source), tag, sha).is_file():
    raise RuntimeError("launcher unavailable")
""" if install else """
from scripts.solo_vps_cli import main
raise SystemExit(main(argv))
""")
    return "/usr/bin/python3", "-IB", "-c", code, tree, json.dumps(pins)


def guest_cli(tree, pins):
    python, flags, option, code, _, data = launcher(tree, pins)
    return shlex.join((python, flags, option, code)) + f' "{tree}" ' + shlex.quote(data)
