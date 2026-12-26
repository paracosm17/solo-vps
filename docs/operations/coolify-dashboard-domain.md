# Put the Coolify dashboard on HTTPS

Use this guide once you have registered the Coolify owner through the SSH tunnel. Set the dashboard domain in the instance settings, then verify sign-in and realtime access.

## Set the dashboard URL

1. In your DNS provider’s panel, create an **A** record for `coolify.example.com` using the VPS public IPv4 address. Substitute your hostname. If you use Cloudflare, choose **DNS only** for this setup. Publish an AAAA record only if IPv6 routes to this VPS and works over HTTPS.
2. In the left sidebar of Coolify, select **Settings → Configuration → General**.
3. Set **URL** to your full address, such as `https://coolify.example.com`, and select **Save**. The server's **IP Address/Domain** field is its SSH connection address. Keep `host.docker.internal` there for the built-in server.
4. Open the HTTPS address in a new tab. Check that the browser trusts the certificate and sign in there before closing your original SSH tunnel.

If the existing server shows **Proxy changes not applied**, review the settings in Coolify and select **Restart proxy**, then wait for **Proxy Running**. On a server with running apps, the proxy restart briefly interrupts routed traffic.

If this is a change to an existing dashboard address, update **Servers → your server → Sentinel → Configuration → Coolify URL** to match. Select **Sync** or **Restart** to apply the change. Wait for **Sentinel In Sync**.

## Check the server

On the VPS, in the Solo VPS directory as the configured administrator, run:

```bash
make verify-coolify
make audit
```

The check covers loopback dashboard and realtime endpoints and tests the managed target address for direct access to these ports. The raw management ports remain private.

| Path | TCP ports |
| --- | --- |
| Public SSH and HTTP/HTTPS proxy | 22, 80, 443 |
| Management on loopback | 8000, 6001, 6002 |

## Try the browser terminal

In **Servers → your server → Security → General**, find **Terminal access**. Select **Enable terminal** if you need this feature. Open **Terminal** for one running application, then run this read-only check:

```sh
id
pwd
printf 'terminal-ok\n'
```

The terminal displays the selected container’s user and working directory, followed by `terminal-ok`. It uses a realtime websocket through the same HTTPS route as the dashboard.

## Troubleshoot access

- **The dashboard fails over HTTPS.** Check the A record, any AAAA record, provider ports 80/443 and **Proxy Running**. Compare the browser address against the instance **URL**. Keep the private tunnel available during diagnosis.
- **The dashboard loads but the terminal fails.** Run `make verify-coolify`, check **Terminal access**, then inspect the failed WebSocket request in the browser's developer tools. With a passing server check, focus on the HTTPS proxy route and session. Keep port 6002 private and omit cookies, headers and tokens from reports.
- **Sentinel remains out of sync.** Check that its configured HTTPS URL is reachable from the VPS and that the VPS trusts its certificate.

See [Coolify DNS configuration](https://coolify.io/docs/knowledge-base/dns-configuration) and the [web terminal reference](https://coolify.io/docs/core/infrastructure/servers/web-terminal).
