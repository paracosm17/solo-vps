# ADR-0017: One signed Ubuntu security transaction

Status: Accepted

Accepted for the optional, single-transaction profile in 1.7. See [the private rehearsal](../../reviews/v1.7-acceptance.md).

## Context

A person might authorize security fixes for one host and a short window, then let an agent retry an interrupted connection. The agent still needs a narrow interface. Giving it the SSH administrator key, a Docker socket or a root shell makes a signed approval meaningless. An ID from an earlier successful plan does not prove who authorized the installation. The existing Mini signature covers a different actor, target and command.

## Decision

Keep the existing Mini workflow. Add an independent, opt-in maintenance executor on the managed host. Support one explicit transaction over the existing Ubuntu security package policy and the same guided 24.04 amd64 installation contract as manual maintenance.

- The administrator owns a protected full checkout, the pinned owner verification key and the local journal. The signing key stays off-host. The unprivileged agent gets two exact invocations through sudo with a fixed interpreter, script and verb. No user-selected paths, keys, environment, plan IDs or command arguments enter those invocations. The administrator keeps control of the sudo rule. No user, token, timer or SSH key is installed by delegation.
- A privileged plan shows the candidate packages and the checks outside this window. Preparing a request binds the exact maintenance plan, installation, boot, owner key, trusted code, one random operation and an increasing generation. The request includes explicit owner assurances of an exclusive window and a tested recovery copy. Require a signature in a separate OpenSSH namespace, matching request bytes and two clocks. The interval cannot exceed 15 minutes and never renews itself.
- The maintenance worker retains the usual host lease and APT lock. Recheck authorization during admission under a separate short lock. Revocation never waits for the package manager to finish. A completed revoke before admission blocks installation. After the host records admission, dpkg may start or finish after expiry. A late revoke, clock change or disconnected client must not interrupt an installer.
- Bind the local grant to its exact package journal before the installer can run. Only this pair can be reconciled. Never credit a manual operation to an agent. If the response disappears, compare installed versions and use the original installer result. Keep unknown and failed attempts visible. A partial installation, missing claim or ambiguous admission requires the administrator.
- Repeated requests and power loss must not cause a second install. Carry a verified terminal receipt across lease release. Report the earlier result separately from a fresh plan. If a reboot occurs after release but before the terminal receipt, a host administrator can close only the matching signed, verified receipt. No package command is run in this case. A successful package check does not prove application health from the public internet.

## Consequences

Host root, the pinned checkout, trusted archive metadata and package hooks remain security boundaries. The host clock, local journal and boot identity do not detect a coordinated rollback of a whole running disk and memory. Disable delegation and reconcile externally before trusting a restored host. The agent cannot install a different package, change channels, restart Docker, reboot, rotate keys, move data or change traffic. Inspect the local APT index and verify the application independently. A continuous service, automatic scheduling, owner key rotation and multi-host quorum are outside this profile.
