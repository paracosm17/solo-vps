# v0.2.9 publication and installed tag

Date: 2026-11-29. [Release v0.2.9](https://github.com/paracosm17/solo-vps/releases/tag/v0.2.9), published at 19:55:28 UTC, is Latest, not a draft or prerelease. Annotated tag object `cb0708576f38cb42bcb98406018e4b2e7739982a` resolves to the immutable commit `51b33cff8a9afdd4c653916e7c45ba93eff80bd1`. [PR #44](https://github.com/paracosm17/solo-vps/pull/44) merged by squash; the merged Git tree `691aaec88440e85760c6da9d503f5fce64ac50bc` matches the final candidate.

## Publication gates

- Exact-main [Repository CI / fast-source](https://github.com/paracosm17/solo-vps/actions/runs/46302650204) and [documentation build / Pages deployment](https://github.com/paracosm17/solo-vps/actions/runs/46302650269) passed.
- Full `make release-dry-run RELEASE_VERSION=v0.2.9` passed on the clean exact merged commit: 64 locally reachable revisions, 685 tracked archive entries; both pinned QA passes reported 0 lint failures/warnings (183 processed files, production profile).
- An earlier exact-main attempt under an explicitly restrictive umask 077 failed a recovery-kit negative fixture: mkdir(mode=0755) was masked to 0700. Rerunning the existing QA contract under umask 022 passed; the evidence log remained mode 0600. This was a test-fixture/environment sensitivity, not a runtime upgrade failure or a weakened recovery permission check.
- Independent Gitleaks 8.30.1 on the operator workstation, official asset SHA-256 verified, scanned all fetched branch/tag history (71 commits reported) and the exact Git archive; no leaks found. The scanner download initially timed out; resumed, verified and extracted on the workstation filesystem. No scanner or release credentials were installed on the VPS.
- Authorized GitHub CLI on the workstation created and pushed the annotated tag, then published the matching prepared notes. The GitHub API confirms Latest, exact tag identity, notes match and source ZIP/tarball URLs. Source archives were not independently downloaded.

## Installed release verification

The maintained production VPS was switched in its existing checkout to detached v0.2.9. The tag was checked against the exact commit before checkout, and the tree was clean. This source-only step did not rerun the Coolify upgrade.

- `make verify-coolify`: PASS, `ok=57 changed=0 failed=0`.
- Managed marker `coolify_version=4.7.10`; no pending upgrade transaction; 17 containers running.
- Earlier post-upgrade `make verify` and `make audit` passed (164 and 96 OK, respectively, zero changes/failures, audit warnings empty).
- Follow-up observation after roughly three hours: Coolify, PostgreSQL, Redis, Sentinel 1.1.5 and Traefik 3.7.16 healthy; existing app container uptime retained; all five discovered application HTTPS root URLs responded 200; dashboard HTTPS responded 200 from both the VPS and workstation. Sentinel authenticated push-status reported zero consecutive failures and a recent successful push; token was not displayed.
- Docker 29.9.3, Compose 5.7.1. Root filesystem observed 31% used. OS reboot required, not performed.

See the [bounded production V5 record](2026-11-29-coolify-4710-production.md) and [source review](2026-11-29-coolify-4710-source.md). HTTP root probes and container health do not prove authenticated application business operations, a new deployment, persistent data after redeploy, a new disposable V3 or fresh-install V4, off-site backup freshness or independent restore. The mandatory local checkpoint was retained; no additional off-site/application backup was made. The published tag remains immutable; this record is a post-publication documentation follow-up.
