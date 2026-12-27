"""Use one digest-locked upstream source if the Galaxy API itself returns 5xx."""
import hashlib
import http.client
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

VERSION = "13.0.1"
# ansible-collections/community.general, peeled tag 13.0.1
COMMIT = "d6d608a16fe5b2df85d1126cffbb443316eaed9b"
SHA256 = "a871cd5b44b98a4fa719c755b28621e318dbe61775655723c48aba8b2d31d9f3"
MAX_BYTES = 32 * 1024 * 1024
REQUIREMENTS = b'---\ncollections:\n  - name: community.general\n    version: "13.0.1"\n'


def unavailable(error):
    return any("https://galaxy.ansible.com" in line and re.search(r"HTTP Code: 5[0-9]{2}\b", line)
               for line in error.splitlines())


def fetch():
    conn = http.client.HTTPSConnection("codeload.github.com", timeout=45)
    try:
        conn.request("GET", "/ansible-collections/community.general/tar.gz/" + COMMIT)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("source unavailable")
        return response.read(MAX_BYTES + 1)
    finally:
        conn.close()


def offline(galaxy, destination, content):
    if len(content) > MAX_BYTES or hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("unverified archive")
    with tempfile.TemporaryDirectory(prefix="solo-collection-") as directory:
        stage = Path(directory)
        archive = stage / "source.tar.gz"
        archive.write_bytes(content)
        with tarfile.open(archive, "r:gz") as source:
            source.extractall(stage, filter="data")
        root = stage / ("community.general-" + COMMIT)
        if ("\nversion: " + VERSION + "\n") not in (root / "galaxy.yml").read_text():
            raise ValueError("version mismatch")
        subprocess.run([galaxy, "collection", "build", "--output-path", stage],
                       cwd=root, check=True, timeout=180)
        result = stage / ("community-general-" + VERSION + ".tar.gz")
        subprocess.run([galaxy, "collection", "install", "--offline", "--no-deps", "-p",
                        destination, result], check=True, timeout=180)


def install(argv):
    galaxy, *arguments = argv
    run = subprocess.run(argv, stderr=subprocess.PIPE)
    sys.stderr.buffer.write(run.stderr)
    if not run.returncode:
        return 0
    if (len(arguments) != 6 or arguments[:3] != ["collection", "install", "-r"] or arguments[4] != "-p"
            or not unavailable(run.stderr.decode(errors="replace"))
            or Path(arguments[3]).read_bytes() != REQUIREMENTS):
        return run.returncode
    print("Galaxy unavailable. Checking pinned community.general source from GitHub.", file=sys.stderr)
    offline(os.path.abspath(galaxy), os.path.abspath(arguments[5]), fetch())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(install(sys.argv[1:]))
    except (ValueError, OSError, tarfile.TarError, http.client.HTTPException, subprocess.SubprocessError):
        sys.exit("Unable to install the pinned collection. Check connectivity and source integrity.")
