# Audit the host security boundary

Run the read-only audit from the managed controller checkout after provisioning, changing firewall or deployment exposure, or completing a recovery.

```bash
make audit
```

The audit verifies the administrator, UFW, automatic updates and the Docker host baseline. It then inspects effective SSH settings, listeners and Docker publications independently. It checks for public bindings on canonical PostgreSQL and Redis ports, unexpected Docker publications, and sensitive Docker daemon TCP listeners. The report also covers the optional observability confidentiality boundary when enabled.

## Read the result

- `PASS` indicates that the audit observed the expected state for that check.
- A failing check or non-zero exit requires inspection before a further production change. Identify the listener or publication in the output. For a Coolify resource, review its port mappings and keep the service behind the proxy or on its private network as appropriate.
- `UNAVAILABLE` identifies evidence that this audit cannot collect. Use `make verify-coolify` for dedicated Coolify runtime checks, `make backup-status` for a configured off-site repository, and an isolated restore drill for recoverability.

UFW describes host-input rules. Docker publications also need inspection. Coolify’s management endpoints `8000/6001/6002` should bind to `127.0.0.1`; the public proxy uses TCP `80/443`. See [Firewall and public ports](firewall.md).

## Check the public path separately

From outside the VPS, open the application’s HTTPS health endpoint and check delivery through your [external uptime monitor](operations/external-uptime.md). Review the provider firewall in the hosting panel. The audit supplies host-side evidence; provider rules, DNS, application authorization and backup restoration require their own checks. Use [Verification](verification.md) when you need the full managed-platform baseline.
