"""Isolated loopback transport for the release Test Lab, no host TAP configuration."""
import sys
from unittest.mock import patch

import pair as p
from scripts import solo_lab_platform as platform

lab = p.lab
proof = lab.proof
PORT = 28620
HTTPS = 28640
transport = ["-oHostName=127.0.0.1", "-p", str(PORT)]


class LocalGuest(platform.Guest):
    def check(self):
        lab.require(self.work == lab.owned(p.work("prod")) and self.version == "26.04", "unexpected target")
        lab.require(lab.monitor(self.work, "query-status")["running"], "guest stopped")
        p.pin("prod")
        lab.require(self.hosts.read_bytes() == (self.work / "pins").read_bytes(), "bad pin")

    def get(self, host=platform.PANEL, path="/api/health"):
        return lab.output("curl", "-qfsS", "--noproxy", "*", "--max-time", "6", "--connect-to",
                          f"{host}:443:127.0.0.1:{HTTPS}", "--cacert", self.work / "ca.crt",
                          "https://" + host + path)


def start(version):
    root = p.HOME.parent
    lab.require(p.HOME.name == "solo-p2.release" and (root / ".own-lab").is_file(), "wrong lab")
    disk, checksum = lab.image(root, version)
    print("Signed image", version, checksum)
    p.start("prod", disk)
    p.pin("prod")
    w = lab.owned(p.work("prod"))
    (w / "known_hosts").write_bytes((w / "pins").read_bytes())
    (w / "version").write_text(version)
    p.invoke("prod", "test ! -e /usr/bin/docker && test ! -e /data/coolify", root=True)


def run(action):
    original = proof.ssh_command
    environment = proof.make_env
    lab.require(p.HOME.name == "solo-p2.release", "wrong lab")
    p.port = lambda role, tls=False: HTTPS if tls else PORT

    def tunnel(key, hosts, user, target, cmd):
        lab.require(target == lab.GUEST and hosts == lab.owned(p.work("prod")) / "known_hosts", "unsafe target")
        return ["ssh", *transport, *original(key, hosts, user, target, cmd)[1:]]

    def env(*args):
        result = environment(*args)
        result["ANSIBLE_SSH_ARGS"] = " ".join(transport) + " " + result["ANSIBLE_SSH_ARGS"]
        return result

    if action == "destroy":
        lab.destroy(p.work("prod"))
        return
    if action == "boot":
        start("26.04")
        return
    with patch.object(proof, "ssh_command", tunnel), patch.object(proof, "make_env", env):
        target = LocalGuest(p.work("prod"))
        if action == "prepare":
            target.prepare(origin=True)
        elif action == "onboard":
            target.onboard()
        elif action == "upgrade":
            target.reviewed()
        elif action == "replay":
            target.verify()
            target.replay()
        else:
            raise ValueError("unknown operation")
    print("PASS", action)


if __name__ == "__main__":
    run(*sys.argv[1:])
