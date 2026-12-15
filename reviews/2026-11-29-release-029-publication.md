# v0.2.9 publication and installed tag

Date: 2026-11-29. [Release v0.2.9](https://github.com/paracosm17/solo-vps/releases/tag/v0.2.9) was published as a stable release at 19:55:28 UTC. Annotated tag object `cb0708576f38cb42bcb98406018e4b2e7739982a` resolves to the immutable commit `51b33cff8a9afdd4c653916e7c45ba93eff80bd1`. [PR #44](https://github.com/paracosm17/solo-vps/pull/44) merged by squash. The merged Git tree `691aaec88440e85760c6da9d503f5fce64ac50bc` matches the final candidate.

## Publication gates

- Exact-main [Repository CI / fast-source](https://github.com/paracosm17/solo-vps/actions/runs/46302650204) and [documentation build / Pages deployment](https://github.com/paracosm17/solo-vps/actions/runs/46302650269) passed.
- Full `make release-dry-run RELEASE_VERSION=v0.2.9` passed on the clean exact merged commit with 64 reachable revisions and 685 archive entries. Both pinned QA passes reported 0 lint failures/warnings (183 processed files, production profile).
- An independent Gitleaks scan covered the fetched history and release archive with no findings.

## Installed release verification

The source checkout matched the published commit. Coolify verification passed with no changes. The [bounded production record](2026-11-29-coolify-4710-production.md) and [source review](2026-11-29-coolify-4710-source.md) describe the earlier upgrade. This follow-up adds no fresh-install, deployment or independent recovery evidence.
