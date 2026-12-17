# Coolify Stable 4.7.10 → 4.7.11 on Ubuntu 24.04

**17 December 2026 · V3**. The development CLI at [fde2937](https://github.com/paracosm17/solo-vps/commit/fde29370e05c455b0b1957c787e01999c5a0fc2a) completed one confirmed update on a guided, pre-production Ubuntu 24.04 amd64 VPS without application workloads. The Reviewed manifest and released v0.3.0 remain unchanged.

## What passed

1. The initial `make verify-coolify` passed. The [Stable plan](../docs/operations/updates.md) resolved [4.7.11](https://github.com/coollabsio/coolify/releases/tag/v4.7.11) with the revision, image digest and four migrations identified in the [source review](2026-12-15-coolify-4711-source.ru.md). There were no queued or active deployments.
2. The [encrypted export](../docs/operations/coolify-backups.md) passed authenticated decryption and file checksum verification outside the VPS. The archive contained the pre-update configuration, application key, SSH and proxy material. Its database dump restored in a temporary PostgreSQL 15 container on the same host, with networking disabled and data in memory. User, team, server and migration counts matched. The temporary container was removed before approval.
3. A repeated plan returned the same ID. The CLI accepted `--approve-plan`, saved a separate local checkpoint and replaced the dashboard container. The worker completed and released its reservation. Checkpoint hashes and the saved image receipt passed verification.
4. All four expected migrations were present. Team membership, owner permissions, shared variable bindings, instance URL and the remaining container identities were unchanged. Registration stayed closed. The management ports remained on loopback. Traefik 3.8.2 and Sentinel 1.1.10 stayed in place.
5. External HTTPS checks passed for the health and login pages. An existing browser session opened the dashboard at v4.7.11. The server showed **Ready** and Sentinel showed **In sync** with a fresh report.
6. `make verify-coolify`, `make verify` and `make audit` completed with zero changes, failures or unreachable hosts. A fresh Stable plan returned `CURRENT`, zero new migrations and no plan to apply.

## Subsequent changes · V2

After the live run, [offline tests](../tests/test_stable_updates.py) exercised real file locks and child process exit after each of the six journal phases, a simulated container recreation and receipt publication. Each restart used the original plan. The tests also cover cancellation before switching, refusal on incomplete containers, preservation of a released proxy record and repair of an incomplete launcher bundle. Container, database and service-manager operations in these fixtures are simulated. The V3 observation above applies to the original commit.

Separate offline checks used Docker Compose to render the proxy model and age to encrypt and decrypt a synthetic export. Corrupt ciphertext, an invalid member hash and attempts to overwrite an existing export were rejected. These checks used disposable data and no VPS.

## Limits

The database restore exercised the encrypted export before the upgrade. Full instance recovery, interrupted update and forward resume, a fresh 4.7.11 installation, application traffic, deployments, skipped patches and Ubuntu 26.04 still require separate runtime evidence. No production workload or proxy upgrade was part of this check.
