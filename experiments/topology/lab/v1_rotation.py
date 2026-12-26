"""Test a new, distinct ingress certificate on an owned disposable pair."""
import sys
import time

import pair as p
from v1_pair import run, LAB
from v1_checks import bind, command, readback

PREPARE = """
cd /etc/solo-vps
test ! -e /var/lib/solo-vps/operation-guard/reservation.json
test ! -e renewal.key
openssl req -x509 -newkey rsa:2048 -nodes -days 3 -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -subj '/CN=Temporary Renewal Authority' -keyout renewal.key -out renewal-ca.crt
for version in first second; do
 openssl req -new -newkey rsa:2048 -nodes -subj '/CN=app.solo.test' -keyout "$version.key" -out "$version.csr"
 openssl x509 -req -in "$version.csr" -CA renewal-ca.crt -CAkey renewal.key -CAcreateserial -days 2 \
   -extfile names -out "$version.crt"
 cat "$version.crt" "$version.key" > "$version.pem"
 rm "$version.key"
done
rm renewal.key
cp first.pem ingress.pem
cat renewal-ca.crt
"""


def rotate():
    bind()
    before = command("plan")
    run("edge", "cd /etc/solo-vps && cp first.pem ready.pem && mv ready.pem ingress.pem")
    p.lab.require(command("status", expected=2)["reason_code"] == "CERT_NOT_LOADED",
                  "old certificate still served without warning")
    run("edge", "haproxy -c -f /etc/solo-vps/ingress.cfg && systemctl reload solo-ingress")
    time.sleep(1)
    after = command("plan")
    p.lab.require(before["plan_id"] != after["plan_id"] and not after["changes"], "renewal not detected")
    p.lab.require(command("apply", "--approve-plan", before["plan_id"], expected=2)["reason_code"]
                  == "PLAN_CHANGED", "old approval")
    run("edge", """
cd /etc/solo-vps
printf invalid >invalid.pem
mv invalid.pem ingress.pem
if systemctl reload solo-ingress; then exit 1; fi
""")
    p.lab.require(command("status", expected=2)["reason_code"] != "OK", "bad renewal accepted")
    run("edge", "cd /etc/solo-vps && cp first.pem ready.pem && mv ready.pem ingress.pem && systemctl reload solo-ingress")
    time.sleep(1)
    readback()
    print("PASS leaf rotation, stale approval and invalid reload with operator restoration")


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        bind()
        (LAB / "ingress-ca.pem").write_bytes(run("edge", PREPARE))
    elif sys.argv[1:] == ["rotate"]:
        rotate()
    else:
        raise SystemExit(2)
