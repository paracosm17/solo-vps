# Solo VPS Test Lab · 2026-12-17

## Scope

The operational baseline was [fa46839](https://github.com/paracosm17/solo-vps/commit/fa468398f7e79c9337102d3f54e1f5916c40b30e). The test harness and disposable proof changes were developed during these runs. Each guest had its own KVM disk overlay, cloud-init identity, network stack, SSH keys and systemd. One private TAP connected the controller to each guest in turn. QEMU user networking supplied outbound downloads. The controller checked the Ed25519 fingerprint against the VM serial console. All credentials and workloads were synthetic. No production hosts, DNS records or public ports were involved.

| Canonical amd64 cloud image | SHA-256 checked against the signed manifest |
| --- | --- |
| Ubuntu 26.04 | `3deac6366b7ab3a2f0c60e96292362ec707ea245c8a5d3cbdff02f5afaa6f1c0` |
| Ubuntu 24.04 | `ce8aacfc51dca2628edf87901336f21d0443bb9961d8523e727f33d76c2c77e2` |

## Clean host · V3

Separate clean guests on both releases passed bootstrap, a fresh workstation-key login, SSH hardening, another login, direct root denial, host verification and audit. The second bootstrap had zero changes, unreachable hosts and failures on each release. The [core runbook](../docs/disposable-clean-target.md) discards its temporary admin keys. The following scenarios use fresh overlays.

The baseline and [4cae95b](https://github.com/paracosm17/solo-vps/commit/4cae95b35d8d652a5e366ad838bcc3cb6016eb31) each passed on both Ubuntu releases. Every first bootstrap reported 137 successful tasks and 25 changes. Each rerun reported 136 successful tasks and zero changes. Final verification and audit passed in all four runs. For the second pair, both proof files matched the SHA-256 recorded in the lab's per-guest results. The lab removed each proof guest after success.

## Reviewed on Ubuntu 26.04 · V3

The [v0.2.8 controller](https://github.com/paracosm17/solo-vps/commit/777da8cbba93644cac5d541cddf1fde53db50e35) correctly refused Ubuntu 26.04. To install Coolify 4.7.8, a temporary copy of the current controller used that tag's integration manifest. The actual upgrade used the current 4.7.10 manifest.

1. Private TLS, Traefik 3.7.16, a new Sentinel 1.1.5 report, a synthetic owner and closed registration were observed. A separate container served a random file and a second container held 42 PostgreSQL rows. The controller checked the route and the panel over HTTPS with an ephemeral CA.
2. Preflight passed with 48 successful tasks and zero changes. A fresh control-plane checkpoint, application dump and file were encrypted outside the VM. Decryption reproduced the archive byte for byte.
3. The intentional evaluation interruption left a protected marker and valid checkpoint hashes. The original panel still ran 4.7.8. Forward resume reached 4.7.10 with five changes and no failures. Candidate verification, `verify-coolify`, `verify` and `audit` reported 63, 58, 167 and 98 successful tasks respectively. Each reported zero changes, unreachable hosts and failures.
4. The controller observed the HTTPS outage and return across a changed boot ID. The host key, TLS, fresh Sentinel report, exact ordered database rows and original file digest on disk and over HTTPS passed. Reapplying `make platform` produced zero changes. Repeat lifecycle preflight passed.

The first file-server fixture inherited a panel-specific Docker health check. Its independent HTTPS probe passed even though that check was inappropriate for the file server. Subsequent fixtures use their own container health check and retain the original workload IDs and file digest on the controller.

## Stable on Ubuntu 24.04 · V3

The guided guest fetched the unchanged operational baseline. Stock setup returned `ADDRESS` for the private interface. A guest-only adapter supplied that address to the setup stages and to the systemd worker. It never wrote an installation history or bypassed a version check. The operator key worked in a separate connection before and after hardening. Root login was denied. The setup stages reached `DASHBOARD_READY` with a synthetic owner, closed registration, Traefik 3.8.2 and a new Sentinel report. The proxy was already on 3.8.2. No proxy upgrade was exercised.

1. Live Stable metadata identified 4.7.10 → 4.7.11, four migrations, commit `e6e6f7a` and the expected OCI digest. The controller used the product's export function with a lab SSH command and system age. It verified the encrypted control plane independently of the application dump and file, then checked a byte-for-byte round trip of the combined backup. The plan ID was unchanged.
2. A deliberate process exit stopped the real worker after switching containers and before verification. The plan reported `TRANSACTION_PENDING` in `verifying`. Cancellation returned `CANCEL_UNSAFE`. Resume with the same plan reached `CURRENT` at 4.7.11. The active receipt recorded the new version and the pending marker cleared. The migrations table went from 531 to 535 rows, with one user and one team on both sides.
3. `verify-coolify`, `verify` and `audit` passed. A separate post-switch sample returned HTTP 200 for 100 panel and 100 application HTTPS requests. This window cannot establish downtime during the switch. The reboot probe observed a changed boot ID, HTTPS loss and recovery, the original SSH host key, fresh Sentinel data and the original application content.
4. A second verified export from 4.7.11 restored into a separate PostgreSQL container with networking disabled. User, team and migration counts matched. The temporary database was removed. A platform rerun reported zero changes and preserved the panel, database, Redis, proxy, Sentinel and workload container IDs. Stable still reported `CURRENT`.

The initial post-update backup probe treated the digest after the image tag as the version. A regression test now covers both plain tags and digest-qualified image references. The export and restore checks passed on retry.

## Replacement before the Stable patch · Ubuntu 24.04 · V3

The original VM and its guest keys were discarded. The new 4.7.10 installation had a distinct SSH fingerprint, an empty user table and a different application key. The controller retained both encrypted exports.

The old recovery plan accepted five inconsistent backup and target combinations in fixtures. The corrected plan rejected the real migrated 4.7.11 export on this older panel before mutation. The version guard covers available markers and image metadata. The dump must still come from the same verified backup.

The matching 4.7.10 export restored the user, team, 531 migrations and the database-associated SSH identity. The new application key stayed current and the old key appeared in the decryption history. Registration was closed. A command issued by Coolify over localhost SSH returned the managed administrator. The lab rebuilt the TLS routes, obtained a new Sentinel report, restored the upload and loaded the separate PostgreSQL archive into an empty database. The controller compared the file digest with the original and checked all 42 rows in order.

Candidate verification, panel verification, host verification and audit passed with 63, 58, 167 and 98 successful tasks. After reboot, SSH pinning, both HTTPS routes, Sentinel and workload checks passed again. Platform replay reported 86 successful tasks and zero changes, unreachable hosts or failures. A later read-only check on the same VM confirmed the Compose references, locally available service images and active panel image ID. The initial restore preceded the change to reuse cached images with `--pull never`.

## Replacement after the Stable patch · Ubuntu 24.04 · V3

The next guest fetched [1e80eab](https://github.com/paracosm17/solo-vps/commit/1e80eab182eb18c60abfc507ff46690aec220636). It reached `DASHBOARD_READY` on the private test network with no owner or application. After an encrypted export and plan comparison, the real Stable worker completed an uninterrupted 4.7.10 → 4.7.11 upgrade. Before recovery the panel had zero users and 535 migrations. The replacement had its own installation history and Stable receipt.

The lab invoked the product recovery helper with the explicit matching version 4.7.11. The standard Make targets still select the Reviewed version. The helper checked the effective Compose model, the local image cache and the running panel before stopping services. It recreated the stack using cached images. The original owner, closed registration, localhost SSH, one team and 535 migrations were verified. The replacement key stayed active and the original key appeared in `APP_PREVIOUS_KEYS`. The fixture rebuilt the private routes and requested a new Sentinel container with the restored settings. The controller required a report later than its start time.

The file digest and 42 ordered PostgreSQL rows matched. The panel, host and audit checks passed. After the reboot the controller checked the pinned host key, HTTPS endpoints, Sentinel and workload again. Reapplying the platform produced zero changes and preserved the panel, database, Redis, proxy, Sentinel and workload container IDs. The replacement's own Stable plan reported `CURRENT`.

## Fresh Reviewed installation · Ubuntu 26.04 · V3

A separate clean guest at `1e80eab` installed 4.7.10 directly using the controller workflow. Access checks passed before and after hardening. The native proxy started on 3.8.2. The fixture created an owner, checked registration, configured private TLS and obtained a fresh Sentinel report. Candidate verification, panel verification, host verification and audit passed with 63, 58, 167 and 98 successful tasks respectively and zero changes. After reboot the original host key, application data, HTTPS and Sentinel checks passed. Platform replay had 86 successful tasks with zero changes, unreachable hosts or failures.

The test harness used the checkpoint functions directly for this controller-managed installation. It collected the control plane, application archive and original uploaded file, then verified encryption and byte-for-byte decryption off the guest before removing the disk.

## Reviewed replacement · Ubuntu 26.04 · V3

The replacement selected the 26.04 export despite the presence of a 24.04 export for the same Coolify version. A different guest identity and host key were required before sending any archive. The new panel had no users or sample application. The recovery helper reused the local images, preserved the fresh application key and recorded the old key in `APP_PREVIOUS_KEYS`. The drills did not separately decrypt a known application ciphertext. The owner, team and migration counts, closed registration, localhost SSH, Traefik 3.8.2, fresh Sentinel report, file digest and ordered PostgreSQL data passed.

The four verification passes again reported 63, 58, 167 and 98 successful tasks. After reboot, both routes and workload checks passed. Platform replay reported 86 successful tasks with zero changes, unreachable hosts or failures. The recovery code was the same as in `1e80eab`. The separate interactive wizard fixture was added during the subsequent verification steps.

## Interactive wizard · Ubuntu 26.04 · V3

The interactive fixture allocated SSH terminals and answered the wizard's prompts on `4cae95b`. It paused before hardening and before final verification. Read-only JSON returned `PROVE_WORKSTATION_LOGIN` and `VERIFY_DASHBOARD`. A fresh administrator connection worked on both sides of the SSH change, and direct root login was denied. The wizard used the same guest-only address adapter as the 24.04 drill. The fixture created the owner and configured private HTTPS and Sentinel.

The first dashboard check returned `HTTPS_PENDING` and the read-only next action was `RETRY_VERIFICATION`. The file and panel worked through curl. Python 3.14 and strict OpenSSL verification both rejected the temporary CA with error 92 because it lacked the key usage extension. The fixture now sets certificate signing and CRL signing usages and verifies both hostnames with `openssl verify -x509_strict`. The product's certificate checks were unchanged.

After replacing the test certificates and refreshing Sentinel trust, the guest's default Python TLS context negotiated TLS 1.3. The original workload still passed. The administrator repeated only the verification stage. The terminal returned `Dashboard ready` and the JSON check returned `OPEN_DASHBOARD` with a successful verification record.

A fresh guest fetched [f3e4213](https://github.com/paracosm17/solo-vps/commit/f3e4213e825c07c95462a84ffb3bd03b7735bb85). Both requested pauses, the separate administrator login, root denial, strict certificate checks for both names, fresh Sentinel report, controller HTTPS checks and first verification all passed. Terminal and JSON results agreed without any certificate repair.

The controller observed the guest reboot and verified the original SSH host key, both HTTPS routes, a new Sentinel report, the file and all 42 ordered rows. Reapplying the platform made zero changes and preserved the control-plane and workload container IDs.

## Workstation SSH and browser onboarding · Ubuntu 24.04 · V3

A fresh guest fetched [99464f7](https://github.com/paracosm17/solo-vps/commit/99464f790b6b1d8925240c8a868eb5a53eb60dbd). The controller used the skill's SSH transport and Chromium code with generated inputs. Three issues surfaced outside the original synthetic form tests.

1. OpenSSH 10.2p1 returned a comment and one Ed25519 key on standard output. The original helper stopped with `HOST_KEY` even though the key matched the serial console. The corrected parser ignored the comment. Tests still reject extra keys, malformed data, other hosts, other algorithms and a wrong fingerprint.
2. Chromium registered the first owner through the private tunnel. Coolify 4.7.10 rendered two links to the same server. The first was hidden. The corrected helper waited for a visible link and checked that both targets agreed. It signed in to the existing account, saved the URL and signed in again in a new HTTPS context.
3. The Sentinel page repeated its status in three places. The corrected helper checks the visible Sentinel overview. It can request one sync after a persistent warning. The fixture separately tested delayed rendering and a misleading navigation label. A guest check confirmed the HTTPS push endpoint before the lab supplied private certificate trust and a network alias. A new Sentinel report, browser confirmation and the guided `DASHBOARD_READY` check passed.

This first run resumed on the same VM after corrections. It did not repeat registration. The skill changes and a dedicated browser lab target are in [3e6ccc1](https://github.com/paracosm17/solo-vps/commit/3e6ccc15dcd8bffa17c4154c608484141fdaa061).

A separate clean 24.04 guest fetched `3e6ccc1` for `make lab-test-browser`. The controller pinned the SSH host key to the serial console. Chromium registered the first owner through the tunnel, saved the panel URL, verified HTTPS and signed in again. The fixture attached the private network alias and CA only after the browser configured the Sentinel endpoint. The skill returned `SENTINEL_IN_SYNC`, and the guest confirmed a report newer than the container start. The test did not require the conditional proxy restart in the browser flow.

The first attempt on this clean guest reached `DASHBOARD_READY` with no operator intervention. The sample file, PostgreSQL rows and controller HTTPS checks passed. The per-guest result recorded `test-browser` and the same clean source commit.

## Deployment followed by Stable · Ubuntu 24.04 · V3

The same guest ran a separate, one-off deployment drill in addition to the HTTPS file and PostgreSQL fixtures. A fixture created a project and Docker Image application using Coolify's native models. It selected the digest of a public Nginx image. An authenticated Chromium session opened that application's page and clicked **Deploy**. Coolify created the deployment job and started the container.

- During the job, the Stable preview returned `DEPLOYMENTS_ACTIVE`. The job progressed from `in_progress` to `finished`. The controller and guest received the same Nginx page through the private HTTP route. The running image ID matched the pinned image. The container had Coolify's management label and no direct host port mapping.
- A fresh plan after deployment offered 4.7.10 → 4.7.11. The encrypted off-guest backup passed readback and the plan ID stayed the same. The uninterrupted update completed and reported `CURRENT`. Panel verification, host verification and audit passed.
- The controller verified the same managed container ID, image and response digest after the patch, reboot and platform replay. The separate HTTPS file and 42 database rows also matched. The post-patch encrypted export passed readback and the migrated control-plane database restored into isolated PostgreSQL. The platform replay had zero changes. A fresh Chromium context signed in over HTTPS to Coolify 4.7.11 and confirmed the same server and Sentinel status.

The job observation proves a refusal during an active deployment. It does not guarantee that another deployment cannot start after approval. No continuous availability claim follows from the before and after checks.

## Additional checks and limits

The optional checks covered two tests with pinned Ansible, six PHP tests with the checksum-verified upstream SSH helper and the Docker Compose override test. A temporary ZIP from `3e6ccc1` contained exactly the seven expected skill files, including `.env.example`. All 17 agent and Chromium fixture tests passed against the extracted skill. It still resolves v0.3.0. The published ZIP has not changed.

These drills used disposable credentials, local encrypted copies outside the guests and a private certificate authority. They do not establish public DNS or ACME behavior, external alert delivery, off-site provider backups, the GitHub Actions/GHCR application pipeline, provider rescue, IPv6 reachability or an unaided browser walkthrough. The guided guest adapter and browser test do not exercise the complete workstation `--apply` route from a private file. The two release channels, the two Ubuntu releases and the old and new backup versions have separate evidence. No public release was created.
