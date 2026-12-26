"""Entirely synthetic. Same reducers as the operator-selected discovery."""
from email.message import Message

NOW = 1735689600
ZONE, ACCOUNT = "a"*32, "b"*32
TUNNEL = "11111111-1111-1111-1111-111111111111"
CONNECTOR = "22222222-2222-2222-2222-222222222222"
DOMAIN = "example.org"
PANEL = "panel." + DOMAIN
ADDRESS = "192.0.2.1"


def profile():
    def node(index, role):
        return dict(role=role, ip="192.0.2." + str(index), machine=str(index)*64,
                    user="observer", key="/unused", known_hosts="/unused")
    return dict(schema=1, mode="mini", nodes={"edge": node(1, "ingress"), "one": node(2, "controller")},
                routes=[dict(name="*.demo.example.org", policy="direct", target="one", address=ADDRESS),
                        dict(name=PANEL, policy="tunnel_prod", target="one", origin="https://127.0.0.1:443", acme=True,
                             tunnel=TUNNEL, connector=CONNECTOR)],
                cf=dict(zone=ZONE, account=ACCOUNT, domain=DOMAIN, token="unused-fixture"),
                s3=dict(endpoint="objects.example.org", bucket="demo-backup", style="path",
                        region="test-1", prefix="panel/snapshots/", max_age=3600,
                        access_key="unused", secret_key="unused"))


def probe(node):
    docker = node["role"] != "ingress"
    return dict(machine=node["machine"], os="ubuntu", release="24.04", arch="x86_64",
                bound=[22] if docker else [22, 443], local=[8000] if docker else [],
                docker=docker, socket=docker, guide=False, engine="29.0.0" if docker else "UNKNOWN")


def cloud(path, token):
    if path == "/zones/" + ZONE:
        return dict(result=dict(id=ZONE, account=dict(id=ACCOUNT), name=DOMAIN,
                                status="active", paused=False))
    if "/dns_records?" in path:
        page = int(path.split("page=")[1].split("&")[0])
        first = dict(id="1", name="*.demo.example.org", type="A", content=ADDRESS, proxied=False)
        second = dict(id="2", name=PANEL, type="CNAME", content=TUNNEL + ".cfargotunnel.com", proxied=True)
        return dict(result=[[first], [second]][page - 1],
                    result_info=dict(count=1, total_pages=2, page=page, total_count=2))
    if path.endswith("/" + TUNNEL):
        return dict(result=dict(id=TUNNEL, status="healthy",
                                connections=[dict(client_id=CONNECTOR, is_pending_reconnect=False)]))
    if path.endswith("/configurations"):
        rule = dict(hostname=PANEL, service="https://127.0.0.1:443",
                    originRequest=dict(originServerName=PANEL))
        acme = dict(hostname=PANEL, service="http://127.0.0.1:80", path="^/[.]well-known/acme-challenge/[^/]+$")
        return dict(result=dict(tunnel_id=TUNNEL, config=dict(ingress=[acme, rule, dict(service="http_status:404")])))
    raise AssertionError("unexpected endpoint")


def storage(profile, method, key="", params=None):
    if method == "HEAD":
        assert key == "panel/snapshots/new"
        headers = Message()
        headers["ETag"] = '"demo"'
        headers["Content-Length"] = "10"
        return b"", headers
    assert method == "GET"
    more = "continuation-token" not in params
    continuation = ("<NextContinuationToken>next</NextContinuationToken>" if more
                    else "<ContinuationToken>next</ContinuationToken>")
    minute = "10" if more else "59"
    suffix = "old" if more else "new"
    return (f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
            f'<Name>demo-backup</Name><Prefix>panel/snapshots/</Prefix><KeyCount>1</KeyCount>'
            f'<IsTruncated>{str(more).lower()}</IsTruncated>{continuation}'
            f'<Contents><Key>panel/snapshots/{suffix}</Key><Size>10</Size><ETag>"demo"</ETag>'
            f'<LastModified>2024-12-31T23:{minute}:00Z</LastModified></Contents>'
            f'</ListBucketResult>').encode(), None


def simulate(discover):
    return discover(profile(), probe, cloud, storage, NOW)
