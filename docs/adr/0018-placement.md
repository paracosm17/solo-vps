# ADR-0018: Compare capacity and cost without changing placement

Status: Proposed

Proposed for 1.8.

## Problem

An owner needs to decide whether an application should stay on its current host, move to a registered worker or wait for more capacity. Hardware specifications alone say little about the resources left after other workloads. A server under consideration has no measured health. An inexpensive gateway is still an ingress node. The owner may keep the Coolify API disabled.

## Decision

Add a local Advisor to the full checkout. Keep measurement, declarations, comparison and any later change separate. There is no apply verb.

1. Start a new observation round from a private [node registry](0012-application-hosts.md). Bind the request to the full inventory, including the team and node identities. Return neutral aliases and group names only. Use a fresh random round ID. Reject a stale or future round, changed inventory, duplicate keys, unexpected fields, foreign evidence and repeated samples. The files are trusted owner inputs. Their hashes detect accidental changes and mixing. They do not authenticate their author.
2. Collect one short passive sample per application host using the same round. Read local Linux CPU counters, memory and the filesystem that will hold the application. Check that the boot, host key, online CPU set and filesystem stay the same. Require the owner to declare that all workload paths share one local filesystem. Measure the explicitly listed, existing ext4 or XFS directories by descriptor and verify device, inode and mount identities throughout. Reject separate devices. The collector cannot establish that all storage paths were supplied or that quotas allow the write. Return an opaque host binding, resource capacities and the lowest observed headroom. Count only idle CPU ticks as available. A short interval does not establish a sustained peak or service objective. Allow for bursts with explicit reserves. Keep raw addresses, paths, SSH keys, machine identifiers and hostnames out of reports. Do not run load or contact any URL from the collector.
3. Use a single readiness snapshot. An owner can explicitly report a reviewed view when the API is disabled. Alternatively an operator can request a round-bound projection from the existing live Coolify status command. Do not fall back from one source to the other. Require a healthy controller and affirmative deployment readiness. The operator separately checks maintenance, worker registration and readiness, role eligibility, backup policy and application compatibility. A planned node has only a forecast. An ingress is never an application destination.
4. Compare the same workload across the eligible groups. Deduct the owner's safety margin everywhere. Charge growth only on the current node because the existing service already consumes measured resources there. Charge the entire footprint including growth on every other node. Reject a shortfall in any resource. Compare owner-supplied path timings from one perspective over a common window. Require the declared start and end of every series to be in the round and the series to overlap. The reporter remains responsible for every individual attempt. Record errors as well as successes. Exclude unhealthy, incomplete or high-latency paths.
5. Use integer minor currency units for one monthly scenario. Include every current server's fixed cost exactly once, even if it becomes empty. Add the cost of the workload's incremental transfer beyond each host's remaining allowance. Include an extra fixed price only in a forecast for a new host. Unknown prices stay unknown. No provider queries, currency conversion, termination assumption or purchase is implied.
6. Explain each exclusion and return an ordered shortlist. Prefer keeping a viable existing placement when the owner's minimum improvement is not reached. Ambiguity about required observations prevents an unqualified recommendation. Keep readiness, resource feasibility and financial projections visible independently. No output grants access to the controller or authorizes registration, migration, purchase, deployment or traffic changes.

Use the same billing baseline on all hosts. Subtract other traffic, excluding the workload being compared, even on its current host. For a 1000 GiB allowance and 700 GiB of unrelated traffic, enter 300 GiB. Refuse integer amounts that cannot be represented exactly in standard JSON clients.

## Consequences

Repeated comparisons of the same valid round are deterministic. A new observation needs a new round. Operators own workload estimates, applicable rates, traffic forecasts, path measurements, approvals and whether a reported configuration is current. Estimates cannot predict application behaviour during a migration or replace a real restore and capacity test. An independent pinned session is still needed to identify each machine. A user with write access to the evidence can forge a report. Never use a recommendation as a policy signature or pass it directly to a writer.
