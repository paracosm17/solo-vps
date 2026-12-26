# Solo VPS product ideas

The [delivery plan](ROADMAP.md) owns priorities and evidence. [README](README.md) describes what the owner can use today. This index keeps the 14 ideas from the [original founder proposal](https://github.com/paracosm17/solo-vps/blob/eb06c3d976d340ad96c3921b23753c7c3033a39b/BACKLOG.md) with their current scope. Development features require a working checkout until a release includes them.

## First installation and regular use

| ID | What the owner needs | Current scope and remaining work |
| --- | --- | --- |
| UX-01 | Reach the dashboard with minimal input | The [setup wizard](docs/setup.md) passed an assisted Ubuntu 24.04 walkthrough. Repeat on a clean Ubuntu 26.04 target and observe an independent user following the published instructions. |
| UX-02 | Review one update and confirm it once | [Versions and preview](docs/operations/updates.md) stop at the first missing step. Qualify the [fresh-install proxy](reviews/2026-12-17-guided-ubuntu-24.md) for updates. A confirmed plan can stage a separate checkout. Activation requires independent recovery and interruption evidence. |
| UX-03 | Get a useful summary without task logs | `diagnose` explains observed failures. `next` gives [one recommendation](docs/operations/status-and-logs.md) in text, JSON or a private draft. Observe an owner handling an interrupted update without hints. |
| AI-01 | Let an authorized agent find the next step | [Agent guide](docs/agents.md) includes `diagnose --brief` and `next --json`. [Two independent readings and ten response measurements](reviews/2026-12-15-operator-next.ru.md) at V2. Repeat with live observations. |
| AI-02 | Report a reproducible problem privately first | `--issue` prints a local draft. The owner checks the details and approves any external submission. No telemetry or automatic posting. |
| DOC-01 | Find the right procedure on the first screen | The [overview](docs/index.md) now introduces the setup options in reading order. Keep [browser checks](scripts/check_docs_routes.py) for all three languages and observe a first-time reader on desktop and mobile. |

## Maintenance and delivery

| ID | What the owner needs | Current scope and remaining work |
| --- | --- | --- |
| DEP-01 | Know which upstream changes matter | `versions --watch` polls three upstream releases. [Source comparison](reviews/2026-12-15-coolify-4711-source.ru.md) automates hashes, migrations and adapter checks. The 4.7.11 amd64 image matched the candidate Git files and all nine vendor hashes. Live qualification remains open. |
| UPD-01 | Opt in to scheduled updates | Deferred until the manual path proves interruption handling, verification and independent recovery. [Window, notification and stop policy proposal](reviews/2026-12-15-operator-next.ru.md) is ready for review. |
| CI-01 | Deploy within hosted CI quotas | [Runner calculator and optional workstation check](docs/ci-ghcr.md) available. [Local Docker rehearsal](reviews/2026-12-15-docker-lab.ru.md) exercised the example and verification step. Main exports final-layer cache for read-only reuse in PRs. Measure cancellation, paid usage and cache reuse on GitHub while preserving digest verification. |
| CI-02 | Choose a self-hosted runner if appropriate | [Compared hosted and isolated single-job runners](docs/ci-ghcr.md). Keep hosted runners. Changing ownership requires an architecture decision. |

## Optional services

| ID | Idea | Decision still needed |
| --- | --- | --- |
| OBS-01 | Self-hosted dashboards, metrics and logs | [Resource and recovery comparison](docs/operations/after-basic-setup.md) documented. Keep the managed option. A self-hosted stack stays deferred. |
| OPS-01 | Simpler backups and external checks | [Guide off-site setup](docs/backups-restic.md) and [order the move rehearsal](docs/move.md) before a rehearsal. The [recovery worksheet](docs/operations/after-basic-setup.md) separates off-site access, restored data age and alert delivery. Test the provider path independently of the VPS. |
| SHELL-01 | Optional terminal profiles | Keep interactive preferences independent of non-interactive automation. Deferred. |
| OLD-01 | Earlier proposals | Retain the [original list](https://github.com/paracosm17/solo-vps/blob/eb06c3d976d340ad96c3921b23753c7c3033a39b/BACKLOG.md#4-other-retained-earlier-ideas) for future decisions. The maintained compute topology remains one VPS. |
