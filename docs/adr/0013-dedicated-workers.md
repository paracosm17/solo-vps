# ADR-0013: Dedicated application workers

Status: Proposed

## Context

An owner may need another deployment target without making an existing gateway a Docker host. The inventory and the Coolify registration receipt from ADR 0012 describe team membership. They do not prove that a machine is safe to use.

## Decision

One Coolify team owns deployments across named placement groups. A controller, a gateway and a planned node are never candidates for worker provisioning. A worker starts on a dedicated clean Ubuntu 24.04 amd64 host. The owner provides a trusted private interface, a separate public-key administrator, a pinned management transport, recovery console access and exclusive control of the window. Neither a provider firewall nor a VPN endpoint on the host is provisioned implicitly.

Use the full source checkout on a trusted controller. The operator binds each change to one host, approved keys, the requested action, the running code and the current receipt. The first play prepares the administrator without closing bootstrap access. The second requires a new administrator connection with non-interactive sudo and explicit human verification. Ansible owns host changes. The private deployment listener grants root-equivalent access only to the dedicated Coolify key from the declared peer. Application publication is a separate decision. Docker publications must not bypass the inbound policy.

Membership occupies the existing host guard permanently. Mini and standalone writers using the checked reservation parser refuse the worker record. This cannot fence arbitrary root processes, older unguarded commands, provider jobs or Coolify background sessions. A pending change survives disconnection. Retry an interrupted play only under a new approval after stopping the old controller and rebooting the dedicated guest. Never reset its receipt. Implicit timeouts are unsafe. Only a completed phase can be reported ready.

Registration remains a separate approved operation. The owner drains and backs up the machine, stops new jobs and removes the server and its key in Coolify. Retirement checks for running and stopped workloads, volumes and active deployment connections, disables the private listener and revokes its key. Keep the old host isolated for rollback. The replacement gets a distinct alias, fresh host and deployment keys, and its own enrollment. A replacement never inherits administrative secrets or an old SSH pin.

## Consequences

This boundary allows independent host and panel recovery. A healthy host alone proves neither panel membership nor a usable backup. A privileged controller could alter the worker or create additional credentials. Retirement assumes uncompromised machines and sole custody of the credentials. Rebuild after a compromise. Single, Mini, observation, DNS, ingress policy and provider resources remain under their existing owners.
