"""Owner and node checks over authenticated HTTPS without proxy or redirect support."""
from base64 import b64encode
from contextlib import closing
import hmac
import http.client
import secrets
import ssl
import time

from metrics import receiver, series as s
from scripts.existing_common import require, Stop


def request(site, method, path, status, *, body=None, headers=None, limit=0):
    require(s.endpoint(site), "BAD_PROFILE")
    try:
        with closing(http.client.HTTPSConnection(site, port=443, timeout=10,
                                                  context=ssl.create_default_context())) as conn:
            conn.request(method, path, body=body, headers=headers or {})
            with conn.getresponse() as response:
                require(response.status == status and not response.getheader("Location"), "CHECK_ROUTE")
                data = response.read(limit + 1)
                require(len(data) <= limit, "CHECK_ROUTE")
                return data, response.headers
    except (OSError, http.client.HTTPException):
        raise Stop("CHECK_HTTPS") from None


def probe(kit):
    site = kit["site"]
    for path in ("/", "/history.json", "/charts.js", "/charts.css"):
        _, headers = request(site, "GET", path, 401)
        require(headers.get("WWW-Authenticate") == 'Basic realm="Solo VPS"', "CHECK_PROTECTION")
    request(site, "POST", s.POST, 404, body=b"{}",
            headers={"Content-Type": "application/json", "X-Edge-Signature": "v1=" + "0"*64})
    recent, latest, _ = report(kit)
    return recent, latest


def report(kit, sample=None):
    site = kit["site"]
    key = bytes.fromhex(kit["ingest"])
    nonce = secrets.token_hex(16)
    body = s.encode(dict(node=kit["node"], nonce=nonce, sent_ms=s.now(), sample=sample))
    data, headers = request(site, "POST", s.PROBE, 200, limit=512, body=body,
                            headers={"Content-Type": "application/json", "X-Edge-Signature": s.proof(key, body)})
    require(headers.get_all("X-Edge-Proof") == [s.proof(key, data, response=True)], "CHECK_PAIR")
    result = s.decode(data)
    require(set(result) == {"nonce", "recent", "latest", "matched"} and result["nonce"] == nonce
            and type(result["matched"]) is bool
            and type(result["recent"]) is int and type(result["latest"]) is int
            and 0 <= result["recent"] <= s.MAX_POINTS and (result["latest"] == 0 if not result["recent"]
            else -60_000 <= s.now() - result["latest"] <= 240_000), "CHECK_PAIR")
    return result["recent"], result["latest"], result["matched"]


def inspect(kit, password):
    """Authenticate only after checking the site, the pairing key and refusals."""
    require(len(password) == 64 and hmac.compare_digest(s.digest(password), kit["reader_sha256"]), "READER_KEY")
    site = kit["site"]
    require(probe(kit)[0] >= 3, "WAIT_FOR_SAMPLES")
    auth = "Basic " + b64encode(b"owner:" + password).decode("ascii")
    blobs, policy = receiver.assets(site)

    def get(path, size):
        data, headers = request(site, "GET", path, 200, limit=size, headers={"Authorization": auth})
        require(headers.get("Cache-Control") == "private, no-store"
                and headers.get("Content-Security-Policy") == policy, "CHECK_PROTECTION")
        return data

    for name, expected in blobs.items():
        path = "/" if name == "index.html" else "/" + name
        require(get(path, len(expected)) == expected, "ASSET_MISMATCH")

    def samples():
        data = s.validate_archive(get("/history.json", 4 << 20), kit["node"])
        require(abs(s.now() - data["now_ms"]) <= 60_000, "CHECK_TIME")
        return data

    first = samples()
    time.sleep(40)
    second = samples()
    progress(first, second)
    return dict(reason_code="CHARTS_VERIFIED", changes=0, first=len(first["points"]), second=len(second["points"]),
                node=kit["node"], latest_ms=second["points"][-1][0], offsite="UNCHECKED", live_probe=True)


def progress(old, new):
    first, second = old["points"], new["points"]
    by_time = {p[0]: p for p in second}
    require(new["now_ms"] > old["now_ms"] and second[-1][0] > first[-1][0] and first[-1][0] in by_time
            and all(by_time.get(p[0]) == p for p in first if p[0] >= new["now_ms"] - s.WEEK), "CHECK_PROGRESS")
