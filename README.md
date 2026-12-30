<h1 align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/solo-vps-banner.svg" width="100%" alt="Solo VPS · Ubuntu и Coolify"></a>
</h1>

<p align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/smisla-mark.svg" width="22" height="22" align="top" alt="">&nbsp;<strong>смысла.нет</strong></a><br>
  <strong>Русский</strong> &nbsp;·&nbsp; <a href="README.en.md">English</a> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center"><strong>Настройте сервер Ubuntu и запустите первое приложение в Coolify.</strong></p>

<p align="center">
  <a href="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml"><img src="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml/badge.svg?branch=main" alt="Repository CI"></a>
  <a href="https://docs.solo-vps.smisla.net/ru/"><img src="https://img.shields.io/badge/docs-RU%20%2F%20EN%20%2F%20ZH-3273dc" alt="Документация на русском, английском и китайском"></a>
  <a href="https://docs.solo-vps.smisla.net/ru/quick-start/"><img src="https://img.shields.io/badge/Ubuntu-26.04%20%7C%2024.04%20LTS-E95420?logo=ubuntu&amp;logoColor=white" alt="Ubuntu 26.04 LTS / Ubuntu 24.04 LTS"></a>
  <a href="config/coolify-release.yml"><img src="https://img.shields.io/badge/Coolify-4.7.10-6366f1?logo=docker&amp;logoColor=white" alt="Coolify 4.7.10"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Personal%20%2B%20Apache--2.0-455a64" alt="Лицензия Personal + Apache-2.0"></a>
</p>

<p align="center">
  <a href="https://docs.solo-vps.smisla.net/ru/quick-start/"><strong>🚀&nbsp;Начать&nbsp;установку</strong></a><br>
  <a href="https://docs.solo-vps.smisla.net/ru/">📚&nbsp;Справка</a> ·
  <a href="https://github.com/smisla-net/solo-vps/issues">🐞&nbsp;Нашли&nbsp;ошибку?</a>
</p>

В панели с HTTPS можно запустить готовый сервис, развернуть Docker-образ или подключить сборку из GitHub Actions.

**[Solo VPS v2.2.0](releases/v2.2.0.md)** · [Как обновить клиент при переезде GitHub](docs/command-reference.ru.md#github-owner) · [Графики CPU и RAM](docs/charts.ru.md) · [Как показать агенту роли серверов](docs/orientation.ru.md)

Новая панель хранит 7 дней истории с шагом 10 секунд. Для узла без Docker можно закрепить в Coolify отдельную карточку с защищённой страницей и графиками в Logs. Для копий укажите своё S3-хранилище и проверьте [восстановление](docs/charts.ru.md#restore).

### 🧪 Попробовать без сервера

Откройте каталог проекта в Linux. Для демо нужны системный Python 3.12 или новее и пакет `python3-yaml`. Все данные вымышлены. Ключи и доступ к VPS не нужны.

```bash
bin/solo-vps agent --task worker
bin/solo-vps nodes demo | bin/solo-vps agent --result -
```

**Что покажет демо**

В примере две группы, один контроллер, один рабочий сервер, отдельный вход и ещё одна запланированная машина. Агент видит, что данные учебные, а доступность серверов пока неизвестна.

<p align="center">
  <img src="docs/assets/brand/fleet-ru.svg" width="100%" alt="В Coolify видны primary, apps и future. Вход front учтён только в Solo VPS.">
</p>

После подключения второго рабочего узла в Coolify видны три сервера. Вход по-прежнему отвечает за трафик.

### 🧭 Куда дальше

| Следующая задача | С чего начать |
| --- | --- |
| Разобраться в действующей установке | Скачайте [навык оператора](https://github.com/smisla-net/solo-vps/releases/download/v2.2.0/solo-vps-operator.zip) и [проверьте содержимое](docs/orientation.ru.md). Агенту для разбора достаточно одного разрешённого ответа. Доступ к SSH и Docker ему не нужен. |
| Добавить мощности | Проверьте [реестр](docs/nodes.ru.md), [подготовьте узел](docs/workers.ru.md) и [сравните серверы](docs/advisor.ru.md). |
| Перенести приложение | Сверьте [требования к сервису](docs/portable.ru.md), базу и файлы. Запланируйте перерыв и определите, какой экземпляр может записывать данные. |
| Разрешить обслуживание | [Подготовьте одно изменение](docs/maintenance.ru.md). Если установку исправлений безопасности выполнит агент, [подпишите конкретную операцию](docs/delegation.ru.md). |
| Подготовиться к сбою | Выберите [способ восстановления](docs/disaster-recovery.ru.md). После [закрытой репетиции](docs/rebuild.ru.md) новая машина остаётся в изоляции. |

<a id="features"></a>

## Возможности

- **Настроить сервер.** Создайте администратора, проверьте вход по ключу и ограничьте доступ по SSH. Ansible настроит межсетевой экран, обновления безопасности и Docker.
- **Выпустить приложение.** Запустите тесты и соберите образ вне VPS. Управляйте доменами, переменными окружения, базами данных и логами через Coolify.
- **Проверить результат.** Узнайте состояние сервера, сравните версии и прочитайте отчёт о последней операции.
- **Подготовиться к сбою.** Восстановите PostgreSQL в тестовой базе, сверьте загруженные файлы и отрепетируйте переезд, пока исходный сервер доступен.

<a id="how-it-works"></a>

## Как это работает

<p align="center">
  <img src="docs/assets/brand/delivery-flow.svg" width="100%" alt="GitHub Actions собирает образ, GHCR хранит его, Coolify разворачивает на сервере">
</p>

На старте достаточно **одного VPS для приложений**. Solo VPS настраивает сервер, а Coolify запускает приложения. Когда понадобится вторая машина для приложений, [подключите её к той же панели](docs/workers.ru.md). Если вы подключили автоматическую доставку, отправка кода в ветку `main` приложения запустит процесс на схеме. Резервные копии и мониторинг подключаются отдельно. До появления важных данных сохраните ключи восстановления вне VPS и проверьте копии.

<a id="quick-start"></a>

## Быстрый старт

| Что подготовить | Требования |
| --- | --- |
| VPS | Чистая **Ubuntu 26.04 LTS** (рекомендуется) или **Ubuntu 24.04 LTS**. Минимум **2 vCPU, 2 ГиБ памяти и 30 ГиБ свободного места**. Приложениям нужны дополнительные ресурсы |
| Доступ | Вход по SSH под root, консоль восстановления провайдера и входящие порты TCP 22, 80 и 443 |
| Компьютер | Windows PowerShell или Linux/WSL с SSH и SCP |
| Домен | Возможность редактировать записи DNS |

Выберите **один** путь установки. В [v2.2.0](releases/v2.2.0.md) ручная установка и мастер поддерживают оба выпуска Ubuntu.

- **[Настройте VPS и Coolify вручную](https://docs.solo-vps.smisla.net/ru/quick-start/)**, если хотите контролировать каждый шаг. В инструкции указано, когда заполнить конфигурацию и проверить вход администратора.
- **[Запустите мастер](docs/setup.ru.md)**, если удобнее отвечать на вопросы в терминале. Понадобятся два сеанса SSH и доступ к консоли провайдера. Первого владельца зарегистрируйте в браузере.

При ручной установке Make и Ansible работают на VPS. Между этапами меняется учётная запись и выполняются проверки из инструкции.

```text
make setup → make apply → make secure → make platform → make verify
```

**Базовая установка завершена, когда панель Coolify доступна по HTTPS и проверки прошли.** Добавьте сервис в панели или [разверните приложение и подключите CI/CD](https://docs.solo-vps.smisla.net/ru/operations/first-app/) через GitHub Actions и GHCR. Откат версии возвращает образ приложения. Миграции базы и изменения данных останутся в силе.

<a id="maintenance-and-experimental-features"></a>

### Обслуживание и экспериментальные функции

На зарегистрированном контроллере Linux из проверенной копии v2.2.0 запустите `bin/solo-vps next`. Команда проверит текущее состояние и последний отчёт. Если операция прервалась, сохраните журнал и [выясните причину](docs/agents.ru.md) перед повтором.

По умолчанию канал **Reviewed** устанавливает [Coolify 4.7.10](config/coolify-release.yml). Экспериментальные **навык установки и Coolify Stable требуют Ubuntu 24.04 amd64**. Применяйте Stable только на одноразовых серверах. Переход 4.7.10 → 4.7.11 проверяли [на частных виртуальных машинах](reviews/2026-12-17-solo-vps-test-lab.md). Если действующую панель 4.7.11 уже перенесли, проверьте [условия восстановления управления](https://docs.solo-vps.smisla.net/ru/move/#recover-management).

**В разработке.** На [ветке 2.2](docs/setup.ru.md#systems-22) проверили установку агентом, обновления Coolify и восстановление на частных ВМ с Ubuntu 24.04, Ubuntu 26.04 и Debian 13 amd64. Отдельный рабочий узел проверили на обеих версиях Ubuntu. [Результаты и сравнение ресурсов](reviews/v2.2-acceptance.ru.md). Для действующих серверов сохраняйте требования своего выпуска.

Для нового тестового VPS можно [скачать навык v2.2.0](https://github.com/smisla-net/solo-vps/releases/download/v2.2.0/solo-vps-setup.zip), [проверить его и подготовить приватный файл](docs/agents.ru.md). Передайте агенту только путь к файлу. Полную установку с `--apply` и публичным DNS ещё предстоит проверить.

Попробуйте [офлайн-демо](experiments/topology/README.md) на вымышленных данных. Для действующей установки сначала проверьте [условия Mini](https://docs.solo-vps.smisla.net/ru/mini/).

<a id="documentation"></a>

## Документация

| Задача | Инструкция |
| --- | --- |
| Управлять деплоями, переменными и текущими логами | [Ежедневная работа](https://docs.solo-vps.smisla.net/ru/operations/operator-ui/) |
| Выбрать следующие шаги настройки | [После базовой настройки](https://docs.solo-vps.smisla.net/ru/operations/after-basic-setup/) |
| Сделать копию базы или сервера | [PostgreSQL](https://docs.solo-vps.smisla.net/ru/operations/postgresql-backups/) · [Внешние копии](https://docs.solo-vps.smisla.net/ru/operations/offsite-backups/) |
| Проверить, что сохранится при переезде | [Опись для переезда](docs/move.ru.md) (предварительная версия) |
| Проверить существующую инфраструктуру | [Режим наблюдения](docs/existing.ru.md) |
| Сравнить установленные, проверенные и новые версии | [Как догнать пропущенные релизы](docs/operations/updates.ru.md) (CLI v2.2.0) |
| Добавить уведомления, историю логов или метрики | [Uptime](https://docs.solo-vps.smisla.net/ru/operations/external-uptime/) · [Логи](https://docs.solo-vps.smisla.net/ru/operations/observability/) · [Метрики](https://docs.solo-vps.smisla.net/ru/operations/metrics/) |
| Обновить или восстановить установку | [Как обновиться](https://docs.solo-vps.smisla.net/ru/operations/updates/) · [Восстановление VPS](https://docs.solo-vps.smisla.net/ru/disaster-recovery/) |
| Найти нужную команду | [Справочник команд](https://docs.solo-vps.smisla.net/ru/command-reference/) |

Проверки компонентов и границы восстановления описаны в [подробном справочнике обновлений](https://docs.solo-vps.smisla.net/ru/upgrades/).

<a id="repository-map"></a>

## Карта проекта

[`bin/solo-vps`](bin/solo-vps) запускает CLI. В `scripts/` лежит код команд, в `ansible/` — настройки серверов, в `config/` — примеры и проверенные версии. В `docs/` собраны инструкции, в `tests/` — автоматические проверки, в `reviews/` — результаты испытаний по выпускам.

В чистой копии с Make и Python запустите `make validate-readme-contract` для проверки README. Полный порядок проверки кода описан в [руководстве для участников](CONTRIBUTING.md).

<a id="contributing-and-support"></a>

## Участие и поддержка

Сообщения об ошибках, исправления документации и небольшие улучшения приветствуются. Начните с [`CONTRIBUTING.md`](CONTRIBUTING.md). Об уязвимостях сообщайте приватно по инструкции в [`SECURITY.md`](SECURITY.md).

[Как собрать документацию локально](docs/documentation-site.ru.md).

<details>
<summary>🛠️ Устройство проекта и разработка</summary>

- [Архитектура](docs/architecture.ru.md) и [границы проекта](PROJECT_PASSPORT.md).
- [План развития и результаты проверок](ROADMAP.md).
- [История изменений](CHANGELOG.md) и [порядок выпуска](docs/release-process.md).
- [Правила работы с документацией](.github/DOCUMENTATION.md).

</details>

<a id="license"></a>

## Лицензия

Можно устанавливать Solo VPS на свои серверы и дорабатывать для личных некоммерческих задач. Сохраняйте авторство и отмечайте изменения. Для распространения новых доработок автора, работы с клиентами и использования в бизнесе нужно отдельное письменное разрешение. [Личная лицензия](LICENSE) касается только новых авторских материалов после `946328835a`. Прежние права по [Apache-2.0](LICENSES/Apache-2.0.txt) сохраняются. [Подробнее](docs/license-choice.ru.md).
