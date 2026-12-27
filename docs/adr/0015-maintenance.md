# ADR-0015: Review and apply one maintenance step

Status: Proposed

## Context

A source checkout, a Coolify database migration and a Docker restart have different owners and failure modes. An operator needs one place to see the change, identify the risk, approve exactly one step and check what happened after losing the connection. Existing setup, Stable and worker receipts must retain their meaning.

## Decision

Use the full source command `maintenance`. Preserve the installed launcher and the normal setup flow. Keep source selection under the administrator's existing CLI lock. Run host checks on the guided Ubuntu 24.04 amd64 machine from a separate trusted root checkout. The administrator can ask for a single-host health summary and prepare a separate decision for one component. Apply requires the current plan and the owner's confirmation of an exclusive window and an independent tested restore. Refresh the facts after each step. Never silently approve the next component.

- **Solo VPS.** Select an already staged official checkout for an existing, healthy and pinned administrative registration. Check the exact published tag, both trees, configuration, target binding, completed journal, compatible manifest and the live panel. Change only the registered source and release, under the installation lock. A fresh plan can select the retained prior compatible release. The setup identity, installed launcher and root checkout keep their own lifecycle. Exclude recovered observers from this path.
- **Coolify.** Expose an explicit Stable preview. Use the existing plan, checkpoint, durable platform writer, migration checks and resume path. A platform approval never grants permission to run apt. Do not transfer ownership to the dashboard updater.
- **Packages.** Restrict the first profile to installed Docker packages in the same supported family and an explicit set of Ubuntu security updates. Use local authenticated APT metadata. Report uncovered updates separately. Refuse new installations, removals, held or broken packages, downgrade, other origins, unreviewed dependencies and plan changes. Lock the package database and verify the complete selected versions, architecture and digests before committing the same transaction. Keep a durable host reservation through final verification. Do not call dist-upgrade or automatically reboot.
- **After an interruption.** Run package changes in a dedicated systemd unit. Its identity is bound to the plan. A live unit excludes a second execution. Reconcile installed versions and host health under the original reservation. Only a pristine before state permits an explicit retry of that exact set. An exact after state permits verification without reinstalling. A partial or unknown transition requires investigation. Keep failure reasons separate from observed versions. Never infer success from the absence of a process.

## Consequences

A Docker or Compose change can interrupt every application on a host. Preserve the backup, keep recovery access and verify application data from a separate client. The platform probe and container checks do not prove public reachability or delivery of jobs. An operator must pause conflicting deployments, application moves and unrelated automation for the entire window, including owners that ignore Solo VPS reservations. A reboot, database rollback, provider operation or transfer of public traffic needs a separate decision. No package step can become an unrestricted shell command or an approval to change a different server.
