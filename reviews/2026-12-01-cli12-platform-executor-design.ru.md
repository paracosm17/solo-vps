# CLI-12.D5.2 · Scoped platform executor and startup completion contract

Дата: 2026-12-01. Статус: D5.3A implementation authorized by owner continuation; D5.3B runtime-profile approval remains separate. База runtime e6ea9e4fdcce51b8a4ab33adeef776aa9a9d6ae9, reviewed draft 871bb68d62a3a975909b906c08eb9350965d65c8 (documentation-only delta). Зависимости: ADR 0007–0009, [D5 proposal](2026-12-01-cli12-platform-serialization-proposal.ru.md), [D5.1 exact OCI review](2026-12-01-cli12-platform-startup-closure.ru.md). Design packet и исследовательские прототипы, не принятое ADR и не новая поддерживаемая реализация.

## 1. Рекомендация и границы

Предлагаю конечный target-side Ansible runner под общей root-owned резервацией: локальное выполнение тех же reviewed ролей, фиксированный вход, защищённые внешние probe barriers и независимый native startup closure adapter. Не подменять Ansible policy вторым Python lifecycle, не создавать daemon, новый VPS или открытый порт. Сохранить существующие Make имена, подтверждения, forward-only recovery и public result v1.

| Вариант | Вывод |
| --- | --- |
| Target-side scoped runner | Предпочтителен: единый процессный scope для Ansible modules/scripts, фиксированный source/runtime. Нужны staging, внешний probe protocol, учёт Docker/Redis/SSH вне scope. |
| Controller-side task/SSH broker | Не выбран: нужно покрыть exec/SFTP/SCP/pipelining/become/retry каждого task; всё равно не закрывает native startup. |
| Controller flock / повторный inspect | Не решают reverse-order TOCTOU. |
| Дублирование role policy / global queue sync / выключение миграций | Нарушают архитектуру или native semantics. |
| Native provider | Upstream cooperative receipt предпочтителен для stock-only production. До его появления исследовать version-bound adapter только в disposable fixture; отдельное решение о runtime profile до интеграции. |

D5.3A может реализовать общий fence и scoped role execution без допуска реального platform writer; D5.3B обязан доказать native closure. Не включать proxy admission отдельно от устранения reverse-order. SUPPORTED=False и default legacy route сохраняются. Platform/install/recovery/evaluation вне нового route, old checkout, panel/manual writers — exclusive maintenance window до собственной квалификации. Не ослаблять D4 reboot recovery restriction.

## 2. Проверенные основания — V2 и bounded V3

Pinned Ansible Core 2.21.3 на exact 871bb68: --list-tasks перечислил 148/112 entries в coolify-upgrade/resume, 162/119 в evaluation upgrade/resume. Это статическое разворачивание, не исполнение. Пути содержат checkpoint/script, template, copy (remote_src), get_url, command, become_user=admin, read-only checks. Внешние проверки management ports в upgrade-preflight.yml и verify-runtime.yml, Sentinel port в verify-sentinel.yml, evaluation имеет дополнительную делегацию. Existing preflight wait_for_connection и ansible_user==admin.user требуют сохранения реальной pinned SSH boundary.

ProxyOperation.prepare/_reserve проверяют predecessor terminal token, только если scope_id соответствует proxy UNIT. Общий guard v1 читает state без типизации scope. Проверка actual guard + ProxyOperation с FakeProxySystemd в temporary directory:

| Входная запись без scoped receipt | guard.read_state | prepare | submit | Результат |
| --- | --- | --- | --- | --- |
| schema 1, released, unknown scope | released | ready | pending | запись заменена |
| schema 2, released, unknown scope | unknown | unknown | unknown | запись неизменна |

Это V2 current behavior, не уязвимость против root и не живая мутация. **Новый platform scope нельзя представить ещё одним произвольным v1 scope**: старый reader не валидирует его closure. Нужны typed record и строгий общий validator.

### Offline local runner — bounded V3, not product guard

Два независимых QEMU/KVM sparse children выключенных D4.5 baselines: Resolute released/18, Noble released/9. 4 vCPU/4 GiB каждый, exact Coolify 4.7.10, strict loopback SSH pin и instance identity сверены. Root-owned private synthetic fixture directory, не product operation-guard. Пакет только из публичных wheels и synthetic playbook/role. Offline venv install --no-index: девять точных runtime package versions (ansible-core 2.21.3 и transitive deps), wheel SHA-256 проверены, разные CPython ABI wheels. pip — отдельный fixture installer; community.general и реальный source bundle не включены.

| Проверка | Ubuntu 26.04.1 / Python 3.14.4 | Ubuntu 24.04.5 / Python 3.12.3 |
| --- | --- | --- |
| Ansible Core 2.21.3 offline | PASS | PASS |
| Synthetic payload | 10,475,520 bytes | 10,475,520 bytes |
| Installed venv | 46,244 KiB | 45,072 KiB |
| copy/template | PASS | PASS |
| command/script cgroup matches unit | PASS | PASS |
| delegate_to: localhost | target hostname | target hostname |
| Separate pinned controller ack, same InvocationID | PASS | PASS |
| Unit completes, product reservation unchanged | released/18 | released/9 |

Transient fixture used Type=exec, ExitType=cgroup, RemainAfterExit=yes, KillMode=control-group, ProtectControlGroups, ProtectSystem=strict, ReadWritePaths only fixture, NoNewPrivileges. Synthetic marker barrier is NOT authenticated RPC or release authority. No actual lifecycle roles, real config/inventory, secrets, platform transition or native writer fault executed. Ansible Core requires Python >=3.12; full dependency/source bundle and arm64 remain unqualified. Transfer/venv sizes are not full product resource budget.

V2 in-memory closure/fence model: 19/19 tests pass (complete/nested child, early release, missing root/marker/probe, pending child after parent, duplicate/late intent, unknown failure, wrong identity/generation/nonce/boot, live executor, controller loss, both orders and simultaneous competition). This is synthetic model only; not durable ledger implementation or Laravel event-coverage proof.

## 3. Proposed common reservation v2

Keep existing root-owned directory, lock inode, fsync/atomic replacement, installation/operation/generation and scope identity. Proposed private schema v2 adds fixed operation_kind (proxy/platform), request binding digest and release-proof digest on released record. Exact fields validated in D5.3A. Scope token/receipt in private scope directories; operation kind selects fixed validator and worker, never arbitrary executable. All live readers/writers share one Ansible module_utils validation owner (solo_vps_guard, solo_vps_operation_guard, proxy preflight, ProxyOperation). Do not promote historical scripts/host_operation_guard.py into second live writer. Sanitized status remains empty/active/released/unknown.

A bare released string is insufficient: under same lock verify recognized kind, exact predecessor token, release proof digest, bound identity and terminal outcome before new admission. Unknown kind/schema, missing lock/token, bad hash/generation → fail closed. Old v1 readers reject v2, demonstrated above. New reader may accept a recognized v1 released proxy only after exact release-verified token check, retaining prior proof and linking new acquisition; no auto-migration of active/unknown or unrecognized v1, no downgrade/reset. Inventory probe-only scopes separately, refuse until proof qualified. Old unguarded checkouts remain outside protocol.

| Proposed private action | Contract |
| --- | --- |
| prepare | Read-only exact registered source/target and next generation, no writes. |
| submit | Durable local ticket first; under shared lock reserve before managed target writes, validate/stage reviewed bundle, persist one-start intent; repeat observes, never starts again. |
| observe | Pinned read-only exact token, boot/invocation, scope, native graph, marker; sanitized output. |
| probe-ack | Fixed pending probe kind/ordinal/nonce and exact binding; bounded status from pinned controller RPC, idempotent same ack, mismatch/late/expired refused. |
| release | Validate exact terminal and native closure, stopped scope; publish released proof digest atomically; exact repeat read-only. |
| handoff | Known stopped predecessor + exact protected checkpoint/finalization phase; advance active generation without free interval; unknown remains active. |

Private stages reserved/staging → dispatch intent → running → waiting external probe → host-closure/verification boundary → terminal → release-verified. No new public enum. Bind all proof to installation, operation, generation, source, manifest, SSH pin, request hash, boot, worker InvocationID. No timeout or forced release. Failed role after writer dispatch is not failed-before-dispatch. Unknown/missing unit on reboot remains unknown absent positive evidence.

## 4. Scoped roles, bundle and controller barrier

Controller verifies official commit/tree, exact registration/pin/plan, then stages reviewed immutable bundle. Pin runtime wheels and hashes per supported ABI/architecture and collection artifacts, source tree/dependency manifest and fixed local playbook. Existing runtime-requirements pins ansible-core, not complete transitive closure. Product bundle must verify paths, size/free space, owner/mode, no unsafe links, digest, atomic staging; root-owned content-addressed source/runtime, recheck before start. D4 small sealed memfd cannot by itself seal a whole venv. No dynamic install in admitted writer, copy of controller environment or arbitrary extra-vars/plugins. Only allowlisted typed role inputs, no full inventory, SSH private key path/identity, age identity or raw .env. Preserve history and clean only verified owned inactive artifacts.

Keep role mutation/marker owner; refactor existing task boundaries rather than fork role logic. Preserve real external SSH preflight; local inventory must separate authorized admin identity from actual local execution user. Retain become_user=admin verification. New platform unit needs specific HTTPS/Unix socket, data/marker/scratch paths and privilege transitions; do not copy proxy AF_UNIX-only profile or broaden to writable root. Audit actual write paths and resource/time limits.

Replace only the external delegation boundary with fixed operation-specific private probe barrier at reviewed logical points. Runner emits known probe kind/nonce, controller checks already registered endpoint/ports from workstation (no target-chosen destination), acknowledges via exact pinned RPC. Persist ack before same task stream continues. On SSH/controller loss, exact pending barrier may reconnect; timeout retains active/unknown, no new writer. If host closure proven but external check fails, design known verification/finalization-only continuation with exact role marker, not blind Compose/migration replay. If missing host proof, remain unknown. Preserve task ordering and prove this path before support. Synthetic marker is not product auth.

## 5. Native startup receipt — separate qualification gate

D5.1 showed health, s6 status and empty cgroup cannot account for detached migration/Redis/SSH/Docker. Proposed finite causal work graph for exact attempt: root-owned append-only bounded typed ledger outside mutable Redis/DB, durable intent before dispatch, accepted identity, running, definitive outcome. Roots inherited entrypoint profile, migration, seed, init, native reconcile; explicit no-op only with proof pinned policy does not require root. Child binds parent before queue/SSH/Docker, records descendants recursively. Keep producer open through deferred after_commit/destructor dispatch; seal only when no further child can appear. Missing/late/conflicting event, unrecognized branch, restarted container/Engine/boot, unresolved attempt → unknown. Queue JobProcessed alone, unique-lock skip, release/retry, clearing Redis, raw logs or health not completion. Initially fail closed on retry unless exact old stopped proof and reviewed policy. Require independent DB migration repository comparison with no swallowed error, actual startup return/caught-error policy and scoped nested SSH/Docker outcomes.

Provider authenticity/persistence: fixed operation-specific local helper/socket, verify exact trusted container/process membership and invocation/nonce, typed event allowlist, replay resistance and bounded durable writes. No arbitrary command handler, raw serialized/encrypted job payload, secrets or global queue drain. Same-uid file marker insufficient; root/platform-admin compromise outside existing trust boundary. Ordinary panel/API/background work outside finite attempt and serialization guarantee. Audit actual job paths incl after_commit, uniqueness, delayed/retried/released jobs, failures caught by Init and masked foreground status. Passive observation alone insufficient.

Stock 4.7.10 has no qualified provider. First research minimal cooperative startup/error/queue attribution hooks in an explicitly instrumented disposable exact-version fixture. Prefer upstream cooperative receipt for stock production; a derivative image/persistent override requires separate owner decision and D4 requalification (current adapter rejects unreviewed image/shadowed code). Do not silently change image or mount over app/vendor/bootstrap, switch global QUEUE_CONNECTION to sync (Init rebuilds config cache and job semantics differ), disable migration/seed/Horizon. Until provider proved, keep writer admission closed even if runner works. This does not determine historical 4.7.8 receipt-loss cause.

## 6. Vertical slices (approval required before product changes)

| ID / executor | Goal / files / dependency | RED/GREEN acceptance and limits |
| --- | --- | --- |
| D5.3A.1 / Python guard | Typed shared reservation/readers + receipt dispatch; solo_vps_guard.py, solo_vps_proxy_operation.py, solo_vps_operation_guard.py, solo_vps_proxy_preflight.py, existing tests; owner design approval | Unknown released kind, forged/missing receipt, stale v1/2/mixed readers, exact identity, both race orders. One owner, verified migration only, atomic release/handoff, no support change. |
| D5.3A.2 / Ansible runner | Fixed local bundle/worker, existing role boundary, pin and probe adapter; depends A.1 | Source/ABI/path/secret/extra-vars injection, staging/start crash, duplicate submit/ack, wrong locality and privilege. Exact scope and external barriers, no real writer admitted yet. |
| D5.3A.3 / integration | Make and direct upgrade/resume guarded route; existing playbooks/roles, controller/tests; A.2 | Reject bypass, wrong confirmation/pin, old/unregistered source. Existing defaults retained until qualification; no alternative writer when admitted. Marker owner unchanged. |
| D5.3B.1 / native researcher | Disposable exact-version startup/queue attribution adapter; D5.1/D4 | Actual migration/seed/init failure including caught error, delayed/failed/released/unique-skip jobs, unknown descendant and nested Docker/SSH loss. Prove finite closure; no product runtime-profile change. |
| D5.3B.2 / native+Ansible | Approved provider, exact image/source, graph and release predicates; A and B.1, separate runtime decision | Missing/replayed/mismatched receipt/container/Engine/boot, detached work with healthy container. No false release; known finalization-only recovery/checkpoint handoff or unknown remains active. |
| D5.4 / runtime+critic | Real 26.04 then separate 24.04 4.7.8→4.7.10 transition, prior proxy matrix after shared code/profile changes | Both orders and simultaneous admission, SSH loss, known interruption, no-op, external probes, migration/queue/Docker failures, verification-only retry. No DB downgrade or historical unknown overlay mutation. |
| D5.5 / docs+release guard | Entry inventory, operator/maintenance-window contract, ROADMAP, independent security review | test-operator-cli, lifecycle validate/test, operator-surface, syntax, ci-fast-source, qa-static, staged review/Gitleaks. Scoped evidence; separate admission decision, no release/merge/production. |

D5.2 research/design packet completed and D5.3A started on owner continuation. Native runtime profile remains a separate unresolved approval/qualification gate. Actual guarded platform transition not started. SUPPORTED=False.

Private evidence manifest SHA-256 (20 local materials): 9e4b83506eead42c9135f51e0e08212ca482fc9c2d216ba653b12b0a32574140f3. Both independent children powered down normally; original baselines and all previous unknown overlays unchanged. Only sanitized observations in public report; raw local paths, identifiers, logs and controller material remain private.


## D5.3A.1 progress (2026-12-01)

[Typed reservation v2 implementation and evidence](2026-12-01-cli12-typed-reservation-v2.ru.md): RED/GREEN, strict shared reader, v1 preservation, v2 scope/receipt and predecessor binding, V2 mixed-reader and bounded V3 old-to-new proxy NO_OP (g19/g20). Platform active blocks, no platform release validator/writer yet. Next D5.3A.2; native profile remains unapproved/unqualified, admission closed.
