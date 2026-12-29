"""Offline identity adapter for pinned, pre-transfer code in disposable labs only."""

from pathlib import Path
import json
import re
import shlex
import subprocess
import sys
import tempfile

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


def released(tag, sha):
    """Verify the archived version independently of the lab driver revision."""
    if not re.fullmatch(r"v2\.[01]\.0", tag) or not re.fullmatch("[a-f0-9]{40}", sha):
        raise ValueError("expected the full archived commit")
    actual = subprocess.check_output(["git", "rev-parse", "--verify", tag + "^{commit}"],
                                     cwd=ROOT, text=True).strip()
    if actual != sha:
        raise RuntimeError("checkout is missing the expected tag")
    checked({tag: sha})


def bundle(tag, sha):
    """Export a detached HEAD for the lab without changing the current checkout."""
    import pair
    released(tag, sha)
    dest = pair.HOME / ("controller.bundle" if tag == "v2.0.0" else "published.bundle")
    with tempfile.TemporaryDirectory(dir=pair.HOME) as d:
        target = Path(d) / "source"
        subprocess.run(["git", "clone", "-q", "--no-checkout", "--shared", "--no-tags",
                        "--", ROOT, target], check=True)
        subprocess.run(["git", "update-ref", "--no-deref", "HEAD", sha], cwd=target, check=True)
        out = Path(d) / "release.bundle"
        subprocess.run(["git", "bundle", "create", out, "HEAD"], cwd=target, check=True)
        if pair.lab.output("git", "bundle", "list-heads", out, cwd=ROOT) != sha + " HEAD":
            raise RuntimeError("unexpected bundle")
        dest.hardlink_to(out)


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
