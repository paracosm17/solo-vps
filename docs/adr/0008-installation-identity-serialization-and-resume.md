# ADR-0008: Bind operations to one installation and support safe resume

Status: Accepted
Date: 2026-11-27

## Context

The controller source checkout is disposable, and installation state already lives outside it under ADR-0004. The proposed CLI coordinates source selection and host changes that can be interrupted. A local controller lock alone cannot detect a second workstation, a process that continues after SSH disconnects, or an already completed Coolify transition. Conversely, a host lock without a local installation identity cannot safely choose the source and environment needed to resume.

## Decision

Represent each installation with a stable local identity. Persist the active source commit and environment separately from the operation record, and record the exact target commit, expected Coolify transition, release-manifest fingerprint, completed phase, and next action for an in-progress operation. Bind resume to those recorded identities.

For first registration, use the canonical `https://github.com/paracosm17/solo-vps` repository over HTTPS. Accept only a published stable tag, resolve it to a full commit ID, and verify that the checked-out tree resolves to that same commit before executing its code. The target VPS and operation report cannot nominate a repository, executable path, tag, or commit. GitHub TLS and repository identity are the initial trust boundary. This flow does not claim an independent signature or third-party attestation. An ambiguous legacy checkout requires the operator to select it explicitly.

Serialize local preparation and source activation per installation. The installation record has at most one `pending_operation_id`, which points to the single operation record in progress. Before any host mutation, the Ansible target-side guard acquires a reservation shared by participating CLI and Make mutation paths. Ansible owns creation, validation, and release of the reservation. It runs with target root privilege and writes a root-owned, mode-`0600` record in a mode-`0700` directory under `/var/lib/solo-vps/`. The record binds the installation identity and pending operation ID. The CLI never writes the protected target record directly.

Acquisition fails closed when a reservation exists, the installation identity differs, the local pending ID and target operation ID disagree, or another operation is active. Release requires exact agreement between the installation identity, pending ID, target reservation owner, and operation record, plus reconciliation proving no executor is still active. A timeout or lost SSH session does not prove the remote executor stopped and must not release the reservation automatically. An owner may clear a reservation only through the guarded reconciliation path.

Re-entry by the same operation owner means an exact match of installation identity and `pending_operation_id`, not merely the same Unix user. A short-lived SSH or Ansible task process is not the operation executor. Before CLI-11 is implemented, it must establish a bounded operation-scoped supervisor, cgroup, or equivalent process-membership mechanism that accounts for every target-side mutation task, its descendants, and detached asynchronous jobs. The reservation records the operation scope identity, not a transient Ansible module PID.

If a matching reservation already exists, reconcile the same operation ID, process scope, and Coolify transaction marker before re-entering. A nested caller may re-enter only when it is demonstrably a member of that same operation scope and the guard confirms the same installation and operation ID. Resume may adopt the pending reservation only after the recorded scope is positively empty and transaction state is reconciled. If any child process may still be running or scope liveness cannot be established, fail closed and do not start another writer. A different operation owner cannot adopt the reservation. The exact liveness mechanism remains a blocking design and validation condition for CLI-11.

On resume, reconcile the operation record with Coolify's protected transaction marker and observed runtime before choosing an action. If the target release is already running but a later check failed, repeat verification only. If host state cannot be established, require reconciliation before mutation. Resume an interrupted database transition forward under the existing Coolify recovery boundary. Retain the previous source and environment until required checks finish; activate the target source only after success.

## Consequences

- Local and remote state together distinguish an active source from a requested update and observed target runtime.
- The operation record and target reservation must be written atomically and have explicit ownership checks. The installation's `pending_operation_id` and the target reservation ID must match before resume or release.
- The target guard has one implementation owner in Ansible. Every supported CLI or Make mutation path must enter through that guard before preflight.
- Re-entry and resume depend on a bounded operation scope that accounts for transient Ansible processes, their descendants, and detached jobs. CLI-11 must prove this before allowing reservation adoption.
- Bootstrap trusts the official GitHub repository over HTTPS and checks tag-to-commit identity, without claiming independent cryptographic signing.
- A stale reservation needs a documented reconcile and recovery path. Age alone cannot establish that it is safe to remove.
- Existing direct playbook calls and old releases remain outside the serialization guarantee until integrated. The operator must schedule an exclusive window during the transition.
- Keeping old source environments and checkpoints consumes additional disk. Preflight must report required space before host mutation.
- The host marker remains authoritative for Coolify's recovery identity. A new CLI journal must not duplicate or weaken that role-owned identity.

## Alternatives considered

- A local journal only cannot coordinate concurrent controllers or prove a remote process ended.
- A target lock only does not preserve the exact source checkout and tool environment needed for safe resume.
- Automatically expiring locks simplify cleanup but can permit two writers after a timeout while the original remote process still runs.

## Acceptance

Accepted by the project owner on 2026-11-27.
