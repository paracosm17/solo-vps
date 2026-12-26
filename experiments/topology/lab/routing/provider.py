"""Local Cloudflare-shaped read and change fixture. No network or cloud credentials."""
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "discovery"))
import providers
import demo
from transport import Stop, require

from .configs import DIRECT, APEX, PROXY, VIA, PANEL, HOOK, MOVE

ACCOUNT = "a" * 32
ZONE = "b" * 32
ZONE_URL = "/zones/" + ZONE
TUNNEL_URL = "/accounts/" + ACCOUNT + "/cfd_tunnel/"
EDGE = "00000000-0000-4000-8000-000000000001"
PROD = "00000000-0000-4000-8000-000000000002"
CLIENTS = {EDGE: "00000000-0000-4000-8000-000000000003", PROD: "00000000-0000-4000-8000-000000000004"}


def profile(moved):
    routes = [dict(name=name, policy="direct", address="192.0.2.2", address6="2001:db8:3::2")
              for name in (DIRECT, APEX, "*." + APEX)]
    routes.append(dict(name=PROXY, policy="cf_proxy", address="192.0.2.3", address6="2001:db8:3::3"))
    for name in (VIA, PANEL, HOOK, MOVE):
        ingress = name == VIA or (name == MOVE and not moved)
        routes.append(dict(name=name, policy="tunnel_ingress" if ingress else "tunnel_prod",
                           tunnel=EDGE if ingress else PROD, connector=CLIENTS[EDGE if ingress else PROD],
                           origin="https://127.0.0.1:443" if ingress else "https://127.0.0.1:9446"))
    data = demo.profile()
    data["nodes"]["one"]["ip"] = "198.51.100.2"
    data["nodes"]["edge"]["web_ips"] = ["192.0.2.2", "192.0.2.3", "2001:db8:3::2", "2001:db8:3::3"]
    data["cf"].update(zone=ZONE, account=ACCOUNT, domain="p3.test")
    data.update(routes=[dict(r, target="one") for r in routes], s3=None)
    providers.validate(data)
    return data


class Fixture:
    """Exclusive ownership and revision checks model lab preconditions only."""
    def __init__(self):
        self.zone = dict(id=ZONE, name="p3.test", account=dict(id=ACCOUNT), status="active", paused=False)
        self.rows = {}
        self.rules = {EDGE: [], PROD: []}
        self.connected = CLIENTS.copy()
        self.revision = 1
        for i, item in enumerate(profile(False)["routes"]):
            name = item["name"]
            tunnel = item.get("tunnel")
            self.rows[name] = dict(id=str(i), name=name, type="CNAME" if tunnel else "A",
                                   content=tunnel + ".cfargotunnel.com" if tunnel else item["address"],
                                   proxied=item["policy"] != "direct")
            if not tunnel:
                self.rows[name + "/6"] = dict(self.rows[name], id=f"v6-{i}", type="AAAA", content=item["address6"])
            if tunnel:
                self.rules[tunnel].append(dict(hostname=name, service=item["origin"],
                                               originRequest=dict(originServerName=name, httpHostHeader=name)))

    def get(self, url):
        if url == ZONE_URL:
            return dict(result=self.zone)
        if url == ZONE_URL + "/dns_records?page=1&per_page=100&order=name":
            rows = list(self.rows.values())
            return dict(result=rows, result_info=dict(page=1, total_pages=1, count=len(rows), total_count=len(rows)))
        for uid, connector in self.connected.items():
            if url == TUNNEL_URL + uid:
                return dict(result=dict(id=uid, status="healthy", connections=[
                    dict(client_id=connector, is_pending_reconnect=False)]))
            if url == TUNNEL_URL + uid + "/configurations":
                rules = self.rules[uid] + [dict(service="http_status:404")]
                return dict(result=dict(tunnel_id=uid, config=dict(ingress=rules)))
        raise Stop("UNKNOWN_REQUEST")

    def verify(self, moved):
        evidence = providers.cloudflare(profile(moved), self.get)
        require(evidence["tunnels"] == 4 and evidence["connector_placement"] == "UNKNOWN")

    def switch(self, zone, key, revision, *, lose_reply=False):
        require(zone == ZONE and key == MOVE and revision == self.revision, "CONFLICT")
        self.verify(False)
        rule, = [r for r in self.rules[EDGE] if r["hostname"] == key]
        self.rules[EDGE].remove(rule)
        self.rules[PROD].append(dict(rule, service="https://127.0.0.1:9446"))
        self.rows[key]["content"] = PROD + ".cfargotunnel.com"
        self.revision += 1
        if lose_reply:
            raise TimeoutError


def exercise():
    fixture = Fixture()
    fixture.verify(False)
    for mutate, reason in (
        (lambda f: f.zone.update(name="foreign.test"), "ZONE_CONFLICT"),
        (lambda f: f.rows[PROXY].update(proxied=False), "PROXY_CONFLICT"),
        (lambda f: f.rules[EDGE][0]["originRequest"].update(noTLSVerify=True), "ORIGIN_CONFLICT"),
        (lambda f: f.rules[EDGE].insert(0, dict(hostname="*.p3.test")), "TUNNEL_SHADOWED"),
        (lambda f: f.connected.update({PROD: "wrong"}), "CONNECTOR_UNKNOWN"),
        (lambda f: f.switch("other", MOVE, 1), "CONFLICT"),
        (lambda f: f.switch(ZONE, PANEL, 1), "CONFLICT"),
        (lambda f: f.switch(ZONE, MOVE, 2), "CONFLICT"),
    ):
        other = deepcopy(fixture)
        try:
            mutate(other)
            other.verify(False)
        except Stop as exc:
            require(str(exc) == reason and other.revision == 1, "WRONG_FAILURE")
        else:
            raise AssertionError(reason)
    try:
        fixture.switch(ZONE, MOVE, 1, lose_reply=True)
    except TimeoutError:
        fixture.verify(True)
    require(fixture.revision == 2)
    print("PASS synthetic CF account, conflicts, read-after-timeout")
    return Fixture()
