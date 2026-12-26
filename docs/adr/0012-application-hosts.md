# ADR-0012: Application hosts in a shared Coolify team

Status: Accepted for the v1.2.0 experiment

For the [server inventory experiment](../nodes.md).

## Context

An operator wants one dashboard for a controller, a dedicated entry host and additional deployment servers. Coolify 4.7.13 offers deployment, build and combined server roles. Its [server creation endpoint](https://coolify.io/docs/api/endpoints/servers/create-server) requires a private key reference. None of these roles models an entry host that must stay outside the panel's SSH authority.

## Decision

Keep [the observer](0011-existing-observer.md), single and Mini unchanged. Use a separate, operator-owned local registry. Multiple placement groups can share a single Coolify team and a single built-in application server. A group does not isolate tenants. Use distinct controllers for independent trust domains.

An ingress or a future server can appear in the inventory without panel credentials. The existing controller's description can identify its entry path. A panel server record is reserved for an actual application host with an independently provisioned private path and dedicated SSH credential. Never install Docker on ingress to make it visible.

Allow one worker per reviewed operation. Bind the plan to the local SSH identity, team, built-in server, private registry, existing receipts, current server list, worker key material, readiness deadline and validation option. The operator coordinates external writers, isolates the panel API and verifies the worker's readiness. Use one OS account and canonical directory for all writes. The directory lock alone cannot stop other accounts or panel operations.

Use the full source checkout. Reserve all API access for the trusted local Docker operator. Resolve the running panel's immutable container ID through the local daemon and keep the HTTP exchange inside its private network namespace. A replacement listener on a host port must never receive a credential.

Verify the panel's strict host-key policy before creation. Persist intent before sending a single create request. Set the pinned worker host key explicitly. Read back role, endpoint, proxy, key reference, host key and marker before committing the receipt. Optional SSH validation is a separate request after this commit. Never resend validation on replay. Reconcile a lost response only against the matching marker. Proven absence requires a separate review and local archival action after expiry. An API mismatch requires investigation.

## Consequences

The additional server becomes a placement choice in Coolify. The infrastructure owner must arrange its firewall, network, backups, monitoring and recovery. A project still needs explicit deployment, health checks and a migration plan with one data writer. No automatic rebalancing, DNS changes, failover or removal. Persist the registration journal and a separate dispatch record before creation. A surviving dispatch record blocks resubmission when the ledger disappears. Losing both files or reverting the entire directory requires independent review. Preserve the directory without the token. The controller and its Docker administrator are highly trusted. Keep the agent outside both the credential directory and the Docker group.

The routing exporter distinguishes public single-label previews from ticket-protected single-label windows. Owner-declared expected host policy binds the distinction. A separate test must prove expiry and withdrawal. Existing summary keys and receipt validation stay compatible with the v1.1.0 observer.
