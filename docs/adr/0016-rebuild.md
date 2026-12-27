# ADR-0016 · A protected recovery generation for one guided installation

## Status

Proposed for 1.6. See [the recovery exercise](../../reviews/v1.6-acceptance.md).

## Context

The operator needs a way back even if the controller VPS, its journal and all its local volumes are lost. A file listing, a recent object, a panel checkpoint or the state of an existing observer cannot demonstrate that a replacement can serve the same data. A restored panel has stored credentials and jobs. Letting those credentials reach another machine before review can cause a second deployment, notification or writer.

## Decision

Support the complete declared single-host profile first. Use a trusted Linux controller with separate SSH pins, age identity and trusted record of the exact ciphertext. Both hosts are guided Ubuntu 24.04 amd64 installations. The panel, its database, local key, encrypted service settings, Portable PostgreSQL databases and uploads are one generation. Recreate the base OS, administrator, TLS edge, runtime, transient caches, exact images and Solo VPS registration independently. Never write the source host's management identity, operator key or scheduling state over the replacement.

- Require an owner inventory, compare it with the panel, Docker and all local Portable gates. Reject unexpected or missing services, unfinished changes, remote targets and nonportable storage. Keep other writers paused for the window. The model trusts the administrator, the host, the qualified images and the panel from which a dump originates.
- Use the host reservation protocol, exact plan and a private durable journal at each effect. Close all declared writers before exporting any database. Suspend the panel for its database checkpoint. Publish an encrypted, bounded generation. Return the original deployment to service. Store the generation and receipt independently. The operator chooses and authenticates a specific recovered copy, including the provider or Restic snapshot if used. Never select an implicit latest.
- Require different machine, SSH and installation identities on an empty matching replacement. Fence it first. Prove the active rules and boot dependencies across a restart before sending any recovered payload. Leave provider isolation and a working independent console in place. Deny both ingress and outbound connections, including Docker forwarding. Keep SSH and the internal runtime path available.
- Restore using the panel's own configuration and localhost key history. Preserve the new installation's secrets and administrator. Check the stored owner, local SSH through Coolify and service secret decryption, exact workloads, database roles and logical contents, file hashes and private health. Compare all staged services before opening any local writer. Once a writer can start, only advance. An ambiguous destructive operation is a stop, never an invitation to overwrite a database again.
- Stop at private verification. The operator still controls the public route, proof that the former writer cannot return, credential rotation, any external services and the first production write. A private rehearsal cannot establish a public recovery time.

## Consequences

This trades a bounded maintenance outage for a consistent and portable recovery point. Only a real isolated restoration establishes recovery evidence for that generation. External object availability, provenance, provider fencing and recovery-point age remain owner decisions. This procedure does not combine instructions for existing observations, Mini, arbitrary Compose stacks or remote deployment workers into a claim that those installations are recoverable by this command.
