# Solo VPS 1.0 acceptance record

The default remains one application VPS. [Mini](../docs/mini.md) adds one ingress for one hostname. A second ingress is optional and private. Probes use synthetic names and data. V2 means source or local protocol evidence. V3 here means a controlled disposable guest run. The lab used KVM with console-pinned OpenSSH inside isolated Linux controllers. No real application accounts or production routes were used.

## Reproducible checks

- Source and release checks run from a clean checkout. Use `make ci-fast-source`, `make qa-static`, `make docs-build` and `make release-dry-run RELEASE_VERSION=v1.0.0`. The last command requires an absent candidate tag.
- For the reviewed single lifecycle use the [Test Lab](../scripts/solo_lab.py) with an isolated private TAP controller, then `prepare-platform`, `onboard`, `test-upgrade`, `test-replay`, `test-reboot` and `test-verify`. Check the Ubuntu version and serial host identity first.
- The [Mini fixtures](../experiments/topology/lab) require an owned, empty lab, three disposable Ubuntu 24.04 amd64 guests and a separate controller. The guest setup adapter supplies synthetic private addresses. Use `v1_fresh.py provision replay` on the application VM, `v1_ingress.py edge mismatch prepare secure` and `v1_ingress.py probe prepare secure` on the dedicated nodes. Test `v1_lease.py` before enrollment. The demo never provisions a public hostname.

## Observations

- **Mini** · V3. The first pair exercised an existing single host, dedicated TLS, separate WireGuard keys, interrupted effects, a new leaf during a pause, a lost final response, concurrent operators, a handler competing with Mini, a protected origin, mismatched authority, a WebSocket echo, reboot, repeated checks and an unchanged application writer. A Coolify resource deployed v1, updated to v2 and restarted via the API. The legacy checks cover the tested CLI and Ansible paths. Arbitrary privileged software is outside that boundary.
- **Agent Autopilot** · Ed25519 signing and CLI execution used temporary test keys. The initial run rejected a tampered request, resumed after a stopped worker and preserved the owner's home note. V2 covers an unrelated concurrent completion, expiry, retained parent reservation, leaf replacement, new approval and lost final response. A foreign agent must never be given the trusted executor account.
- **Recovery** · The first interrupted rehearsal used a loopback-only prototype. Its timing does not qualify the final Unix socket implementation. Keep automatic standby preparation separate from a restored public route. A stopped guest simulates an unavailable host. It does not establish permanent loss or revoke the previous server's authority.
- **Standalone play** · V3. On the replacement guest a failed handler kept its child claim. The same boot and an incorrect fingerprint after reboot were refused. The exact reviewed fingerprint allowed release after reboot. A new administrator login passed and direct root SSH was refused.

## Historical checks and limits

The [external alert and storage exercises](2026-09-28-runtime-evidence-summary.md) include receipt of DOWN and UP email after a whole-host outage and off-site database and restic recovery. The [previous private VM series](2026-12-17-solo-vps-test-lab.md) and [P4/P5](agent-topology/PLAN.md) record separate replacement and migration rehearsals. These observations apply to the scenarios and code documented there. External providers and delivery were not exercised again for this release. No delivery SLA, zero downtime, live public DNS cutover or automatic application failover is claimed. The historical migration sample included a failed probe.

Operator action remains required to prepare transport, supply and renew certificates, approve effects, change DNS, verify the outside path and recover data. On failure preserve receipts, the sole application writer and the last good keys. Repair the route and recheck. An independent provider run and full walkthrough from an unrelated operator remain open.
