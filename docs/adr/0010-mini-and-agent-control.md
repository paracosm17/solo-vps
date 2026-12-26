# ADR-0010: An explicit two-node profile with one application owner

Status: Accepted

## Context

The [topology experiments](../../reviews/agent-topology/PLAN.md) tested private routing and replacement under laboratory controls. Their guest markers, fixed ports, indefinite reservation and simulated provider responses cannot qualify a live installation. An agent needs to recognise an existing installation before deciding whether a change is authorised.

## Decision

Keep single as the default. In Mini the same application VPS retains Docker, the sole Coolify controller, application deployments, volumes, origin TLS and database writes. A second Ubuntu 24.04 amd64 node runs system HAProxy without Docker. Ansible owns OS access, firewall and updates. The first profile accepts one exact HTTPS application name. Administrative access stays independent of ingress. The operator owns certificate renewal and the private transport between nodes. Require authenticated origin TLS, a restricted origin network and an independent negative probe. Reject unexpected authority, direct origin traffic and panel access before admitting a route.

Use a trusted Linux workstation with independently pinned SSH connections. Read a private profile and collect fresh machine, configuration, version and workload observations. Bind approval to the resulting plan, executable revision and target generation. Reserve before effects, journal intent durably and reconcile against host evidence after interruption. A pending operation blocks other writers. Persistent membership outlives the operation. Keep privileged software outside the protocol in the operator's threat model.

Publish root-owned, non-secret AGENTS.md and INFRA.md under /etc/solo-vps. Provide a local discovery command and home-directory pointers when free. Never replace an operator file or follow a symlink. Publish only role, relationships, boundaries, release and safe inspection instructions. A foreign agent may ignore these files. Treat text as orientation. Authority comes only from verified policy.

Agent Autopilot runs the same engine under an explicit short-lived, action-specific owner mandate. Stop on expiry, changed identity, conflicting plans, ambiguous state or unavailable coordination. Default to read-only planning. Do not grant general shell access, DNS, purchases, deletion or implicit update rights from a profile.

Automatic Recovery starts with a prepared replacement ingress. The application node remains the single writer. A replacement application node requires independent fencing, a verified recovery set, isolation across reboot, fresh identity, exact data checks and a separate release of traffic. A timeout alone never proves the previous writer is dead. Keep data recovery gates separate from routing recovery.

## v1 operating contract

[Mini](../mini.md) uses an eight-step receipt. The final receipt binds both node identities, the public projection of the profile and any predeclared standby. Both ingress machines are trusted at the network layer. The WireGuard peers can reach the origin's shared Traefik listener, including the panel virtual host. Only the application authority is forwarded to clients. The standby service exposes TLS solely over an administrator-owned Unix socket.

The [owner](../agents.md) signs each action outside the agent. A privileged local executor enforces a short admission window. The immutable replacement intent permits a newly signed plan after standby certificate renewal or expiry. It never authorises a different peer, controller revision or operation. The application node's verified receipt permits checking membership while the primary ingress is absent. A completed remote receipt and successful readback are authoritative after a lost response, even when no local completion was recorded.

## Consequences

Qualify clean single, single to Mini, interrupted operations, drift, independent approval, replays, reboot, live resource delivery and rollback on isolated systems. Report measured outages and intervention. Distinguish a private VM run from public DNS, external service delivery and provider loss. Large clusters, replication, wildcard routes and provider-specific integrations require separate decisions.

## Security and operational prerequisites

The ingress can read traffic, including cookies. The operator supplies a dedicated ingress certificate and a separate origin identity, without sharing zone credentials or the panel key. Ingress presents only HTTP/1.1 over TLS. Match the TLS server name, a single request authority with optional default port and an origin-form path on every request. Regenerate routing headers. Pin the backend authority and validate the certificate with its own trust store. Health checks must compare an owner-selected marker. Probe other authorities, direct access and the private panel independently. Rehearse certificate rotation, rollback, reboot, lost tunnel and a live single writer before extending support.

The initial private transport is a preconfigured, dedicated WireGuard link. Validate peer identities and addresses on both sides. Preserve SSH and a separate recovery console. Activation closes direct HTTP and HTTPS, so use out-of-band renewal and panel access before switching. Operators retain workstation keys and encrypted backups off-host. If the workstation stops, further progress needs the trusted controller to return. A prepared spare has a separate identity and certificate, protected SSH, HAProxy, an authenticated private link and no workloads.

A ready replacement ingress is REPLACEMENT_READY. Report RECOVERED only after authoritative traffic transfer, fencing and independent TLS at the original name. Without a mandate for the external switch, stop at readiness. Measure readiness and traffic return separately. A laboratory routing simulation cannot establish provider failover or an uptime guarantee.
