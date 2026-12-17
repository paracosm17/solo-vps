# ADR-0007: Add a stable operator CLI while preserving Make compatibility

Status: Accepted
Date: 2026-11-27

## Context

Solo VPS has explicit Make entry points and reviewed Ansible playbooks. `make update` currently shows an update plan. A new stable `solo-vps` command should provide status and operation reports first, then coordinate a reviewed update without moving host policy out of Ansible or the Coolify role. Directly parsing Make or Ansible console text would not provide a stable operation result. Replacing the Make interface would create unnecessary migration work for existing operators and automation.

## Decision

Add a controller-side `solo-vps` launcher that uses the existing scripts, Make targets and playbooks. Keep the existing meaning of `make update` as plan-only. New state-changing CLI operations must show the exact source and platform target and bind explicit operator consent to that plan and the observed starting state. A changed starting state invalidates the consent. Non-interactive execution requires the same explicit plan-bound consent.

Keep host mutation and transition policy in Ansible and the existing Coolify integration. The CLI coordinates those owners and presents their structured result. Do not move role policy into a second Python implementation. Keep compatibility entry points for existing Make users. Only entry points participating in the new target-operation reservation receive its serialization guarantee.

## Consequences

- Operators can adopt the CLI without losing documented Make commands.
- The controller must maintain a stable interface over existing Make/Ansible operations and their structured results.
- The CLI and Make remain two supported entry points, which adds integration and compatibility tests.
- Old checkouts and direct playbook invocations cannot honor the new shared reservation. First registration and transitions from old source require an operator-controlled maintenance window until all conflicting writers use the protocol.
- This decision does not authorize unattended updates or change the existing reviewed-transition requirement.

## Alternatives considered

- A thin text-parsing wrapper around `make update` is smaller, but it cannot reliably distinguish plan output, warnings, partial host mutation, or failed post-change audit.
- Moving Ansible host policy into Python would create two owners for host behavior and duplicate existing checks.
- Replacing Make outright would force migration of existing operator workflows before the new CLI is proven.

## Acceptance

Accepted by the project owner on 2026-11-27.
