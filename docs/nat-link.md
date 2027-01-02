# Connect across providers behind NAT

**[One Coolify panel, separate ingress and multiple application servers](regional.md)** · Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default.

Suppose the application behind NAT already accepts TLS on `127.0.0.1:12443`. The reachable SSH gateway needs it on `127.0.0.1:12444`. The application node initiates the connection. Only the gateway needs a reachable address. The application node needs no dedicated public IPv4.

`bin/solo-vps mcp start --goal nat-link` shows prerequisites. The link grants no panel access, registers no [worker](workers.md) and changes neither DNS nor ingress. Workers require a separate private network. [Guided setup](setup.md) still requires a public address. The operator owns application authentication and public routing.

## Prepare both ends

Use a verified full checkout on each host. Allocate dedicated unprivileged accounts without sudo and a private directory `D` on each side. Use an absolute path without spaces, symlinks or third-party write access. Adapt `link.json` below with the actual names and unused ports. Keep administrative keys separate.

```json
{
  "gateway": "entry.example.com",
  "login": "solo-link-demo",
  "ssh_port": 22,
  "listen": 12444,
  "target": 12443,
  "tls_name": "app.example.com"
}
```

Generate a key in a new empty directory on the application side. The service runs unattended. Keep `identity` there only, mode 0600. Send just `client.pub` to the gateway. Both directories need `service.pem` with one service leaf certificate and `known_hosts` containing one line `solo-entry ssh-ed25519 BASE64`. Obtain the real gateway key over a separate trusted channel. Never trust an unauthenticated first response.

```bash
umask 077
ssh-keygen -q -t ed25519 -N "" -f "$D/identity"
cp "$D/identity.pub" "$D/client.pub"
```

Run `plan` as each directory’s owner. Check the settings, keys, certificate, ports and matching `plan` values over a separate channel. Set `PIN` to the reviewed value. Repeat this review after any change including certificate renewal.

```bash
bin/solo-vps nat-link plan "$D"
```

## Restrict the gateway and check delivery

Review both outputs on the gateway. An administrator installs the rule for the dedicated user and one key line in the specified `AuthorizedKeysFile`. Retain console access. Before activation check `sshd -t` and effective `sshd -T -C` for the actual connection. Exclude alternate admission paths for the account, including trusted SSH certificate authorities. Check existing `AllowUsers`, `Match` and file permissions.

```bash
bin/solo-vps nat-link policy "$D" --expect "$PIN"
bin/solo-vps nat-link key "$D" --expect "$PIN"
```

Check `sshd -T -C` for `AuthorizedKeysCommand none`, `TrustedUserCAKeys none` and `PubkeyAcceptedAlgorithms ssh-ed25519`.

Require `PermitListen 127.0.0.1:12444`, `GatewayPorts no`, `MaxSessions 0` and `AllowTcpForwarding remote`. `PermitListen` limits the listener. A client with a stolen key can change the target. Each consumer must check the service name and pinned certificate on every connection. Other local processes can reach loopback too. Authenticate requests at the application layer.

The application node runs `run` in the foreground. In a separate terminal run `check` on the gateway.

```bash
bin/solo-vps nat-link run "$D" --expect "$PIN"
```

```bash
bin/solo-vps nat-link check "$D" --expect "$PIN"
```

`TLS_VERIFIED` verifies TLS 1.3, name and certificate at observation time. Check `ss -lnt` and request a fresh application challenge. Refuse `CHECK_LINK`, `CHECK_PROFILE`, `TLS_MISMATCH`, an extra port or an unknown key. Private delivery says nothing about public availability.

## Reconnect and remove

Use an external supervisor for automatic reconnect. Example systemd service section on the application node follows. Substitute a dedicated local user, absolute paths and the verified value for `PLAN`. The administrator installs the service.

```ini
[Service]
User=solo-outbound
ExecStart=/opt/solo-vps/bin/solo-vps nat-link run /etc/solo-link --expect PLAN
Restart=always
RestartSec=10s
KillMode=control-group
NoNewPrivileges=yes
```

During a test window interrupt only this client. Verify listener removal, fresh TLS and a second challenge. To roll back, first withdraw the dependent route. Stop and disable just this unit, revoke its key, end any remaining session and confirm both listener removal and login rejection. Remove the dedicated rules after checking the configuration. Preserve administrative access.
