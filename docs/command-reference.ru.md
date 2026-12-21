# Справочник команд

В v0.5.0 на VPS с Ubuntu 24.04 amd64 и завершённым мастером выполните `sudo bin/solo-vps update --channel stable --plan`. Для отчёта без изменений добавьте `--json`. Применение требует подтверждения. Если план прерван, сначала [проверьте этап и условия восстановления](operations/updates.md). Для продолжения замените `--plan` на `--resume PLAN_ID`, для отмены до начала переключения используйте `--cancel-plan PLAN_ID`.

**Совместимость утилиты.** В v0.3.0 канала Stable ещё нет. Для эксперимента используйте проверенную полную копию исходников v0.5.0. Если старый установщик скачает v0.5.0 и команда вернёт `INCOMPLETE_CONTROLLER`, повторите `install --fetch` обновлённой утилитой с теми же проверенными тегом и коммитом. Она переключится на полный комплект файлов в отдельном каталоге. Сохраните исходную копию мастера.

## Сценарии v0.5.0

После холодного переноса запустите [`recover-management`](move.md#восстановление-управления-после-холодного-переноса) из полной копии исходников root. Начните с `--plan --json`. После проверки примените `--approve-plan PLAN_ID`. Для отката нужен отдельный идентификатор `--rollback ROLLBACK_ID`. В установленный сокращённый CLI эта команда не входит.

Выполняйте команды из проверенных исходников v0.5.0.

| Задача | Первая команда | Результат |
| --- | --- | --- |
| [Внешние копии](backups-restic.md) | `bin/solo-vps backup` | Интерактивный план. Изменения требуют `--run` и подтверждения в терминале. |
| [Переезд](move.md) | `bin/solo-vps move --plan` | Список исправлений или приватный план репетиции. |
| [Диагностика](agents.md) | `bin/solo-vps diagnose` | Причины и следующий шаг. Для короткого ответа агенту укажите `--brief`. |
| [Новые версии](operations/updates.md) | `bin/solo-vps versions --watch` | Одна проверка поставщиков без обращения к серверу. |
| [Подготовка релиза](operations/updates.md) | `bin/solo-vps update --progress --tag "$TAG"` | Состояние копии после прерывания. |

### Обновление утилиты

В проверенных исходниках выполните `bin/solo-vps install --fetch` или используйте совместимую установленную утилиту. Команда находит последний стабильный выпуск и скачивает его во временный каталог. Для выбора версии добавьте `--tag "$CLI_TAG"` и при необходимости `--commit "$COMMIT"`. Без `--fetch` установка выполняется из проверенной копии с этим тегом. Если совместимый CLI отсутствует, команда остановится до переключения. После установки проверьте `~/.local/bin/solo-vps --help`. Регистрация и версия сервера от этого не меняются.

## CLI оператора

В рабочей версии добавьте `--issue` к `setup`, `move`, `next`, `status`, `logs`, `versions` или `update --plan` для [локального черновика в Markdown](agents.md). Включится режим чтения с теми же сетевыми запросами и кодом выхода. Выберите один формат. Совмещать этот параметр с `--json`, созданием описи или подтверждением обновления нельзя.

Для нового VPS [мастер установки](setup.md) запускается из полных исходников v0.5.0 на сервере. Команда `bin/solo-vps setup` интерактивна. Варианты `setup --check` и `setup --json` только проверяют локальные условия и состояние установки. Команда `install` ставит только сам CLI.

Для действующего сервера начните с `bin/solo-vps next` на зарегистрированном Linux-контроллере. Получите одну рекомендацию по текущему состоянию и последнему отчёту. Команда не меняет сервер и не обращается к GitHub. Уточнить детали помогут `status` и `logs`. При коде 2 остановитесь и разберите причину с владельцем.

Версия программы на контроллере и зарегистрированные исходники сервера могут отличаться. В примере ниже контроллер v0.5.0 работает с существующей установкой v0.2.9.

Для чтения без изменений используйте [команды JSON для агентов](agents.md).

Команда [`bin/solo-vps versions`](operations/updates.md) сравнит зарегистрированную установку с опубликованными релизами Solo VPS и Coolify. Команда `versions --from-tag v0.2.7` покажет переходы без обращения к VPS, а `versions --offline` проверит локальную регистрацию без сети. К любому варианту можно добавить `--json`. Команда ничего не подтверждает и не применяет.

Перед сменой сервера один раз запустите [`bin/solo-vps move --init`](move.md) на рабочем компьютере, чтобы создать закрытую опись. Для просмотра выполните `bin/solo-vps move` или `bin/solo-vps move --json`. Оба отчёта работают без сети и регистрации. Параметр `--inventory ФАЙЛ` задаёт другую опись, а `--kit ФАЙЛ` при чтении выбирает конкретный комплект восстановления.

Для установки CLI используйте Git и GitHub CLI. Перед запуском проверьте полный хеш коммита по официальному репозиторию. Укажите в `ACTIVE_SOURCE` путь к действующей чистой копии v0.2.9. Запускайте команды от её владельца.

```bash
(
  set -eu
  umask 077
  CLI_TAG=v0.5.0
  read -r -p 'Absolute path to existing v0.2.9 checkout: ' ACTIVE_SOURCE
  repo=paracosm17/solo-vps
  test "$(gh api "repos/$repo/releases/tags/$CLI_TAG" --jq '.draft == false and .prerelease == false')" = true
  commit=$(gh api "repos/$repo/commits/$CLI_TAG" --jq .sha)
  tmp=$(mktemp -d)
  git clone --quiet --no-checkout --branch "$CLI_TAG" --depth 1 "https://github.com/$repo.git" "$tmp/source"
  test "$(git -C "$tmp/source" rev-parse "refs/tags/$CLI_TAG^{commit}")" = "$commit"
  git -C "$tmp/source" checkout --quiet --detach "$commit"
  "$tmp/source/bin/solo-vps" install --tag "$CLI_TAG" --commit "$commit"
  "$HOME/.local/bin/solo-vps" register --source "$ACTIVE_SOURCE" --tag v0.2.9
)
export PATH="$HOME/.local/bin:$PATH"
solo-vps next
solo-vps status
solo-vps logs
solo-vps update --plan
```

При нестандартной установке передайте `--config`, `--inventory`, `--playbook` (программа ansible-playbook) и `--collections` при регистрации либо экспортируйте соответствующие переменные Make. Для отдельной установки задайте `SOLO_VPS_STATE_DIR` и используйте его при последующих вызовах. При конфликте выберите нужные исходники и каталог состояния. Подробности приведены в [схеме состояния](state-layout.md).

CLI принимает статический YAML inventory с одним хостом в `all.hosts`. Значения `ansible_host` и `ansible_user` должны совпадать с хостом и управляемым администратором из конфигурации. Можно указать `ansible_connection: ssh`, `ansible_port` и путь к файлу `ansible_ssh_private_key_file` без подстановок. CLI передаёт Ansible изолированную копию этих настроек. При обычной проверке ключа SSH-хоста псевдонимы разрешает SSH-конфигурация оператора. Для команд чтения CLI использует в привязке псевдоним из inventory, даже если SSH направляет его на другой доверенный хост.

`status` и `logs` работают без GitHub. Статус разделяет зарегистрированную ревизию, метку установки и версию запущенного контейнера. `UNKNOWN` означает, что свежих данных нет, `STALE` — наблюдению более пяти минут, `DRIFT` — версии расходятся. `logs` показывает последний завершённый отчёт Solo VPS с датой. Для планирования нужен доступ к GitHub. `update --plan --tag vX.Y.Z` выбирает конкретный опубликованный релиз. Непроверенный переход, ожидающая операция или расхождение версии прокси блокируют план. Перед планированием изменения версии Coolify укажите `coolify.sentinel_url` в приватной конфигурации. Публичная команда Make для просмотра плана сохраняет прежнее поведение.

При успешной проверке [установленного патча Stable](operations/status-and-logs.md) команда `status --json` возвращает `"channel":"stable"` и код 0. Поля `expected` сохраняют версии Reviewed. В этом случае допустимы известные образы Traefik 3.8.2 и 3.8.3. Планирование Reviewed по-прежнему требует совпадения с манифестом.

`status` возвращает код 2, если версия или digest прокси неизвестны, обязательная проверка недоступна или есть незавершённая операция. Если в плане указан `NO_OP`, подтвердите его командой `solo-vps update --approve-plan <PLAN_ID>` с тем же выбором тега. CLI повторно проверит состояние и сохранит результат для `logs`. В терминале `solo-vps update` предложит ввести показанный ID. Смена активных исходников, обновление платформы и `solo-vps update --resume` остаются в плане разработки.

### Закрепление ключа SSH-хоста

Чтобы привязать наблюдение и подтверждение плана к конкретному ключу, получите файл публичного Ed25519-ключа сервера в формате OpenSSH и сверьте его отпечаток `SHA256:` по независимому доверенному каналу, например через консоль провайдера. На контроллере задайте `ACTIVE_SOURCE` с путём к действующим исходникам v0.2.9, `HOST_KEY_FILE` с путём к файлу публичного ключа и `HOST_KEY_FINGERPRINT` с независимо проверенным отпечатком. Для существующей регистрации используйте прежние исходники и настройки контроллера.

```bash
solo-vps register --source "$ACTIVE_SOURCE" --tag v0.2.9 \
  --host-public-key "$HOST_KEY_FILE" --confirm-host-key "$HOST_KEY_FINGERPRINT"
```

По умолчанию используются адрес и порт из inventory. Если в inventory указан SSH-псевдоним, передайте реальный IP-адрес или DNS-имя через `--connect-host ADDRESS`. Другой порт можно задать через `--connect-port N`. При проверке закреплённого ключа SSH подключается напрямую в обход пользовательской и системной SSH-конфигурации контроллера. Для аутентификации клиента по-прежнему доступны стандартные клиентские ключи OpenSSH, SSH-агент оператора и путь к ключу из inventory.

Запустите `solo-vps status`, чтобы проверить соединение. После закрепления ключа получите новый ID плана, поскольку подтверждение учитывает ключ, адрес и порт. Регистрация принимает повтор с теми же ключом, адресом и портом и отклоняет конфликтующие значения. Первичное закрепление блокируется при незавершённой операции на контроллере. Смена закреплённого ключа остаётся в плане разработки.

## Проверка обновлений

`make updates-check` читает публичные GitHub Releases без установки. `UPDATE_COMPONENT=coolify` или `UPDATE_COMPONENT=solo-vps` ограничивает проверку одним компонентом. `make updates-plan` показывает исходную ревизию и целевой pin Coolify без сети. Подготовка checkout точного тега и обновление платформы выполняются отдельно по [инструкции обновления](upgrades.md).

Solo VPS намеренно показывает небольшой normal lifecycle. Начинайте с него; subsystem targets используйте только для diagnostics, recovery или проверенной advanced operation.

> Выполните `make help` для поддерживаемого operator surface, `make help-ops` для operational commands и `make help-all` только когда нужен полный implementation catalog.

## Обычный lifecycle

| Команда | Меняет state? | Назначение |
| --- | --- | --- |
| `make setup` | workstation/controller | Подготовить prerequisites, persistent state, SSH identity и pinned QA tooling |
| `make apply` | **да — VPS** | Применить/продолжить host baseline, проверить его и переключить inventory на managed admin |
| `make secure` | **да — access-critical** | Активировать SSH hardening после доказательства provider recovery и свежего workstation login |
| `make platform` | **да — VPS** | Установить/проверить pinned Coolify platform |
| `make verify` | нет | Выполнить read-only local/remote verification и показать состояние платформы |

Предполагаемый порядок:

```text
setup -> apply -> secure -> platform -> verify
```

Для первой установки используйте [Быстрый старт](quick-start.md), а не эту reference page.

## Setup и access helpers

### `make paths`

Показывает source checkout и paths постоянного Solo VPS state. Полезно перед сменой checkout или при диагностике активного config/inventory.

### `make controller-check`

Read-only проверка first-run prerequisites контроллера.

### `make ssh-key`

Создаёт или повторно использует default SSH key **контроллера**. Он никогда не заменяет human workstation recovery identity.

### `make init`

Инициализирует persistent config/inventory вне Git checkout без перезаписи существующего operator state.

### `make human-admin-key-file`

Сохраняет **public** key human admin из явно указанного `.pub` file.

### `make human-admin-key-stdin`

Сохраняет **public** key human admin из stdin. Это удобно, когда project/controller работает на VPS, но recovery identity принадлежит workstation:

```bash
SERVER_IP='YOUR_SERVER_IP'
BOOTSTRAP_USER='YOUR_BOOTSTRAP_USER'
cat ~/.ssh/id_ed25519.pub | ssh "${BOOTSTRAP_USER}@${SERVER_IP}" \
  'cd ~/solo-vps && make human-admin-key-stdin'
```

Не передавайте private key.

### `make use-bootstrap` / `make use-admin`

Синхронизируют inventory с bootstrap SSH identity или managed admin identity. Это recovery/diagnostic helpers; normal `make apply` выполняет handoff автоматически.

## Diagnostics и verification

### `make doctor`

Запускает platform-aware diagnostics и remote preflight. Используйте, когда lifecycle command отказывается продолжать или перед рискованным subsystem change.

### `make preflight`

Read-only checks совместимости target и configuration.

### `make verify`

Read-only aggregate verification реализованного baseline.

### `make audit`

Read-only security audit реализованных host controls и exposure.

### `make ops-status`

Bounded fallback-статус host/container.

### `make ops-logs`

Read-only recent logs одного явно выбранного container:

```bash
make ops-logs CONTAINER=<container-name> TAIL=100
```

Для обычной работы с logs используйте Coolify или observability UI; эта команда — diagnostic fallback.

## Подсистемы хоста

Normal install использует `make apply`, `make secure` и `make platform`. Более узкие targets полезны при намеренной работе с одной subsystem:

| Apply target | Read-only verifier |
| --- | --- |
| `make firewall` | `make verify-firewall` |
| `make updates` | `make verify-updates` |
| `make docker` | `make verify-docker` |
| `make ssh-harden` | `make verify-ssh` |
| `make coolify` | `make verify-coolify` |

`make bootstrap` применяет текущий host bootstrap baseline, но **не активирует SSH hardening** и **не устанавливает Coolify**. Это lower-level recovery/engineering surface; first-time users должны предпочитать `make apply`.

## Команды backup

До использования настройте off-site storage и credentials по [руководству restic backup](backups-restic.md).

| Команда | Поведение |
| --- | --- |
| `make backup-readiness` | local/source-policy readiness; без обращения к storage |
| `make backup-tooling` | установить только pinned restic binary |
| `make verify-backup-tooling` | проверить restic tooling |
| `make backup-runtime` | установить root-only runtime + timer units; timer автоматически не включается |
| `make verify-backup-runtime` | проверить runtime files/timer state |
| `make backup-repository-init` | **external write** — инициализировать новый пустой encrypted repository |
| `make backup-repository-adopt` | прочитать/проверить существующий repository до adoption |
| `make backup-status` | read-only repository/freshness summary |
| `make backup-check` | read-only integrity + freshness check |
| `make backup-now` | **external write** — создать один off-site snapshot |
| `make backup` | выполнить настроенный backup и проверить repository/freshness |
| `make backup-restore-test` | восстановить latest matching snapshot во временное test tree |
| `make backup-retention-plan` | read-only retention dry run |
| `make backup-retention-apply` | **destructive external write** — применить reviewed forget/prune policy |

Scheduling включается отдельно:

```bash
make backup-schedule-enable
```

Weekly retention/prune также требует отдельного reviewed path; не включайте destructive maintenance только потому, что snapshots работают.

## Database backup и restore

Coolify владеет PostgreSQL logical backup schedule для Coolify-managed databases. Solo VPS не добавляет второй dump scheduler.

Полезные targets:

```bash
make database-backup-plan
make database-backup-configure
make database-backup-trigger
make database-backup-verify
```

Restore exercise намеренно отделён и destructive для **disposable target database**:

```bash
make database-restore-inspect
make database-restore-exercise
```

Следуйте [руководству PostgreSQL backup и restore](database-backups.md), а не запускайте restore targets по памяти.

## Recovery

### `make recover`

Печатает safety-gated entry point lost-VPS recovery. Сам по себе host не изменяет.

Full-host recovery требует больше, чем restic snapshot: следуйте [Disaster recovery](disaster-recovery.md), включая recovery inputs database экземпляра Coolify и application databases.

## Platform lifecycle и upgrades

### `make update`

Read-only review entry point для source-контракта Solo VPS и lifecycle Docker/Coolify. Команда **не** выполняет `git pull` и не обновляет хост вслепую.

### `make source-update-plan`

Печатает контракт обновления исходников через reviewed tag и новый checkout. Исполняемый пример и границы rollback находятся в [руководстве по обновлению Solo VPS и Coolify](upgrades.md).

### `make platform-lifecycle-plan`

Показывает reviewed Docker/Coolify support window.

### `make coolify-upgrade-preflight`

Read-only preflight для единственного поддерживаемого previous → current Coolify transition.

### `make coolify-upgrade`

**Mutating, confirmation-gated** поддерживаемое обновление Coolify. Требует backup checks и точных acknowledgements.

### `make coolify-upgrade-resume`

Явно продолжает известное interrupted supported upgrade. Это никогда не означает «автоматически downgrade».

Перед любым mutating upgrade target прочитайте [руководство по обновлению](upgrades.md).

## External uptime

Показать provider-neutral monitor policy без создания ресурсов:

```bash
make uptime-plan UPTIME_HEALTH_URL=https://app.example.com/healthz
```

После реального external outage/recovery exercise `make uptime-evidence` записывает sanitized operator-attested summary вне tracked source. См. [External uptime](operations/external-uptime.md).

## Optional retained logs

Если вы намеренно включаете Grafana Cloud retained logs:

```bash
make observability-secrets-init
make observability-secrets-check
make observability-secrets-push
make verify-observability-credentials
make observability-runtime
make verify-observability-runtime
```

Сначала прочитайте [главу 3: история логов](operations/observability.md). Core Quick Start этот module не требует.

## Optional метрики VPS

Если вы включаете профиль Grafana Cloud host metrics из главы 7:

```bash
make metrics-secrets-init
make metrics-secrets-check
make metrics-secrets-push
make verify-metrics-credentials
make metrics-runtime
make verify-metrics-runtime
```

Полный путь с credentials, интерфейсом Grafana и реальной проверкой alert описан в [главе 7: метрики VPS](operations/metrics.md).

## CI/CD transport

Для application path GitHub Actions → Coolify:

```bash
make plan-ci-deploy-transport
make ci-deploy-transport
make verify-ci-deploy-transport
```

Команды устанавливают отдельную forwarding-only deployment identity; они не входят в `make bootstrap`. См. [GitHub Actions + GHCR](ci-ghcr.md).

## Документация

### `make docs`

Создаёт/обновляет isolated documentation environment и запускает локальный preview server Material for MkDocs. Сайт собирается на английском и русском; язык переключается в header.

### `make docs-build`

Собирает обе локали через `mkdocs build --strict`. Используйте перед documentation commit.

См. [Сайт документации](https://github.com/paracosm17/solo-vps/blob/main/docs/documentation-site.md) для ручного setup и публикации GitHub Pages.

## Project validation

Для обычной local source validation:

```bash
make validate
```

Когда установлен pinned QA environment:

```bash
make qa-check
make qa-static
```

Maintainers могут посмотреть полный validator/test catalog:

```bash
make help-dev
make help-all
```

Полный internal target list намеренно не дублируется здесь: `make help-all` остаётся executable source of truth и уменьшает documentation drift.
