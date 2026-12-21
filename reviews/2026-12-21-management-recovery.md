# Management recovery qualification, 21 December 2026

## Scope

This exercise covers a previously guided Ubuntu 24.04 amd64 installation with a working Stable panel and no active host guard after a cold move. It uses disposable KVM guests, private networking, an isolated CA, temporary SSH identities and a synthetic workload. No provider inventory or customer backup is needed. The release keeps the existing Reviewed manifest.

## Public image evidence

The lab fetched manifests from Docker Hub, matched the response digest against the raw bytes and selected the Linux amd64 child by platform. It checked the child digest before reading the image config ID. The references below identify the exact objects observed during this run.

| Docker Hub tag | Index | Linux amd64 manifest | Config |
| --- | --- | --- | --- |
| `library/traefik:v3.8.3` | `sha256:1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09` | `sha256:dcd30d229a11fabc2294845349b5a5b12b9d7a7a7fba5fde72c799394e1de56d` | `sha256:2a571719e34b95bef2c4a449f503f73547829fbacdc9eb96f4035f18eb3f0634` |
| `coollabsio/coolify:4.7.11` | `sha256:4ed65f0c56f7e35a02059dd18d94ed9475cdfddda6fd05b778cbf456d1837002` | `sha256:a9db8c590602475e5dc0daf6a4ac7b963769eb9e3fee098679464ec0298ef516` | `sha256:9ee837c825fcfa48bb0b95f9dce594ad12b966e6849078cc41b546e0ba94727c` |

The expected [Coolify commit](https://github.com/coollabsio/coolify/commit/e6e6f7aed7ccf9a84bc61e77337ef068c500a4b4) and four migration names come from the [source review](2026-12-15-coolify-4711-source.ru.md). A tag or an image name alone cannot qualify an origin.

## Preparation

1. The [Test Lab](../docs/testing.md#solo-vps-test-lab) verified the Ubuntu cloud image, guest console fingerprint and administrator login. The stock wizard refused a private address. A guest-only address adapter allowed the original v0.4.1 setup on the private network. Root SSH denial was checked after hardening.
2. Coolify 4.7.10 started the floating Traefik 3.8 tag. The previous fixture stopped on the new 3.8.3 image. The candidate's empty-host setup helper pinned the running image by digest and performed a native restart. Image IDs before and after matched. The fixture checked verified HTTPS, Sentinel reports, the uploaded test file and PostgreSQL data.
3. A disposable adapter selected the historical 4.7.11 entry in the version feed to create a known origin. The live channel had already advanced. The candidate used the normal GitHub and Docker Hub checks and the real worker, checkpoint, container switch and four database migrations. The test checked the application again and removed the version-feed adapter. No archived history was manufactured.

## V3 controlled cold move

The tested implementation was `3a3d0d89dd8eba3355a7e5e0d46a54716d56d639`. After the workload checks, the fixture preserved the original guard in a private evidence directory, prepared a different machine ID and new SSH host keys, then powered down the original guest. A separate KVM instance started from a new writable overlay on the cold disk with a new VM UUID. The lab retained its isolated address and dashboard domain. The original instance stayed off.

The fixture verified the new SSH fingerprint and TLS, then registered a separate controller through pinned loopback SSH. The candidate checkouts came from the public branch. Only the release lookup and local tag for that unpublished commit were supplied by a guest fixture. The production verifier still checked the Git tree and manifest. The stock status CLI, Ansible connection, target guard, Docker inspections, database queries and HTTPS checks ran in the guest. Recovery and Stable used the private address adapter. No live Cloudflare configuration was used.

| Step | Result |
| --- | --- |
| Before recovery | Admin status observed 4.7.11 with `VERSION_DRIFT`. Stable returned `RECOVERY_REQUIRED`. |
| Preview and stale approval | `RECOVERY_PLAN` left the guard absent. The wrong ID returned `PLAN_CHANGED` without creating the state tree. |
| Commit and repeat | `RECOVERED`, then fresh `OK`, Stable, no drift. Repeating the approval returned `REGISTERED` with the same rollback ID. |
| Rollback and repeat recovery | `ROLLED_BACK` returned the host to an empty guard. A second registration received a different rollback ID and refused the old one. Status returned `OK` again. |
| Live Stable discovery | 4.7.11 → 4.7.13, zero new migration files. |

Before and after recovery the lab compared container IDs, platform start times, port listings, networks, Compose files, panel environment, managed marker, archived receipts and both controller records. They matched. The application still served its test file over verified HTTPS, the test PostgreSQL data matched and Sentinel reported after startup.

## Separate Stable update on the recovered guest

After testing recovery, the lab exported a fresh panel backup, application database and upload to the controller. It verified the encrypted copy by decrypting and comparing the bytes. Two live plans matched. The lab approved only the observed [4.7.13 commit](https://github.com/coollabsio/coolify/commit/cd400c4d1364390b203de10fed508b63a067990b) and Docker Hub digest `sha256:2a6d994513284cae8b5d8a07ae02f981d78fd286e096a0157a2fd38e482191f4`.

The guarded worker updated 4.7.11 to 4.7.13. The local TLS origin returned HTTP 200 with the panel hostname. The workload checks passed again. The new receipt belonged to the new host ID. No local wizard history, pending job or active reservation remained. Admin status returned `OK` on Stable with no drift and the next live plan returned `CURRENT`. This VM ran Traefik 3.8.3 and Sentinel 1.1.5. It did not test this transition with Sentinel 1.1.10 or a public Tunnel.

## Boundaries

The automated suite covers competing locks and records, pending jobs, permissions, mismatched artifacts and images, stale approvals, tampered identity, separate controller and wizard IDs, and the Ansible status reader. The Tunnel path uses simulated DNS, Docker and HTTPS responses in tests. Confirm routing in Cloudflare independently before approving a real recovery. These results do not qualify public routing, an owner-independent provider move, older backup formats, arbitrary Stable origins or arbitrary application restoration.
