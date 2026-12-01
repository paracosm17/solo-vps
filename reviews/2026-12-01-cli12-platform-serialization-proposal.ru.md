# CLI-12.D5 · Полная резервация перехода Coolify

Дата: 2026-12-01. Статус: DESIGN PROPOSED, требует решения владельца перед изменением execution/recovery boundary. Не является новым ADR или решением об эксплуатационном допуске. База product runtime e6ea9e4; штатный SUPPORTED=False.

## Контекст и карта влияния

CLI-12 требует полного guard для upgrade/resume/proxy; для platform и recovery утверждённая карточка разрешает либо участие, либо явно обозначенное окно обслуживания. ADR 0007 сохраняет Make, ADR 0008 требует exact target reservation и доказуемый scope/closure, ADR 0009 запрещает сырой stdout/stderr и приватные ссылки в public result. Не переносить host policy из Ansible в новый оркестратор, не добавлять второй VPS.

- Make coolify-upgrade / coolify-upgrade-resume → одноимённые playbooks → import preflight.yml, operation_guard:inspect, роли upgrade/upgrade-resume. До первой записи upgrade делает checkpoint; затем staging, protected pending marker, artifact/config promotion, compose up -d, runtime/proxy reconciliation, verify, удаление staging/marker. Resume проверяет исходную пару и identity marker, затем повторяет promotion/start/verify, не откатывает БД.
- coolify-evaluate-upgrade/resume использует те же роли, но также evaluation-only directories и Sentinel checks. coolify.yml (platform / coolify) и recover-coolify.yml (coolify-recover) имеют initial gate, но отдельный install/reconcile/recover contract. Legacy proxy и старые checkouts вне полной резервации.
- upgrade-preflight.yml и verify-runtime.yml содержат delegate_to:localhost для проверки недоступности 8000/6001/6002 **с контроллера**, не с самого VPS. Нельзя бездумно перенести весь playbook на target и считать такой probe эквивалентным.
- Текущий guard.read_state берёт короткую блокировку и освобождает её до следующей Ansible task. У ProxyOperation есть отдельная durable active reservation и sealed scope, но он не видит уже прошедшего legacy gate. Общая схема reservation v1 фиксирована, ProxyOperation.prepare интерпретирует released token своего scope; неизвестный scope/new schema нельзя автоматически считать безопасным.

V3 final Resolute: шесть platform/evaluation playbooks отказали с changed=0 при active proxy reservation. V2 reverse-order model: реальный inspect вернул empty, фиктивный legacy writer оставался жив, ProxyOperation.prepare вернул ready, submit — pending с новой active reservation. Это воспроизводит отсутствие fence, не фактическую одновременную мутацию реального VPS. Следовательно, добавление ещё одного inspect до следующего task не решает TOCTOU.

## Выбор для следующего среза

Предлагаю не включать proxy admission отдельно от устранения reverse-order для поддержанных upgrade/resume. Сохранить общий root-owned reservation и точные installation/operation/generation, прежние Make имена, protected role markers, forward-only resume и public result v1. Для остальных конфликтующих путей (platform/install/recovery/evaluation вне нового route, прежний checkout и panel) до их собственной квалификации указать exclusive maintenance window; initial interlock оставить. Не обещать глобальную сериализацию panel.

Первый исследовательский прототип сравнивает два способа сохранить **один** источник Ansible role policy:

1. Предпочтительный для исследования: ограниченный target-side sealed lifecycle runner запускает те же reviewed Ansible tasks в одной scope, с отдельным точным pinned runtime и allowlisted fixed entrypoint. Это устраняет разрыв между обычными SSH task processes, но требует решить доставку/проверку runtime/source, объём и secret boundary. Никаких новых слушающих сервисов. Controller-side probes остаются на pinned controller; target runner не заменяет внешнюю проверку локальной. Пока не доказан безопасный lifecycle staging и переход через delegate_to, это вариант, а не принятая архитектура.
2. Альтернатива без Ansible runtime на VPS: scoped task broker/transport для существующего controller playbook. Надо охватить все remote command/module/file transfers (copy/template/script/get_url, cleanup, reconnect), проверить membership и exact task identity до dispatch, и сохранить факт незавершённой передачи. Один connection wrapper без учёта SFTP/SCP и отдельных privileged tasks недостаточен. Сложность такого протокола может превышать target runner.

Отвергнуты: только controller flock; TTL/force release; reservation, отпускаемая после Ansible recap или пустой cgroup; произвольный remote command из ticket; второй Python lifecycle, повторяющий upgrade role. Здоровье контейнера и отсутствие новых migration files в диапазоне 4.7.8→4.7.10 не доказывают завершение всей startup/migration work. Нужен review exact OCI startup scripts/entrypoint, Docker daemon detached work, native reconcile and queue evidence; конкретные closure predicates определить до разрешения release. Если точного closure нет, сохранять active/unknown.

До первого writer требуется повторить план-bound preconditions и SSH binding под действующей резервацией. Не принимать paths/commands из VPS report, не копировать приватные ключи контроллера или raw ENV в bundle; приватные временные файлы root-owned/mode 0600, cleanup только принадлежащего attempt staging. Не вводить автоматическую миграцию старой active/unknown reservation. Новый scope/record/runner format, если он нужен, согласовать с владельцем до product implementation и отдельно испытать совместимость old/new readers.

## Карточки следующей работы

| ID / исполнитель | Цель, файлы и зависимости | Ограничения, тесты и приёмка |
| --- | --- | --- |
| D5.1 / исследователь runtime | exact Coolify 4.7.8/4.7.10 OCI startup and migration closure, source/OCI hashes, roles upgrade/resume/reconcile/verify; зависит от D4.5 evidence | Read-only review и disposable probes; классифицировать все writers, внешние probes и daemon work, определить положительный receipt либо unknown; не заявлять closure по health. |
| D5.2 / архитектор + инженер | выбрать target runner или scoped task broker; общий guard/probe, existing roles, controller/pinned environment; зависит от D5.1 | DESIGN APPROVAL перед новым execution/state boundary. RED: обе очередности race, exact owner, malformed token, stale writer, dropped SSH; GREEN: один writer, no false release, no new public command. |
| D5.3 / инженер Ansible | wire Make и direct upgrade/resume, evaluation path только при согласованном покрытии; action/library/playbook/tests | exact source + manifest + target pin; nested same-owner allowed only by proven scope; v0.2.8/0.2.9 legacy вне protocol, compatibility/default route not silently changed; test-operator-cli, lifecycle, operator-surface, syntax, ci-fast-source, qa-static. |
| D5.4 / runtime engineer + critic | real 26.04 first, separate 24.04, actual transition and forward resume in disposable lab | upgrade vs proxy both orders, two controllers, no-op, SSH loss, known marker interruption, detached failure, external port probes, exact receipt/verification, private logs only. No database downgrade. Retain unknown snapshots. |
| D5.5 / documentation + release guard | acceptance matrix, ROADMAP, documentation and independent security pass | prove declared participation vs exclusive window, no public/ADR drift without owner decision, scoped evidence and secret scan. Admission remains a separate gate; no production/merge/release. |

## Отдельный выбор: recovery после reboot

На Noble reboot сохранил Network IDs и Container ID, но изменил два backend Endpoint ID. Schema 2 закономерно отклоняет старый checkpoint до writer. Предлагаю пока сохранять exact proof и fail-closed, явно отметить отсутствие автоматического recovery после такой смены. Не переписывать сохранённые member bytes, не заменять проверку на одно имя или один Network ID. Расширение recovery на плановую перезагрузку требует отдельного дизайна новых witnesses и сохранения истории (same installation/host pin, exact network/container identity, current model/peer consistency, подтверждение прекращения прежнего writer); не считать это уже утверждённым D4. Если это обязательная часть первого support, она остаётся release blocker до решения и V3.

Решение владельца требуется только перед расширением execution/recovery contract. Исследование, проверки текущего behavior и документация могут идти в рамках ранее утверждённого CLI-12; никакой новый support flag не открывается этим предложением.

## D5.1 result and design blocker (2026-12-01)

[Exact startup/OCI review and bounded V3 probe](2026-12-01-cli12-platform-startup-closure.ru.md): all 127 unique layer blobs verified; 601/601 selected source/OCI files match for each release. Same s6 startup chain, but native startup includes detached Redis/SSH/Docker work, and health is not closure. Both actual images mask a failing test PHP child (37) behind foreground (0); 4.7.10 read-only migration inventory 531/531 pending=0 is independently true but insufficient. D5.1 research complete at stated level; no actual failed migration replay. A target runner or task broker alone does not resolve daemon/queue closure. D5.2 must design both scoped role execution and verifiable finite startup-owned work graph. Prefer an upstream verified completion interface or separately approved exact-version adapter; no change to startup code, queue policy, or state format without owner decision. Retain unknown/active and keep admission closed until both pieces pass. Reboot recovery restriction unchanged.


## D5.2 design packet (2026-12-01)

[Proposed scoped platform executor and startup receipt contract](2026-12-01-cli12-platform-executor-design.ru.md) chooses target-side local Ansible runner over task broker for owner review. Independent synthetic runner V3 on both LTS (Ansible Core 2.21.3, Python 3.14/3.12, offline package, module/script scope, synthetic controller barrier and localhost locality); exact current guard V2 confirms unknown released v1 scope advances without scoped proof, unknown v2 fails closed. Common typed private reservation v2 and strict predecessor validation proposed, not implemented. 19/19 finite graph model tests pass V2. D5.3A fence/runner/entry integration and D5.3B native receipt adapter separated; product runtime profile change requires explicit decision. Stock startup closure remains unresolved; owner review required before new execution/state boundary. No admission or recovery relaxation.
