"""Reject an extra private Docker port, including without a userspace proxy."""
import re

import pair as p
from v1_checks import PROFILE, bind, command, mini
from v1_pair import run


def exercise():
    bind()
    before = command("status")
    p.lab.require(before["completed"] == 8, "completed Mini required")
    data, public, _ = mini.load_profile(PROFILE)
    source, _ = mini.sources()
    with mini.connection("prod", data, public, source, False) as (_, rpc):
        rpc("verify")
        publication(rpc)
    after = command("plan")
    p.lab.require(after["membership"] == before["membership"] and after["changes"] == 0, "drift")
    print("PASS additional Docker publication rejected, cleaned, membership unchanged")


def publication(rpc):
    # No process serves HTTP here. Docker publishes a port on the synthetic
    # WireGuard address only, backed by a short-lived sleep process.
    identifier = run("prod", """
ip -4 addr show dev wgsolo | grep -q '10.66.7.2/32'
image=$(docker inspect --format '{{.Image}}' coolify-db)
docker run -d --rm --pull never -p 10.66.7.2:18999:8899 --entrypoint sleep "$image" 150
""").decode().strip()
    p.lab.require(re.fullmatch("[a-f0-9]{64}", identifier), "bad id")
    try:
        try:
            rpc("verify")
        except mini.Blocked as exc:
            p.lab.require(str(exc) == "EXTRA_LISTENER", "unexpected refusal")
        else:
            raise RuntimeError("stale publication check")
        print("PASS changed publication refused inside the existing SSH session")
        p.lab.require(command("status", expected=2)["reason_code"] == "EXTRA_LISTENER",
                      "additional publication accepted")
    finally:
        run("prod", "docker rm -f " + identifier)


if __name__ == "__main__":
    exercise()
