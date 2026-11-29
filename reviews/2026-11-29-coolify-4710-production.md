# Coolify 4.7.10 — bounded production V5 (2026-11-29)

## Source and target

- Existing maintained production VPS; operator-authorized direct test through the configured SSH alias. No new server, clone directory, or published-tag mutation.
- Exact Solo VPS candidate source: `8c82ebf5dafc48a2c92958eca80bbd60a0fce5f7`, PR [#44](https://github.com/paracosm17/solo-vps/pull/44).
- Managed transition: Coolify **4.7.8 → 4.7.10**. Sentinel remains **1.1.5**; Traefik remains **3.7.16**.
- See [source review](2026-11-29-coolify-4710-source.md) for official upstream changes, artifact hashes, no-migration finding and compatibility boundaries.

## Preflight and source checks

| Check | Result |
| --- | --- |
| Existing checkout / external paths | Clean `~/solo-vps`; external config, inventory and toolchain preserved |
| `make setup` | PASS |
| `make validate` | PASS; pinned QA packages available |
| `make doctor` | PASS |
| `make updates-plan` | PASS |
| `make verify-firewall` | PASS: `ok=20 changed=0 failed=0` |
| `make coolify-upgrade-preflight` | PASS: observed 4.7.8, target 4.7.10, mutation=false; `ok=41 changed=0 failed=0 skipped=2` |

Ansible lint emitted an environment PATH-altered warning from the pinned QA virtualenv but exited successfully; no lint failures were reported.

## Guarded upgrade and verification

- Guarded `make coolify-upgrade`: **PASS**, `ok=141 changed=9 failed=0 skipped=5`.
- Managed marker: `coolify_version=4.7.10`.
- Protected upgrade transaction marker absent after completion; mandatory local control-plane checkpoint retained.
- `make verify-coolify`: **PASS**, `ok=57 changed=0 failed=0`.
- `make verify`: **PASS**, `ok=164 changed=0 failed=0`.
- `make audit`: **PASS**, `ok=96 changed=0 failed=0`, `warnings=[]`.
- Coolify `docker.io/coollabsio/coolify:4.7.10` running/healthy. PostgreSQL 15-alpine, Redis 7-alpine, Sentinel 1.1.5 and Traefik 3.7.16 healthy.
- **17/17 containers running.** Existing application containers retained their pre-upgrade uptime; no mass redeploy/restart was performed.
- Public dashboard HTTPS returned **200**; loopback `http://127.0.0.1:8000/api/health` returned **200**.
- Verifier confirmed the existing proxy policy and management ports 8000/6001/6002 remained loopback-only.
- `/var/run/reboot-required` remains present; no reboot was performed.

## Audit boundaries and limitations

The host audit reports no clear violations and an empty warnings list, but it explicitly leaves several areas unverified:

- staged SSH hardening is reported as pending;
- off-site backup repository status is unavailable to this host-local audit;
- an independent database restore was not performed;
- external monitoring/independent reachability is not performed by the host-local audit.

No additional off-site or application backups were created for this update at operator request. The mandatory local control-plane checkpoint succeeded and was retained; it is not an independent VPS-loss or application-data restore test.

No application-specific business transaction, controlled API deployment, Compose application redeploy, cross-repository PR preview, clean-install V4, new disposable V3 or independent recovery exercise is claimed. Existing app containers remaining running/healthy is evidence of no observed collateral restart, not proof of every application function. Coolify API deployment queue behavior and changed Compose network semantics were not separately exercised by this maintenance update.

## Qualification

This is **bounded V5 for the observed managed Coolify platform upgrade and read-only host/control-plane checks**. It does not qualify a fresh install, app-specific deployment flow, persistent data after a future redeploy, backup freshness, or independent restore. A future proxy upgrade to Traefik 3.8.x remains a separate lifecycle and was intentionally not performed here.
