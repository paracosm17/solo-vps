# ADR-0014: Move one portable service between servers

Status: Accepted

## Context

A server identity in Coolify is a placement choice. Changing it cannot by itself transfer a database or user uploads. The offline move inventory continues to serve applications with arbitrary dependencies. This separate path supports a controlled interruption for an application whose owners can stop every writer.

## Decision

For the experimental portable profile, use two independently enrolled, pinned hosts, two Coolify services, one immutable application image, one PostgreSQL database per service and one upload directory. The release is delivered by Coolify. A portable application opts in with a small foreground supervisor and a dedicated unprivileged database role. The operator owns the gate and the transfer. The application owns its schema and data. Neither the application nor the database receives a deployment or management key. Keep routing, secrets and migrations outside this protocol.

The source is the only authority for the direction of the move. Before accepting data, the destination must start sealed and empty. Reserve that destination, close the source gate, stop the writer, block login, verify the absence of sessions and seal the files. Transfer a custom dump and the complete upload tree over pinned SSH. Keep an encrypted copy outside both guests. Retries can use a fresh dump with different bytes. Compare the normalized logical dump including sequence values, the file contents and their modes. Compare the restored database and the full file set while both gates remain closed. Bind both sides to the service identities, host identities, image IDs, local configuration and implementation. Compare the previous receipt while holding each local lock. A lost response is a reason to observe both receipts again. Under the slot lock, sync the gate and slot directories before the controller may use a visible receipt to advance the other host. A failed sync prevents further action. Diagnostic reads following a failed inspection cannot authorize a change.

After staging, require a new direction-specific decision. The source must irrevocably release writing rights before the target can open. A return can reopen only the original service before that decision. After release, recover forward. Moving data back requires another transfer from the current writer to a fresh empty destination. Never re-enable the old snapshot after a new write. The external operator controls the final route and checks the public service separately.

## Consequences

The foreground gate, login and file ownership are distinct. An abrupt process exit during opening can leave some grants in place behind a closed gate. Report them when both inspections work. A confirmed retry revokes those grants before testing access again. Keep all other clients excluded for the entire window.

An outage during the window can leave both services fenced. This is intentional. Neither an elapsed timeout nor a healthy HTTP response confers authority. Do not clone a gate, roll its disk back, force a second deployment or run uncoordinated jobs. This protocol trusts the administrator, the application image, the database contents, the exclusive maintenance window and the integrity of host storage. It cannot fence a privileged process or an independent provider restore. Rehearse an independent restore before an outage. The encrypted transfer covers application data only. Keep a separate backup of the panel and secrets.
