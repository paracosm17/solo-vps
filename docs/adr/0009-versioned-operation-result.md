# ADR-0009: Define a versioned operation result for operators and agents

Status: Accepted
Date: 2026-11-27

## Context

The CLI needs to explain source selection, observed Coolify runtime, completed checks, host mutation and safe next action independently. Console text from Make or Ansible does not provide a stable machine interface and can expose private inventory values, raw command output or secrets. A single success/failure flag also loses the case where a platform transition completed and a later audit failed.

## Decision

Use a private, versioned recovery journal as the authoritative durable operation state. It contains the installation and target-reservation identities, pending operation ID, source/environment identities, release-manifest fingerprint, checkpoint references, and phase state needed to reconcile and resume. Derive the bounded public result projection in `docs/contracts/operator-operation-v1.md` from that journal using an explicit allowlist. Render terminal output and the Markdown report from the public projection. Never copy private journal metadata into those outputs. Use stable outcomes and exit codes: `SUCCESS`/`NO_OP` return 0, `FAILED` returns 1, `BLOCKED` returns 2, and `RESUME_REQUIRED` returns 3.

Record requested and active source commits separately from expected and observed Coolify versions. Represent an unavailable target observation and uncertain mutation explicitly as `UNKNOWN`. Track host mutation separately from overall outcome and source-checkout changes. Include named passed, failed and skipped checks, warnings and one stable next action. A failed post-change audit must preserve that the host change was applied and offer verification retry.

Build user-facing text from an explicit allowlist. Do not put raw stdout/stderr, inventory contents, environment values, credentials, tokens or application secrets in either the recovery journal or public projection. The private journal may contain opaque references resolved only under trusted state roots. Do not expose those references or absolute private paths through the public projection. Write the private journal atomically. Preserve the previous readable record after a failed replacement and refuse writes for unsupported newer schema versions. Treat the Markdown report as a view of the public projection, not an authority.

## Consequences

- Resume logic reads the private journal; CLI and Make adapters render the bounded public projection from it.
- The public projection and report do not disclose private recovery identities or metadata.
- Adding or changing result fields requires a schema compatibility decision and fixture updates.
- Tests must cover unknown observations, partial host changes, failed audits, interrupted operations, redaction and atomic-write failure.
- A stable schema is easier for automation and agents to consume, while the Markdown report remains readable to operators.
- The allowlist requires deliberate maintenance whenever a new result field is introduced.

## Alternatives considered

- Parsing Make or Ansible console output is tightly coupled to wording and recap formatting and does not reliably identify secret-bearing data.
- A single integer status cannot say whether the host changed before a later check failed.
- A report-only format is difficult to consume consistently from the CLI and resume coordinator.

## Acceptance

Accepted by the project owner on 2026-11-27.
