# ADR-0011: Observe an existing installation without taking ownership

Status: Accepted

For v1.1.0. See [the operator guide](../existing.md) and [the controlled rehearsal](../../reviews/v1.1-acceptance.md).

## Context

An externally managed entry host can already serve several SNI names, forward through a restricted reverse channel and terminate TLS for a few local exceptions. One application host can run a recovered Stable panel, a separate application proxy and an independent connector. Enrolling this topology as [Mini](0010-mini-and-agent-control.md) would change the transport, firewall, TLS trust boundary and supported versions. An upgrade must preserve the working path and the only writer of application data.

## Decision

1. Protect the recovered controller first. A full checkout can read both CLI registrations, the active binding, the original source and manifest, and the two host receipts. Lock history and active state in that order before the host guard. Refuse other journals, active writers and ambiguous layouts. Re-read before publishing an encrypted generation outside the live tree. The backup owner transfers it and authenticates a separate digest. Offline restore validates files and relationships without executing a recovered tree or changing local identity. Keep the age identity separate. No new schedule, snapshot selector or pruning.
2. Accept only an explicit snapshot of four owner reports. Compare observed routes to a separately prepared expected policy and counts. Preserve gaps for failed, incomplete, inconsistent, future or stale evidence. Require independent restoration of the exact snapshot for each declared data class. The local observer stores a baseline and first time floor. It has no credentials, discovery service, latest-generation ledger or remotely enforced lock. An issuer can lie. Require trusted report delivery and external generation tracking.
3. Separate status access from write authority. An opt-in reader compares a pinned full checkout and the original admin reader over real SSH. The host must confirm its own recovered controller binding. Only the explicit reader command uses this selection. Normal management keeps its release, pin, inventory, source and guard. Older clients, the root update checkout and external writers cannot be fenced by an observer. Require separate coordination before collection or any change.
4. Publish external-role notes by explicit per-host plan only. Keep existing files, including user pointers. Distinct approval covers each pointer pass, guide removal, reader rollback and observer removal. Observed state can recur. A matching plan is a consistency check and never a transferable grant.

## Consequences

A controller can compare a recovered pair without changing Docker, SSH, routing, backup retention or deployment ownership. Review application image changes manually. The baseline tracks component versions, project and workload counts, route policy and identity. It cannot detect an image-only application change. An observer is reversible even while the reader is offline. Remove only the matching local selection and then the registration. Examine disconnected home pointers separately.

The cost is a deliberately narrow recovered profile and a trusted input boundary. The observer cannot assert service availability, prevent concurrent deployments, reopen a lost application host, replace the default writer, fail over DNS or infer a provider restore from object timestamps. Expanding these guarantees needs a separate decision and independent service evidence.
