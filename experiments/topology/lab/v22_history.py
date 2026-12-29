"""Select the reviewed 4.7.11 historical feed in an isolated guest fixture."""
import hashlib
from pathlib import Path

TOOL = "/opt/solo-lab/tests/lab_guided.py"
MARK = '    with patch.object(setup_host, "usable_addresses", lab_addresses):'
FEED = '''
        from scripts import stable_release
        upstream = stable_release.fetch

        def historical(host, path):
            if (host, path) == ("cdn.coollabs.io", "/coolify/versions.json"):
                return {"stable": {"coolify": {"version": "4.7.11"}}}
            return upstream(host, path)
        stable_release.fetch = historical
'''


def historical(guest):
    """Alter only the lab wrapper, including dispatch to the real systemd worker."""
    guest.stamp()
    original = (Path(__file__).resolve().parents[3] / "tests/lab_guided.py").read_text()
    if original.count(MARK) != 1:
        raise ValueError("Unexpected guest fixture")
    payload = original.replace(MARK, MARK + FEED).encode()
    compile(payload, TOOL, "exec")
    expected = hashlib.sha256(payload).hexdigest()
    actual = guest.ssh("sudo -n sha256sum " + TOOL).split()[0]
    if actual != expected:
        if actual != hashlib.sha256(original.encode()).hexdigest():
            raise ValueError("Foreign fixture")
        guest.transfer(f"""set -eu
sudo -n cmp /root/solo-vps/tests/lab_guided.py {TOOL}
sudo -n install -m 0600 /dev/stdin {TOOL}.new
echo '{expected}  {TOOL}.new' | sudo -n sha256sum -c - >/dev/null
sudo -n mv -T {TOOL}.new {TOOL}""", payload)
    if guest.ssh("sudo -n sha256sum " + TOOL).split()[0] != expected:
        raise ValueError("Fixture not installed")
    print("LAB historical CDN selection only, real upstream metadata and image checks", flush=True)
