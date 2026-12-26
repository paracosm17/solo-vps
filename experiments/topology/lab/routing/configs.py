"""Fixed .test policy set. No executable input from DNS, CLI or environment."""
from pathlib import Path

ROOT = Path("/run/solo-p3")
DIRECT = "direct.p3.test"
APEX = "demo.p3.test"
CHILD = "blue.demo.p3.test"
PROXY = "proxy.p3.test"
VIA = "via.p3.test"
PANEL = "panel.p3.test"
HOOK = "hook.p3.test"
MOVE = "move.p3.test"
APP = "127.0.0.1:17301"
DIRECT_PORT = 9443
PROXY_PORT = 9444
VIA_PORT = 9445
LOCAL_PORT = 9446


def haproxy(moved):
    sections = ["""global
    user haproxy
    group haproxy
defaults
    mode tcp
    timeout connect 3s
    timeout client 12s
    timeout server 12s
"""]
    for role, addrs, names, port in (
        ("direct", ["192.0.2.2", "[2001:db8:3::2]"], [DIRECT, APEX], DIRECT_PORT),
        ("cf", ["192.0.2.3", "[2001:db8:3::3]"], [PROXY], PROXY_PORT),
        ("via", ["127.0.0.1"], [VIA] if moved else [VIA, MOVE], VIA_PORT),
    ):
        rules = [f"listen {role}"]
        for ip in addrs:
            rules.append(f"    bind {ip}:443")
        if role == "cf":
            rules.append("    tcp-request connection reject unless { src 192.0.2.11 2001:db8:3::11 }")
        rules.extend(["    tcp-request inspect-delay 2s", "    acl allowed req.ssl_sni -i " + " ".join(names)])
        if role == "direct":
            rules.append(r"    acl allowed req.ssl_sni -m reg -i ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.demo\.p3\.test$")
        rules.extend(["    tcp-request content accept if { req.ssl_hello_type 1 } allowed",
                      "    tcp-request content reject if { req.ssl_hello_type 1 }",
                      "    tcp-request content reject if WAIT_END",
                      f"    server prod 192.168.247.2:{port}"])
        sections.append("\n".join(rules))
    return "\n".join(sections) + "\n"


def endpoint(listen, names, cert, body):
    # No HTTP/2, no shared TLS backend across origin policies. A second request
    # on an existing connection is subject to the same authority comparison.
    bindings = "\n".join(f"listen {addr} ssl;" for addr in listen)
    return f"""
    server {{
        {bindings}
        server_name {' '.join(names)};
        ssl_certificate {ROOT}/{cert}.crt;
        ssl_certificate_key {ROOT}/{cert}.key;
        if ($ssl_server_name != $host) {{ return 421; }}
        if ($http_host != $host) {{ return 421; }}
        {body}
    }}"""


def nginx(servers):
    return f"""worker_processes 1;
pid {ROOT}/nginx.pid;
error_log {ROOT}/nginx.log warn;
events {{ worker_connections 256; }}
http {{
    access_log off;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_tickets off;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header X-P3-Access "";
    proxy_connect_timeout 2s;
    proxy_read_timeout 4s;
    proxy_next_upstream off;
    proxy_ssl_session_reuse off;
    client_max_body_size 4k;
    {' '.join(servers)}
}}
"""


def origin(registered, moved):
    servers = []
    for port, names, policy in (
        (DIRECT_PORT, [DIRECT, APEX] + ([CHILD] if registered else []), "direct"),
        (PROXY_PORT, [PROXY], "cf_proxy"),
        (VIA_PORT, [VIA] if moved else [VIA, MOVE], "tunnel_ingress"),
        (LOCAL_PORT, [PANEL, HOOK] + ([MOVE] if moved else []), "tunnel_prod"),
    ):
        ips = ["127.0.0.1"] if port == LOCAL_PORT else ["192.168.247.2"]
        if port == DIRECT_PORT:
            ips += ["198.51.100.2", "[2001:db8:4::2]"]  # bypass positive control before sealing
        bindings = [f"{ip}:{port}" for ip in ips]
        for addr in bindings:
            servers.append("server { listen " + addr + " ssl default_server; ssl_reject_handshake on; return 421; }")
        for name in names:
            body = ""
            if name == PROXY:
                body += f"ssl_client_certificate {ROOT}/zone.ca; ssl_verify_client on;\n"
            if name == HOOK:
                body += f"location = /events {{ proxy_pass http://{APP}; }}"
            elif name == PANEL:
                body += "location = /api/health { proxy_pass http://127.0.0.1:8000; }"
            else:
                body += f"""add_header X-Policy {policy};
                add_header X-Site {name};
                location = /canary {{
                    proxy_set_header Host app.solo.test;
                    proxy_ssl_server_name on;
                    proxy_ssl_name app.solo.test;
                    proxy_ssl_verify on;
                    proxy_ssl_trusted_certificate /opt/solo-lab/ca.crt;
                    proxy_pass https://127.0.0.1:443;
                }}
                location = /ws {{ proxy_pass http://{APP}; }}"""
            servers.append(endpoint(bindings, [name], "origin", body + "\nlocation / { return 404; }"))
    return nginx(servers)


def front(moved, access):
    servers = []
    addresses = ["127.0.0.2:443", "[::1]:443"]
    for addr in addresses:
        servers.append("server { listen " + addr + " ssl default_server; ssl_reject_handshake on; return 421; }")
    for name in (PROXY, VIA, PANEL, HOOK, MOVE):
        options = ""
        if name == PROXY:
            dest = "192.0.2.3:443"
            options = f"""proxy_bind 192.0.2.11;
            proxy_ssl_certificate {ROOT}/zone.crt;
            proxy_ssl_certificate_key {ROOT}/zone.key;"""
        elif name == VIA or (name == MOVE and not moved):
            dest = "127.0.0.1:17443"
        else:
            dest = "127.0.0.1:17444"
        if name == PANEL:
            options += f'if ($http_x_p3_access != "{access}") {{ return 403; }}'
        servers.append(endpoint(addresses, [name], "front", f"""
            {options}
            proxy_ssl_name {name};
            proxy_ssl_server_name on;
            proxy_ssl_verify on;
            proxy_ssl_verify_depth 3;
            proxy_ssl_trusted_certificate {ROOT}/ca.crt;
            location / {{ proxy_pass https://{dest}; }}
        """))
    return nginx(servers)
