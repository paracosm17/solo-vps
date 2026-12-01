# CLI-12.D5.3A.1 · Typed common reservation v2

Дата: 2026-12-01. [D5.2 design](2026-12-01-cli12-platform-executor-design.ru.md) — пользователь после предложения об утверждении дал указание выполнять следующие CLI-12 задачи; это принято как разрешение на D5.3A (private guard/runner/probe boundary), не на изменение native Coolify image/profile, public contract, ADR или открытие admission. RED 7e349d1, GREEN bb3fe9dbee0411f8338142f69c331762a2df68e6. Срез D5.3A.1 выполнен: V2 и bounded V3 для named proxy NO_OP migration path, platform runner не реализован.

## Изменение и границы

Общий Ansible module_utils/solo_vps_guard.py стал единственным местом проверки private reservation shape и fixed proxy token/receipt. Existing solo_vps_operation_guard.py и solo_vps_proxy_preflight.py используют этот reader; ProxyOperation использует тот же validator, включая код внутри sealed worker archive. Public state projection остаётся empty/active/released/unknown. Никакого нового executable/CLI или второго production guard. Historical scripts/host_operation_guard.py остаётся v1 test-side owner, не live writer.

- v2 сохраняет state/installation_id/operation_id/generation/scope_id, добавляет fixed operation_kind (proxy/platform), request_sha256 (canonical request), predecessor_sha256 (null только generation 1; иначе exact previous proof), release_proof_sha256 только на released record. Strict generation bound, field allowlist, kind-specific unit name and digest validation.
- New proxy token retains existing internal receipt version, but binds reservation_schema=2 and predecessor link into unit derivation and completion binding; v1 unit/token derivation byte-compatible. Downgrade of v2 record to v1 rejected even at generation 1. Fresh successor binds canonical previous released record and token digest; linked checkpoint handoff binds exact prior terminal token. Prior scope evidence remains intact.
- Under common flock, released is accepted only when fixed proxy scope, exact ticket/unit, canonical request, terminal receipt, release-verified phase, and v2 release digest agree. Missing/unsafe token or scope, unknown kind, unverified historical v1 release, checkpoint-interrupted or digest mismatch => unknown, never idle. Active shape is conservative active/unknown; no new admission on either. Platform typed active record blocks proxy; platform release is not recognized without future provider. No platform writer is added here.
- Known v1 active operation remains v1 during exact observe/release or known checkpoint handoff; no migration of active/unknown. New generation after verified released v1 uses v2; unknown v1 remains blocked. Old readers reject v2 rather than silently accept it. Shared state writes remain atomic/root-owned; release writes terminal token before record, rechecks the persisted proof and only then publishes released. Uncertain write preserves conservative recovery behavior.

## Source verification

RED: 30 proxy tests, seven expected failing assertions on old implementation. GREEN: 62/62 focused guard/proxy tests, including strict predecessor, downgrade, v1 handoff/release, malformed digest/kind, unsafe/missing token/scope, exact retry and atomic release failure. Existing historical guard tests updated to treat unproved v1 release as unknown. Separate mixed-reader model loaded actual f8702ca old guard and proxy writer, created real-format v1 release using FakeSystemd, then new code admitted/released v2. Old reader refused both active/released v2; prior token bytes unchanged. V2 only for models. Synthetic platform active blocks proxy, no actual platform writer race.

Full ci-fast-source PASS: operator CLI 292 tests (286 PASS, 6 PHP skipped because controller PHP absent; unchanged PHP tests previously exercised in exact OCI), platform lifecycle 79 PASS and validator PASS, operator surface 7 PASS and validator PASS. qa-static PASS (202 files, 0 failures/warnings, local informational PATH message). Final minor cleanup (remove unused top-level alias/import, reuse shared TICKET_FIELDS) followed by 62/62 focused replay; broad gates ran before that nonbehavioral cleanup. Gitleaks not installed on first PC; exact staged diff SHA-256 transferred to second PC, verified before scan, no leaks. No new coverage metric measured. Source manifest SHA-256 (7 local artifacts): 6f5bebf5c326a863beb964fe6b1d8757df105dfae152177b4eb0974cc4e2853c.

## Bounded V3 exact old-to-new replay

Separate QEMU/KVM sparse child of stopped D4.5 Resolute final released/18 (original and historical unknown overlays untouched), Ubuntu 26.04.1, exact Coolify 4.7.10/Traefik 3.7.16, strict pinned loopback SSH and instance identity. Source bb3fe9d; detached lab-only 961ef49c04e656c960a9a7480b5690d5bfc80293 differs solely SUPPORTED=True. No mutation to product branch admission flag.

| Stage | Verified |
| --- | --- |
| v1 released/18 | old and new actual reader returned released, prior exact release-verified token; qualified public preflight PASS, reservation and proxy unchanged. |
| g19 new Make NO_OP | complete/released v2, changed=false, 3.7.16; predecessor digest, canonical request digest, terminal token digest match; old token unchanged. Old reader unknown, new released. Network/backend/Coolify identities preserved, TLS healthy; proxy started before test. |
| g19 repeated Make | exact same saved released ticket; no new generation, complete. |
| g20 separate disposable controller | same installation + target pin, separate registration without ticket; new Make NO_OP complete/released v2, exact predecessor proof and request/release digests, prior token bytes unchanged, unchanged proxy container ID and HTTPS; old reader unknown and new reader released. |
| final v2 preflight | PASS, record unchanged, HTTPS. |

Both NO_OP ledgers contained header + one entered/succeeded proxy-version pair (reviewed wrapper accounts for Docker exec version); no proxy lifecycle/network writer, no pending checkpoint. First harness asserted empty ledger after successful g19 and failed; corrected to verify actual pair and re-observed same g19 without another dispatch. Second attempt with same local ticket correctly returned existing result rather than starting g20; new independent controller then admitted g20. These were harness expectation errors, not product failure. No claim of no Docker commands, fresh upgrade/rollback, full native adapter failure/recovery or Noble replay at new source. D4.5 positive/negative mutation evidence is historical to its exact worker. All shared changes require renewed D4 matrix before support. Product state remains SUPPORTED=False.

Runtime evidence manifest SHA-256 (12 local artifacts): 667deeff7323c7fedfe7329272ffef10f538186cfd3c36a11e19e6d670bb035c. Child powered down normally at released/20 and retained. Raw local paths, token identities and logs remain private.

## Remaining

D5.3A.2: fixed root-owned verified local Ansible bundle/runner, external probe RPC and input allowlist, preserve actual controller-side network/Sentinel checks. D5.3A.3: wire existing Make/direct upgrade/resume without alternate writer when admitted. D5.3B: finite startup-owned migration/queue/Docker/SSH closure provider remains unqualified; native image/profile change not approved. D5.4: full real transition/resume and both race orders on both LTS, plus renewed proxy matrix. D5.5: final review and admission gate. CLI-11/12 OPEN. No merge, release or production access.
