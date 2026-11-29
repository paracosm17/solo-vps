# Coolify 4.7.10 — source candidate and compatibility review

Date: 2026-11-29. Latest official stable upstream release observed: [v4.7.10](https://github.com/coollabsio/coolify/releases/tag/v4.7.10), published 2026-11-28. [v4.7.9](https://github.com/coollabsio/coolify/releases/tag/v4.7.9) and v4.7.10 were reviewed. Candidate transition: **4.7.8 → 4.7.10**, direct; do not install 4.7.9 separately.

## Existing host and scope

- Current published Solo VPS: v0.2.8 at `777da8cbba93644cac5d541cddf1fde53db50e35`.
- Maintained host read-only observation before candidate: managed Coolify `4.7.8`, Sentinel `1.1.5`, Traefik `3.7.16`, control-plane transaction marker absent, core containers healthy. No mutation during this initial inspection.
- The candidate changes the Coolify release manifest and user-facing compatibility notes only. No Ansible runtime code or host policy change is needed for this upstream transition.
- The upstream artifact/compatibility review was initially V1. The subsequent [maintained-host production record](2026-11-29-coolify-4710-production.md) records the completed 4.7.8 → 4.7.10 transition at bounded V5; it does not claim a new clean-install V4 or application/restore qualification.

## Upstream artifact comparison

Compared official GitHub tag files directly at v4.7.8 and v4.7.10; recalculated SHA-256 from file contents. All three files consumed by Solo VPS are byte-identical:

| File | SHA-256 (both tags) | Git blob ID (both tags) |
| --- | --- | --- |
| `docker-compose.yml` | `2532ee9258e10ad4e86cb3c2b46c29fe9329f5a0dace0f7da410744feec279bd` | `c4fc1233a6081ef26f88e399017498c6b9aa305b` |
| `docker-compose.prod.yml` | `96c2cdac4146ab8f62a607fb4902a764aa95392eef6079b896530cec955919d9` | `0d2481482e497570507386ffa907e90fc914b69d` |
| `.env.production` | `7895e54f7c9d40063e76afec9b35839048d91e5c3b5107d64ea49ef6987c304a` | `c6990a51d4ca10518bdc78c4eeccaff8eebf6ebd` |

This does **not** mean the update is a no-op: the Coolify application image tag changes from 4.7.8 to 4.7.10. The manifest retains exact SHA-256 artifact verification even though these particular source artifacts did not change.

The tag comparison covers 50 commits / 125 changed files and reports **no added, modified or removed `database/migrations/*` files** between v4.7.8 and v4.7.10. Direct migration review is therefore not expected to contain a new schema/data migration in this transition. Runtime health and forward-resume gates remain mandatory.

## Upstream behavior and compatibility review

### v4.7.9

- New one-click OpenSearch and MCPHub service templates.
- Default Traefik image for **new** proxy configurations changed from `traefik:v3.7` to `traefik:v3.8`. Existing proxy configurations retain their saved image; the UI offers an explicit update to older proxies.
- Compose service-network behavior changed: a service now joins only networks it declares, plus its stack network, rather than every top-level network. An application that accidentally relied on broad implicit attachment may need explicit per-service network declarations on its next redeploy.
- GitLab dependency-proxy tag lookup was fixed.
- Empty Compose service `ports` and `volumes` lists could be serialized as `{}`, which Compose rejects; this is fixed in v4.7.10.

### v4.7.10

- **Security:** Pi-hole DNS ports in the service template bind to `127.0.0.1` by default to avoid creating a public open resolver. A LAN/VPN operator can set `PIHOLE_DNS_BIND_ADDRESS` to the intended private interface. Do not use `0.0.0.0` on a public host; Docker publications may bypass UFW. This is a service-template default, not an automatic migration of existing Pi-hole deployments.
- **Security:** PR preview Git credentials are limited to the repository of the application. Review cross-repository private dependencies used by previews and explicitly provide an appropriate access path.
- **Dependency security:** Laravel 12.74.0, serversideup/php v5.2.2, nginx 1.31.10, cloudflared 2026.11.2.
- **API deployment:** `POST /api/v1/deploy` returns the UUID of an already queued/in-progress deployment rather than a non-existent new UUID. Start/restart answer HTTP 429 when the deployment queue is full. Custom clients should handle existing deployment identity and queue backpressure. The reference Solo VPS deployment flow should be checked on the installed target before claiming new application-delivery qualification.
- **Compose and service fixes:** image scan resolves multiple variable/default expressions; cloned file storages preserve file content/type/owner/mode; service network recreation after proxy restart is corrected; Caddy dynamic configuration creation is fixed; empty `ports`/`volumes` list serialization is fixed.
- **CDN metadata:** `upstream.json` changes helper/Sentinel keys to major-version channels. Helper remains 1.0.19; Sentinel remains 1.1.5 and the Sentinel-host digest remains `sha256:05530359731cc5e9aaa05cd85749945e2e6d414c0e36b95f8a17c4adb6ab13b4`. Upstream stops syncing helper/Sentinel versions to CDN; their own releases set them. Solo VPS does not consume `upstream.json` as one of its three managed release artifacts and keeps its explicit Sentinel image identity pins.

## Component decision

- **Coolify:** update target to 4.7.10.
- **Sentinel:** retain 1.1.5 and both reviewed Docker index/config identities. No Sentinel update.
- **Traefik:** retain the currently installed 3.7.16 image/digest for this Coolify-only transition. Upstream metadata now advertises Traefik 3.8.0 (new branch) and 3.7.20 (3.7 branch); existing proxies are not auto-switched. Coolify may display a separate proxy update notice. A Traefik change is an independent, explicitly checkpointed Solo VPS lifecycle and must receive its own compatibility/runtime evidence; do not fold it into this Coolify upgrade.
- **Ports/Compose/host firewall:** no new management port, network, or override change is required by the reviewed Coolify tags.
- **Database:** no new migration files in the compared range.

## Manifest fingerprint and evidence

- Target `docker.io/coollabsio/coolify:4.7.10`; reviewed origin `4.7.8`.
- All three official artifact checksums remain unchanged from the prior manifest.
- Integration fingerprint (qualification annotation excluded): `sha256:9202d7c48cb1a994fd76837c40311d014f98b26caedb6a4024554238ea093ae1`.
- Candidate qualification is V1, bound to this source review. The previous 4.7.8 V5 evidence is historical and cannot qualify the new Coolify image.

## Maintained-host production result (2026-11-29)

The guarded upgrade was executed on the existing `~/solo-vps` checkout, preserving external config/inventory/toolchain. No second source directory or published-tag mutation was used. Exact candidate source: `8c82ebf5dafc48a2c92958eca80bbd60a0fce5f7`.

- `make setup`, `make validate`, `make doctor`, `make updates-plan`, `make verify-firewall`: PASS. The pinned Ansible lint step printed a PATH-environment warning but exited successfully without lint failures.
- Read-only preflight: observed 4.7.8, target 4.7.10, mutation=false; `ok=41 changed=0 failed=0 skipped=2`.
- Guarded upgrade: `ok=141 changed=9 failed=0 skipped=5`. Managed marker changed to `coolify_version=4.7.10`; transaction marker cleared after success.
- `make verify-coolify`: `ok=57 changed=0 failed=0`; `make verify`: `ok=164 changed=0 failed=0`; `make audit`: `ok=96 changed=0 failed=0`.
- Coolify 4.7.10 healthy; PostgreSQL, Redis, Sentinel 1.1.5 and Traefik 3.7.16 healthy. All 17 containers remained running; existing application containers retained their prior uptime. No mass redeploy occurred.
- Public dashboard HTTPS and loopback `/api/health` returned 200. Management ports remained loopback-only and the saved proxy policy passed verification.
- Audit warnings were empty. Audit still reports staged SSH hardening as pending and backup repository, independent database restore and external reachability as unavailable. `/var/run/reboot-required` remains present; no reboot was performed.
- Mandatory local control-plane checkpoint retained. No additional off-site or application backup was created; this is not an independent restore test.

See [bounded production evidence](2026-11-29-coolify-4710-production.md). No application-specific API deployment, Compose redeploy, cross-repository PR preview, clean-install V4 or independent restore is claimed.
