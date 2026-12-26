# Firewall and public ports

Solo VPS configures UFW with incoming traffic denied by default and outgoing traffic allowed. The supported public entry points are SSH on TCP `22` and the Coolify web proxy on TCP `80` and `443`.

## Configure the web ports

In the active configuration reported by `make paths`, edit the existing `firewall.public_ports` list. The normal Coolify setup uses both web ports:

```yaml
firewall:
  public_ports:
    - 80
    - 443
```

The allowed list values are `80` and `443`, each at most once. TCP `22` is handled separately. Keep provider console access available and leave your working SSH session open during first activation.

`make apply` installs the host policy. On an already managed server, use `make verify-firewall` and `make audit` from the active controller checkout to inspect the current policy and publications. Verification measures UFW activation now and at boot, the allow rules and unexpected wildcard listeners.

## Check Docker and provider exposure

Docker publications have their own packet path. Coolify’s native proxy configuration publishes TCP `80/443`. Solo VPS also installs IPv4 and IPv6 ingress guards for the unsupported upstream proxy ports TCP `8080` and UDP `443`. These guards are restored before Docker starts and survive UFW reloads. Application containers can use internal port `8080`; expose them through the HTTP/HTTPS proxy. Coolify management ports `8000/6001/6002` stay on loopback.

In the provider panel, review the separate firewall or security group against the intended public ports, including IPv6 if your server advertises it. Confirm one new SSH session from your workstation and test the public application’s HTTPS health endpoint from outside the VPS.

If SSH becomes unreachable, use the provider console to inspect the saved host rules, current service state and provider firewall. Preserve the policy while identifying which rule blocks the expected connection.

See [SSH hardening](ssh-hardening.md), [Security audit](security-audit.md) and [Coolify installation](coolify-installation.md).
