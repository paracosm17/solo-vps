"""Exercise Coolify's own resource alongside the original independent canary."""
import subprocess
import time

import mini
from mini import p, need


def check():
    state = mini.read()
    need(state["index"] == len(mini.ACTIONS), "transition incomplete")
    mini.check_completed(state)
    source = (p.HERE / "resource.py").read_bytes()
    for stage in ("v1", "v2", "restart"):
        result = p.invoke("prod", "sudo -n /usr/bin/python3 -IBu -",
                          source + f"\nrun({stage!r})\n".encode(), check=False, timeout=540)
        print(result.stdout.decode().strip())
        if result.returncode:
            raise RuntimeError("guest deployment")
        expected = b"v1" if stage == "v1" else b"v2"
        for role in ("edge", "prod"):
            for _ in range(20):
                r = subprocess.run(["curl", "-qfsS", "--noproxy", "*", "--max-time", "6", "--cacert",
                                    p.HOME / "certificate.crt", "--connect-to",
                                    "app.solo.test:443:127.0.0.1:" + str(p.port(role, True)),
                                    "https://app.solo.test/p2/"], capture_output=True)
                if role == "prod" or (r.returncode == 0 and r.stdout.strip() == expected):
                    break
                time.sleep(2)
            if role == "prod":
                need(r.returncode in (7, 28, 35, 52, 56) and not r.stdout, "direct connection")
            else:
                need(r.returncode == 0 and r.stdout.strip() == expected, "wrong managed response")
        mini.copy_data.tls("edge")
        print("PASS", stage, "managed HTTPS, direct denied, original canary intact")


if __name__ == "__main__":
    check()
