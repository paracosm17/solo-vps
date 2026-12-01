# CLI-12 · Подтверждение завершения операции прокси

База исходников `500bada6dbd32becd6ab2560aefa923cdda079e8`. Испытания проходили на изолированных VM с Ubuntu 26.04 и cgroup v2. Для проверки резервации использовали базовую ревизию с тестовым адаптером. Для проверки вложенного SSH и Docker использовали снимок рабочего кандидата CLI-12. [Предыдущая проверка долговременной резервации](2026-11-27-cli-proxy-operation-runtime.ru.md) · [Критерии CLI-12](2026-11-27-cli-task-plan.ru.md#step-12).

## Транспорт, systemd и Docker

| Сценарий | Результат |
| --- | --- |
| Обрыв OpenSSH при запуске из `500bada` с тестовым адаптером | После завершения ещё открытого процесса OpenSSH новый сеанс увидел работавшую службу systemd. Раннее освобождение и конкурентный запуск были отклонены. Точный повтор вернул то же поколение. После `terminal/stopped` освобождение изменило запись один раз, повторные освобождение и запуск её сохранили. |
| Нет результата после обрыва OpenSSH | Во втором прогоне с тестовым адаптером служба пережила обрыв, затем наблюдение вернуло `unknown`. Освобождение было отклонено, резервация осталась активной. |
| Обособление вложенной команды SSH | Команда под непривилегированной учётной записью увидела отдельное пространство имён монтирования и другой inode `/usr/bin/docker`. Независимое соединение до и после прогона увидело прежний inode в исходном пространстве имён. Аналогичная проверка на VM с настоящим Docker подтвердила ответ клиента и демона Docker `29.1.3`. |
| Подавленная Docker-ошибка | В пробе настоящая команда SSH запустила оболочку с тестовым исполнителем Docker. Первая команда записала `entered` и `succeeded`, вторая вернула ненулевой код. Оболочка подавила этот код и завершилась с кодом 0. В журнале для второй команды осталась запись `entered`, проверка журнала вернула `clean=false`. |

Это V3 для транспорта, резервации с тестовым адаптером, изоляции и обращения к настоящему демону. Подавленную ошибку проверили с тестовым исполнителем Docker. Журнал сохранил признак незавершённой работы при нулевом коде возврата оболочки.

| Исходник, использованный в пробах SSH и Docker | SHA-256 |
| --- | --- |
| `scripts/solo_vps_proxy_batch.py` | `4245220754205b400f0456a8371527502c69e9734d5559887759437a864568c5` |
| `scripts/solo_vps_proxy_docker.py` | `2553bba50139232235c4c35e4469c7db96ff65a2be76b04befa7d96f66f911da` |

## Предварительная проверка на Coolify 4.7.8

На Ubuntu 26.04 запустили официальный образ Coolify 4.7.8 с закреплённым индексом OCI `sha256:4540af5567c38ed133e2d213fc60431b82da861b1c66a5902d83a938800701a4`. Все 32 контрольные суммы исходников в образе совпали с ожидаемыми. PostgreSQL и Redis прошли проверки готовности. Laravel выполнил 319 миграций.

Вызов `qualify` проверил PHP-адаптер в работающем контейнере. Результат был связан с одноразовым идентификатором запроса (`nonce_bound=true`). Проба ограничилась одним SSH-вызовом (`ssh_calls=1`, `batch_calls=0`, `listener_completed=false`). Это V3 для предварительной проверки образа и вложенного SSH из Coolify. SHA-256 испытанного `scripts/solo_vps_proxy_native.php` — `e47e83037a668efd6895c9d2040fbe6738df2e3b9e2c21b37d8e0725b3f6d018`.

## Обрыв SSH перед изменением работающего прокси

Для испытания `upgrade` подготовили исходное состояние с Coolify 4.7.8 и Traefik 3.7.14. После задержки при подготовке через PHP нужную конфигурацию установили напрямую в БД изолированного стенда. Отдельная проверка подтвердила работу прокси и исходный образ Traefik. Допуск открыли в отдельной копии исходников для этого стенда.

В 01:52:15 UTC рабочий процесс OpenSSH на контроллере завершили через `SIGKILL`. В 01:52:23 новый сеанс с проверкой ключа хоста увидел ту же службу и PID исполнителя. Служба использовала `ExitType=cgroup`, код исполнителя оставался в запечатанном `memfd`. Раннее освобождение вернуло `blocked`, конкурентный запуск — `unadmitted`.

В 01:55:03 наблюдение вернуло `terminal/stopped/failed-before-dispatch`. В предварительном `docker exec` с пределом 300 секунд адаптер не получил подтверждения `qualify`. Проверка после остановки показала, что прокси остался работоспособным на исходном образе, файл конфигурации совпал с исходным, журнал Docker был пуст после заголовка, а ожидающая контрольная точка отсутствовала. Резервация оставалась активной до запроса `release`. Первое освобождение вернуло `released/stopped/failed-before-dispatch`, `generation=1`, `changed=1`. Повтор сохранил результат и вернул `changed=0`. Это V3 для работы исполнителя после обрыва SSH и освобождения резервации после отказа перед изменением прокси на стенде с настоящим Coolify.

Прогон также выявил, что Ansible маскировал совпадающие значения запроса и ответа, включая поколение. После исправления приватные параметры передаются ограниченными строками JSON, и `no_log` маскирует их целиком. Регрессионный прогон с настоящим Ansible проверил поколение, контрольную точку и версию в ответе, а новый сеанс на VM вернул числовое `generation: 1`. Прошёл 21 целевой тест.

Для следующей пробы на VM остановили фоновые службы `horizon` и `scheduler-worker`. Coolify сохранил штатную конфигурацию очереди. `qualify` завершился за 38 секунд и отдельно прошёл с ограничениями службы systemd. Второе поколение примерно через минуту вернуло `terminal/stopped/failed-before-dispatch`. Файлы адаптера были подготовлены, манифест выпуска отсутствовал, в журнале Docker остался только заголовок. Диагностика из рабочего каталога `/` воспроизвела `IndexError` при импорте `coolify_release.py` из-за относительного `__file__`. Исполнитель теперь задаёт загружаемым модулям абсолютные виртуальные пути. Те же исходники из пакета исполнителя успешно загрузились из `/`, прошли пять тестов адаптера.

## Обрыв SSH при переходе Traefik 3.7.14 → 3.7.16

В третьем поколении, с исправленным импортом и открытым допуском только в копии для VM, исполнитель создал контрольную точку и запустил изменение прокси через Coolify 4.7.8. В журнале Docker для `image-pull`, `image-save`, `compose-pull`, `container-stop`, `container-remove`, `compose-up` и команды обработчика `error-page-run` записаны пары `entered` и `succeeded`.

В 02:15:01 UTC через `SIGKILL` завершили активный процесс OpenSSH на контроллере. В 02:15:11 новый сеанс увидел тот же PID в той же контрольной группе. После обрыва SSH появилась запись `error-page-run`. Контейнер прокси перешёл на проверенный образ Traefik 3.7.16 с дайджестом `sha256:c8a121e4bb1347e8fd52657fab12f2cb70b68f8a018895e2068f92c9e519b9c2` и статусом `healthy`. На обоих образах запрос к тестовому маршруту с проверкой TLS-сертификата вернул HTTP 200. Контрольная сумма YAML-конфигурации маршрута совпала.

В 02:17:45 исполнитель systemd вышел с кодом 1. В контейнере Coolify после этого оставался активный PHP-процесс операции. К следующей проверке PHP-процесс уже завершился, а событие его запуска выбыло из журнала событий Docker. Причина утраты итогового ответа осталась неизвестной. Запрос `observe` с сохранённой заявкой вернул `unknown/unknown` для поколения 3. `release` вернул `blocked/unknown` и `changed=0`. Стенд сохранили с ожидающей контрольной точкой и активной резервацией. Отдельного снимка VM перед третьим прогоном нет.

Это V3 для фактической замены прокси, ответа по HTTPS и удержания резервации при неопределённом результате. Завершение обработчика, продолжение и откат от контрольной точки остаются открытыми.

## Допуск к изменению

В рабочем кандидате PHP-адаптер проверяет точный образ и исходники Coolify 4.7.8. В отдельном процессе он запускает штатный обработчик `ProxyStatusChanged` через синхронную очередь Laravel. Вложенные команды прокси проходят через SSH с проверкой ключа хоста. Адаптер сверяет завершение обработчика и журнал Docker, прежде чем записать результат операции.

Штатная сборка кандидата с выключенным допуском получила `blocked/unknown` и `changed=0` через приватный Ansible-вход. Открытие допуска требует сквозного прогона Coolify 4.7.8, включая обработчик, вложенный SSH, Docker, продолжение и откат от контрольной точки.


## 30 ноября 2026 · Диагностика транспорта и сравнение 4.7.10

Исходная ревизия проверки — `0b9d769f90191888484500a1f658eb564dbdc9ab`. Пять файлов адаптера (completion, operation, PHP, batch и Docker wrapper) совпадают с `579b282d1427b93673d13faab1e9da626656cf09`. Штатный допуск остаётся закрытым; правила резервации, схема результата, Make и ADR 0007–0009 не изменены.

### CLI-12.D1 · Воспроизведение потери stdout

Цель среза — проверить механизм утраты ответа независимо от состояния прокси. Зависимости: CLI-11, сохранённые материалы CLI-12, официальный образ Coolify и Docker Engine. Исполнитель — инженер CLI, отдельный проход проверки — критик. Затронуты тест адаптера, этот журнал, статус CLI-12 и Roadmap; runtime-код не меняется. Ограничения: отдельный контейнер без сети, доступа к Docker socket или данных Coolify, временный tmpfs, корневая ФС read-only, без capabilities. Риск — принять транспортную пробу за завершение приложения; критерий — независимая привязанная к nonce трасса PHP, Docker и Python-клиента плюс положительный контроль. Исходный диск VM и активная резервация поколения 3 не меняются.

Контрольные суммы сохранённых материалов предыдущей VM совпали с манифестом. Выборки журнала поколения 3 показывают (UTC, не время начала каждого вызова): checkpoint записан в 02:12:05, подтверждение `compose-up` наблюдалось в 02:14:42, `error-page-run` вошёл в журнал к 02:16:24 и завершился к 02:17:31. В 02:17:45 worker завершился с кодом 1, а PHP ещё выполнялся. В исходнике `_docker` использует `subprocess.run(timeout=300)` и не получает результат после `TimeoutExpired`; stderr подавляется. Штатный SSH timeout Coolify по умолчанию составляет 3600 секунд, а systemd ограничивает всю попытку 30 минутами. Эти пределы не доказывают момент истечения конкретного вызова.

В контролируемом эксперименте каждый синтетический вызов `docker exec -i ... php -d opcache.enable_cli=0 -r ...` получил отдельный случайный nonce через stdin. PHP отметил вход в tmpfs, подождал три секунды, отметил попытку вывода, записал 55 байт nonce-связанного результата в stdout и отметил число записанных байт. Python использовал предел одну секунду, затем повторил независимую пробу с пределом десять секунд. Docker events фиксировали точный exec ID, start/die и exit code; события сопоставлены с вызовами по времени, а отметки PHP — по nonce. Вызов с тайм-аутом не повторялся.

| Образ и среда | UTC, начало / timeout / запись stdout | Результат |
| --- | --- | --- |
| 4.7.8, Ubuntu 26.04, Docker 29.10.1, отдельный контейнер на тестовом VPS | 07:35:23.010 / 07:35:24.014 / 07:35:26 | `TimeoutExpired` через 1.004 с, 0 байт у клиента; PHP продолжился, записал 55 байт, exec exit=0. Независимый контроль: 3.127 с, совпавший nonce, exit=0. |
| 4.7.10, Ubuntu 26.04, Docker 29.10.0, отдельный контейнер на workstation | 07:35:09.595 / 07:35:10.599 / 07:35:12 | `TimeoutExpired` через 1.004 с, 0 байт у клиента; PHP продолжился, записал 55 байт, exec exit=0. Независимый контроль: 3.105 с, совпавший nonce, exit=0. |

Это V3 только для механизма транспорта на обоих точных образах. Обработчик Laravel, вложенный SSH, изменение прокси и резервирование в новой пробе не запускались; она не доказывает причину отказа поколения 3. Новая резервация/checkpoint не создавались, исходное поколение 3 остаётся активным с неизвестным результатом и pending checkpoint. Отдельные пробные контейнеры удалены. Локальная проверка `test_native_restart_timeout_is_unknown_even_with_clean_docker_ledger` фиксирует, что после отправки restart тайм-аут не даёт receipt даже при чистом журнале Docker, и вызов не повторяется.

Локальные контрольные суммы диагностической программы, журналов 4.7.8/4.7.10 и снимка контрольных сумм OCI соответственно: `c83eabb9dd29546dc93f320841692fbfc73ab614eeae361665ba7bb844b7b3e4`, `f4075e0a6001357ec6a070761583b33fdf7ed773fb98f9b04f6c09d2a9ac535a`, `d420623d4480a33ae94b44a1c65e48227f04b090ae09ba3ed2bdd293995c7934`, `20893e814f44899f266f9ebafba94677a9bc361b78f83fe85e96a61b67272e3a`. Сырые журналы и локальные пути не публикуются.

### V1 · Официальные исходники и OCI 4.7.10

Официальные Git-теги: [v4.7.8](https://github.com/coollabsio/coolify/tree/c8930de26cd200c5f0e0b14e31d02faa9e1f1155), [v4.7.10](https://github.com/coollabsio/coolify/tree/f55221789d0f39a1157de2e4728b5538cb916d33). Образ Docker Hub 4.7.10 проверен по неизменяемому индексу `sha256:3fa2d560cb41a1761c1dc3ad2ef83f0171993041e3609a9369dda9bc381094f0`, linux/amd64 manifest `sha256:c64da8b748eb98f676631304551748a028d59bd8f6313a7610ab9ba53927a16a`, config `sha256:3d9b2915a6c211473451b87e5ba31b356ce314d2a53bb9ee86b6811394182463`.

В официальном образе 23 закреплённых файла Coolify побайтово соответствуют Git-тегу, девять файлов Laravel — официальному framework commit `935434e4fad6a3aede68920bcc6fdb7f3411f312` из composer.lock (12.74.0, вместо 12.72.0). Девять закреплённых файлов очереди/транзакций совпадают с прежними байтами. Из всех 32 закреплённых файлов изменились три:

| Файл | SHA-256 в 4.7.10 |
| --- | --- |
| `bootstrap/helpers/proxy.php` | `f38ca235c634a78cc5583ec402ebbcf933fa45257766eeb3b17ea1ac53e1275a` |
| `composer.lock` | `08d7cfdedf7687106a1b53a73a32d665ceb44ff79a97641973cecd201b7987fe` |
| `config/constants.php` | `7595f41ce7d986f448919fd05d67bcc6517008f45222aa258b706453d5e31edc` |

Вызов `collectDockerNetworksByServer` теперь использует `Service::proxyNetworks()` вместо `networks()`; новый метод оставляет сеть стека и объявленные внешние сети. Файл `app/Models/Service.php` также совпадает с официальным тегом (SHA-256 `92d00ae0e3c3e71ded5297dab904c83f2e52ea9e8f58abb705bf314e458a5ec3`), его влияние на перечень вложенных Docker-команд и восстановление сетей требуется учесть при переносе. Новый proxy default — `traefik:v3.8`; это не разрешение изменить явно закреплённую цель 3.7.16. На момент сравнения пины адаптера ещё не были перенесены.

### CLI-12.D2 · План диагностического среза

Цель — повторить точный native-переход 3.7.14 → 3.7.16 и доказать, на каком этапе утрачивается receipt. Файлы: отдельная диагностическая копия PHP, completion, batch, Docker wrapper и журнал runtime; зависимости — D1 и новый одноразовый Ubuntu 26.04 с исходным образом 3.7.14. Исполнитель — инженер CLI; повторное чтение диффа — критик. Действующий тестовый VPS уже использует Traefik 3.7.20, а не проверенную начальную версию; его нельзя считать свежим стендом. На момент плана исходный сохранённый VM overlay не запускался, независимый стенд ещё не был подготовлен.

В диагностической копии фиксировать UTC и monotonic timestamps, привязанные к одному ticket/generation и nonce: начало и исход вызова docker exec, переходы PHP, начало/конец каждого синхронного job и ожидаемого listener, вход/исход AuditedSsh и Docker ledger, код завершения PHP и получение/отклонение receipt исполнителем. Не сохранять stdout/stderr, конфигурацию, команды SSH, секреты или исходные ID в публичном отчёте. Диагностические отметки не являются completion receipt и не разрешают release/handoff.

Критерии: полный причинный порядок от dispatch до receipt или точной причины отказа; затем отдельная квалификация текущего 4.7.10 на свежем стенде (upgrade с потерей SSH, ранний/повторный release, гонка Make/Ansible, HTTPS с TLS, checkpoint-interrupted, exact resume без окна, rollback с идентичностью исходного образа, незавершённая очередь и вложенная Docker-ошибка). Истечение срока после dispatch всегда оставляет unknown и резервацию. Если трасса подтвердит несогласованные сроки, сначала оценить ограниченный бюджет вызовов внутри systemd deadline и сохранить fail-closed поведение. Отдельное долговременное подтверждение или новый recovery path требуют согласования проекта и влияния на ADR 0008/0009 до реализации. Нельзя выводить completion из здоровья прокси, cgroup, exit=0 отдельной команды или частичного журнала.

Проверки исходников на Ubuntu 26.04: `ci-fast-source` PASS (включая 267 operator CLI и 53 platform lifecycle теста); `qa-static` PASS (ansible-core 2.21.3, ansible-lint 26.6.0, yamllint 1.38.0, community.general 13.0.1; 202 файла обработано, 0 ошибок и предупреждений lint). PHP-тесты выполнены через изолированный официальный OCI 4.7.10, PHP 8.4.28. Это проверка исходников, а не подтверждение native-перехода.

Ubuntu 24.04: отдельная новая проверка V2 в Noble userspace (OCI Ubuntu 24.04, Python 3.12.3, PyYAML 6.0.1): 67 proxy-тестов, 64 PASS, 3 пропущены. Исходники смонтированы read-only; systemd, Docker socket и рабочий Coolify отсутствовали. Прежнее доказательство setup/preflight также не заменяет сквозную V3 квалификацию native proxy на полноценной Ubuntu 24.04 VPS. CLI-11/12 остаются открытыми; `SUPPORTED=False`, PR draft.


## 30 ноября 2026 · CLI-12.D2: native-переход и recovery на 4.7.10

### Условия и ревизии

Отдельная QEMU/KVM VM x86_64: Ubuntu 26.04.1 LTS, kernel 7.0.0-43-generic, systemd/cgroup v2, Docker Engine 29.10.1, Compose 5.8.1, Coolify 4.7.10, Sentinel 1.1.5. В этих прогонах VM ограничена 4 vCPU и 6 GiB RAM. Coolify установлен штатным Solo VPS; исходный Traefik 3.7.14 подготовлен через native-конфигурацию из закреплённого образа. Sentinel использует локальный HTTPS-маршрут и тестовый CA с проверкой сертификата. Это не внешний ACME или публичное приложение. Прежний VM overlay 4.7.8 с неопределённым поколением 3 не использовался.

Основа 4840e97ab0b5ac69e629b98d22fef45ea405367a. OCI 4.7.10 соответствует идентичностям раздела V1; все 33 source pins совпали в работающем контейнере. Локальные диагностические commits, допущенные только для теста: d0c3143ee887e1aee18f947ff9e7b2ccab6563ae (upgrade/rollback), d266231bfbd7ddb2cefea703bf3e78a69ee773d2 (interruption/resume), bacfe014ac730ea8c7766bdc855d8dfb275f5be8 (NO_OP, rollback и обрыв). Это не опубликованные релизы. Для draft-кода использована отдельная синтетическая запись регистрации; проверены exact commit/tree, manifest, target binding и SSH-пин, но не публичная регистрация stable tag.

### Положительные сценарии (V3, диагностическая копия)

| Поколение новой VM | Сценарий | Результат |
| --- | --- | --- |
| 1 | Make upgrade 3.7.14 → 3.7.16 | complete, release-verified, checkpoint, чистый Docker ledger |
| 2 | Rollback к checkpoint 1 | complete, 3.7.14, release-verified |
| 3 | Известное прерывание после native save | checkpoint-interrupted, terminal, checkpoint сохранён |
| 4 | Resume checkpoint 3 | complete, 3.7.16, linked handoff к следующему поколению, pending отсутствует, release-verified |
| 5 | Upgrade уже установленной цели | complete, changed=false, release-verified |
| 6 | Rollback к checkpoint 4 | complete, фактический Docker image ID равен old_id из checkpoint, HTTPS OK |
| 7 | Upgrade с SIGKILL OpenSSH, ранним release и конкурирующим прямым Ansible | тот же исполнитель, ранний release blocked, конкурент отклонён, exact retry complete, release-verified |

Поколение 7: в 11:12:39 UTC контроллер увидел работавший unit; в 11:12:41 завершён SIGKILL именно OpenSSH-потомок Make, PID/cgroup/InvocationID исполнителя прежние. Конкурирующий прямой playbook с отдельным controller state той же установки вернул код 2 без создания нового ticket. Ранний release: blocked/running. Make после обрыва вернул 2, exact observe увидел running; в 11:13:27 observe=terminal/stopped/complete. Повтор Make в 11:13:29 подтвердил то же поколение. Повторный release в 11:13:30 сохранил байты резервации. HTTPS с проверкой тестового CA — OK. Coolify/Sentinel оставались healthy, Sentinel доставлял данные; сохранены сеть coolify и публикации 80/443. Непрерывная доступность во время рестарта и дополнительные сервисные/внешние сети не испытаны. Linked handoff подтверждён, отдельная конкурентная проба именно внутри handoff ещё нужна.

Связанная с nonce трасса поколения 7 (UTC; монотонные отметки сохранены локально):

| Этап | Время / результат |
| --- | --- |
| Начало docker exec restart | 11:12:44.864 |
| StartProxy | 11:12:45.123 |
| Laravel listener processing | 11:12:55.396 |
| Laravel listener processed | 11:13:00.777 |
| Queue idle, PHP receipt и stdout | 11:13:00.780, записано 1869 байт, shutdown без fatal |
| Docker exec вернулся исполнителю | 11:13:01.470, exit=0, 1869 байт, 16.606 с |
| Принят receipt | 11:13:01.613, ssh_calls=19, batch_calls=17, listener_completed=true |
| Проверена native configuration, worker complete | 11:13:02.211, verified=true, version=3.7.16 |

Это подтверждение полного пути на текущем OCI, но не причина прежней потери ответа 4.7.8. D1 показывает возможность потери stdout после timeout; естественный отказ native-перехода на 4.7.10 не воспроизведён. Диагностические отметки не заменяют receipt. SHA-256 манифеста 44 журналов — 02b3deeceee8d8c857ca3813a0155e462df80130d2720fae9e445be7b780a4e8; сводной трассы обрыва — 0e8ecf592d36db310084ee49bc87c602804578f4d82311a1b6f6a9acbc02bfc6. Сырые журналы, локальные пути, ключи и ticket IDs не публикуются.

### Отрицательные сценарии

От выключенной положительной VM с released поколением 7 созданы независимые дочерние overlay. В первом локальном fixture commit f5657481fc0b8d8c6587d6720678c4f324a54793 после регистрации ожидаемого Laravel JobProcessing искусственно выброшено исключение до выполнения handler. Rollback поколения 8 этого снимка завершил worker с кодом 1. Listener started, listener completed отсутствует, receipt отсутствует, observe=unknown/unknown, release=blocked; байты активной резервации неизменны. Снимок остановлен и сохранён. Это V3 целенаправленного срыва queue listener, не естественный отказ. SHA-256 манифеста этой пробы — 3a48c794817c5d881c1345731fed2b48a39f8396bc9620da8ee8823429bdd1eb.


Во втором независимом overlay использован локальный fixture commit 6cc5300a58c61fe9ab9eff552f8b96ef1dd7bb55. Первая загрузка остановилась до dispatch: HTTPS уже отвечал, но proxy health ещё не был healthy. Readiness исправлен, затем подтверждено исходное освобождённое поколение 7. В поколении 8 отдельного снимка при rollback внутри вложенного Docker wrapper после записи entered для compose-up создан локальный конфликт TCP-порта 80; оригинальный Docker Compose argv не изменён. Реальный вызов вернул 1; запись succeeded отсутствовала. В 11:31:26 UTC после остановки worker (exit=1) exact observe=unknown/unknown, release=blocked, completion отсутствует, активная резервация побайтово сохранилась. Это V3 целенаправленной ошибки вложенного Docker, не естественный timeout. Оба снимка остановлены с active/unknown; исходная VM и её checkpoint не изменялись. Содержимое checkpoint в каждом fault overlay после отказа отдельно не перечитывали. Ручного освобождения или продолжения unknown не было. SHA-256 манифеста Docker-пробы — 57921022b25cd047af08eb00ba8d30aaddf3878815cb5376bff9e6d76bc508e2.

### Перенос исходников и границы допуска

В рабочей ветке перенесены только reviewed OCI и PHP-пины к 4.7.10, исключены идентичности 4.7.8, добавлен Service.php. Новый V2 regression проверяет три официальных OCI-представления, отказ старого/чужого image ID, остановленного контейнера и mount, перекрывающего исходники. RED воспроизвёл отказ нового образа и допуск старого; GREEN прошёл. SUPPORTED=False. Диагностические поля, файлы трасс, fault injection и тестовое расширение interrupt не переносятся в штатную схему. ADR, Make и release manifest не изменены. Нужна квалификация exact uninstrumented кандидата; при переносе диагностик требуется отдельно исключить удаление поздней PHP-трассы после timeout. Успех в пределах 300 с не обосновывает повышение timeout или открытие допуска.

Проверки исходников с новыми пинами: ci-fast-source PASS (268 operator CLI: 263 PASS, 5 PHP-тестов пропущены на контроллере без локального PHP; 53 platform lifecycle PASS). Для JS использован уже установленный Node.js 23.11.1 через WSL. qa-static PASS: закреплённые Ansible и QA packages, 202 файла, 0 ошибок и предупреждений. PHP-тесты диагностической копии не заменяют проверку точной штатной ревизии.

На окончание D2 CLI-12 оставалась OPEN: требовались сквозной replay точного кандидата, диагностика естественной потери receipt, сервисные сети, остальные mutation paths и независимая проверка handoff. Ubuntu 24.04 сохраняет прежний V2 для proxy (64 PASS, 3 skipped), без новой V3. Прежнее поколение 3 на 4.7.8 остаётся unknown/active. PR draft; merge/release/production не выполнялись.


## 30 ноября 2026 · CLI-12.D3: точный worker, сети, handoff и прямой Ansible

### Карточка среза и условия

CLI-12.D3 (инженер Ansible/Python, отдельный проход критика): проверить точную рабочую ревизию после D2 и исключить обходы прямого входа. Файлы — action plugin, два evaluation playbook, тесты controller/guard/proxy lifecycle и этот журнал; зависимости — CLI-11, D2, утверждённые ADR 0007–0009. Ограничения: только disposable VM, production и сохранённые unknown reservations не менять, SUPPORTED=False в штатной ветке. Риски: ложное доказательство блокировки при отказе транспорта, потеря сети при native restart, окно между поколениями. Приёмка: nonce-bound terminal outcome, чистый ledger, exact checkpoint и образ при rollback, независимый конкурент реально достигает guard, fail-closed для неописанных сетей; не менять публичную схему и Make. Для прочих lifecycle paths проверяется только начальный interlock, а не полная сериализация.

База 0c79ef7d4cd3d90f3f31d11304c5a9b6ebb444e4, локальная fixture-ревизия 2b218cd7aca63939cc9d1ebe39127f206a693471 отличается ровно SUPPORTED=True. Новый sparse overlay наследует выключенную положительную VM D2 с released поколением 7; прежняя VM 4.7.8 и отрицательные overlay D2 не запускались. Ubuntu 26.04.1 LTS, kernel 7.0.0-43-generic, Docker Engine 29.10.1, Compose 5.8.1, Coolify 4.7.10, 4 vCPU/6 GiB RAM. Повторная загрузка пересоздала Sentinel и удалила временный lab CA. Новый тестовый CA/сертификат подготовлены только на этом overlay; TLS-проверка не отключалась. До восстановления CA попытка прогона остановилась на read-only readiness. Отдельная ошибка подготовки YAML (список networks был смешан с mapping) исправлена до dispatch; не переносилась в продукт.

### Runtime V3 — точный worker

| Поколение D3 | Операция | Итог |
| --- | --- | --- |
| 8 | Make rollback | complete, 3.7.14, старый image ID совпал, 29.039 с |
| 9 | Make upgrade | complete, 3.7.16, 31.865 с |
| 10 | Make rollback | complete, 3.7.14, тот же исходный image ID, 28.713 с |
| 11 | Upgrade с native dynamically attached service networks | failed-before-dispatch, pristine ledger, released, никаких изменений образа/контейнера/сетей/конфигурации/checkpoint set |
| 12 | Контролируемый interrupt после native save, сети объявлены | checkpoint-interrupted, terminal, active, release не изменил резервацию |
| 13 | Exact handoff/resume, конкурент в отдельном процессе | complete, тот же checkpoint, 3.7.16, release-verified |
| 14 | Прямой Ansible rollback после исправления stdin | complete, 3.7.14, исходный image ID, сети и HTTPS сохранены |
| 15 | Make upgrade, SIGKILL OpenSSH, исправленный прямой конкурент | complete, 3.7.16, exact retry, release-verified |

Для 12/13 использован существующий interrupt hook canonical_request/worker напрямую через приватный target API из отдельной тестовой программы, не расширяющей штатный Ansible request или CLI ticket. Сверены SHA-256 11 исходных members архива worker, включая manifest, bridge, Docker wrapper и модули guard/probe/operation/completion. Это доказывает точный target-side handoff; сквозной тест контроллерского recovery с искусственным interrupt выполнен ранее на диагностической копии D2. Не утверждается, что произвольный внешний SIGKILL worker становится известным checkpoint-interrupted: без receipt исход остаётся unknown.

При handoff 13 в отдельном процессе выполнено 492 чтения reservation.json: наблюдались только active/12 и active/13, ноль отсутствующих, released или невалидных записей. Конкурент той же установки: prepare blocked 24 раза, submit blocked 7 и unadmitted 17 раз, release старого ticket 5 раз checkpoint-interrupted и 19 раз blocked. Чужой scope не создан. Запись successor в handoff intent совпала, pending удалён штатно, checkpoint complete, оба ledger чисты. Наблюдения дополняют атомарную замену под flock, но не доказывают отсутствие любой теоретической гонки при всех отказах.

### Сети: найденная граница допуска

В disposable Coolify создан настоящий Service model с Docker Compose: сеть стека, именованная external network и объявленная внутренняя сеть. Работал отдельный tiny HTTP backend на stack/external networks, HTTPS с проверенным CA. Service::proxyNetworks() и collectDockerNetworksByServer() вернули ожидаемые stack/external имена, без raw internal key; реальные Docker networks подключились native StartProxy. При этом сохранённый proxy Compose объявлял одну сеть, а Traefik имел три. inspect_plan закономерно отказал на attached - declared. Штатный preflight и guarded Make вернули 2; поколение 11 failed-before-dispatch/released, ledger только header, proxy image/container/network map/compose digest/checkpoint set не изменились; приложение продолжило отвечать по HTTPS. Это V3 ограничения: типичная native dynamic attachment может быть безопасной в upstream, но текущая проверка Solo VPS не умеет доказать её сохранность.

Для отдельной положительной пробы явно объявлены те же три сети в native Compose через SaveProxyConfiguration, без изменения образа. Handoff 12→13 и rollback 14 сохранили network IDs и исходный backend; после upgrade 15 подтверждены три сети и HTTPS приложения. Во время handoff из 60 HTTPS-проб 54 успешны и 6 неуспешны; после завершения маршрут восстановился, Coolify и Sentinel не пересозданы. verify-coolify после поколения 15: ok=57 changed=0 failed=0. Это не zero-downtime, V4 или V5.

**Не расширять допуск без решения владельца.** Предлагаемый отдельный срез D4: доказать происхождение динамически подключённых сетей из точных native Service::proxyNetworks()/managed-container discovery; сверять идентичность Docker network до dispatch и после restart, отличать declared, managed dynamic и arbitrary/manual attachment, исключать raw Compose keys и сохранение только по имени. Прежде чем менять checkpoint или receipt, отдельно оценить совместимость ADR 0008/0009 и утвердить допустимые исходные состояния. До этого сохранить fail-closed; лабораторное явное объявление сетей не предлагается как пользовательский обход.

### Исправление прямого Ansible и начальных interlock

При replay на свободной резервации прямой playbook отказал до создания ticket. Диагностика существующего stderr дочернего контроллера и вложенного Ansible показала: Ansible requires blocking IO on stdin/stdout/stderr. Non-blocking file handles detected: <stdin>. Следовательно, общий отказ конкурента в D2 сам по себе не доказывал получение отказа от target guard. Исправлен запуск в solo_vps_proxy_controller action plugin: stdin=DEVNULL, остальные аргументы, окружение, pin и bounded evidence не меняются. Реальный Ansible integration test теперь проверяет blocking EOF stdin; RED — оба inventory aliases отказали, GREEN — тест прошёл. Локальная fixture-ревизия 90222b20de29f34e0821920de7b9a3a310315c78 добавляет только этот action-plugin fix к 2b218cd7; worker bytes те же. Прямой playbook rollback 14 успешно завершился на той же установке.

Повторная гонка поколения 15: 14:04:46 UTC worker running; в 14:04:49 SIGKILL фактического OpenSSH-потомка Make, PID/cgroup/InvocationID не изменились; ранний release blocked/running. Исправленный прямой Ansible с отдельным controller state получил именно отказ admission (код 2, без нового ticket), а не ошибку missing receipt. Make после обрыва вернул 2, локальный ticket сохранён. На ещё активной резервации два evaluation playbook получили точный отказ guard в 14:04:58 и 14:05:09 UTC, changed=0, байты reservation неизменны. Повтор Make в 14:05:14 подтвердил complete на том же ticket; повторный release в 14:05:15 не изменил запись. HTTPS приложения проверен. Итог: released/15, pending отсутствует, все восемь ledger D3 чисты.

| Вход | Фактическая граница CLI-12 после D3 |
| --- | --- |
| Make proxy-upgrade/resume/rollback и прямой proxy-upgrade.yml | точная target reservation только при admission=True; штатно закрыто |
| proxy-upgrade-preflight | общий flock и проверка reservation в целевом модуле, не полная операция upgrade |
| coolify-upgrade / coolify-upgrade-resume | read-only guard pre_task после read-only preflight; не удерживает reservation на протяжении role |
| platform → coolify, coolify-recover → recover-coolify.yml | тот же начальный interlock; требуется исключительное окно до полной интеграции |
| coolify-evaluate-upgrade / coolify-evaluate-resume | добавлен unconditional operation_guard inspect до candidate directories и roles; RED/GREEN, реальный отказ при active/15 |
| apply/bootstrap, SSH/host/Docker baseline, старый checkout, панель Coolify | вне доказанной сквозной сериализации; исключительное окно/отдельная квалификация |

Начальный interlock не устраняет TOCTOU между inspect и последующей mutation role. Нельзя объявить остальные paths сериализованными. Исследование точных owners и положительного завершения миграций/делегированных jobs остаётся частью CLI-11/12.

### Проверки и ограничения

На исходном 0c79ef7 пройдено 268/268 operator CLI с пятью PHP-тестами через настоящий OCI. После исправлений action plugin и evaluation guard: целевые guard/proxy tests 38 PASS, прямой Ansible regression PASS, ci-fast-source PASS (263 PASS/5 skipped PHP в локальном контроллере; 54 platform lifecycle PASS), qa-static PASS: 202 файла, 0 failure/warning, закреплённые зависимости. PHP bridge и его pins в этом срезе не изменялись. Отдельный Node.js 23.11.1 через WSL. Документация/secret scan перед публикацией. Историческая потеря native receipt на 4.7.8 не объяснена; исходная VM и материалы недоступны в этом сеансе, её unknown поколение 3 не изменено. Ubuntu 24.04 — прежний V2, без нового VPS replay. SUPPORTED=False; PR draft, без merge/release/production.

SHA-256 локального манифеста 17 журналов/сводок D3: c1a895966de4c2fd826ca905f8d71e112bebdda00332a8711e709334d71ecd7d. Сырые материалы и приватные идентификаторы не публикуются.


## 2026-12-01 · CLI-12.D4 — сеть, recovery и offline evidence 4.7.8

### Историческое поколение 3 (read-only, сохранённый диск)

Оба контроллера снова доступны. На контроллере с историческим overlay не запускалась VM и не использовалось привилегированное подключение диска: временная sparse raw/partition копия, debugfs в режиме чтения и systemd journalctl. Контрольная сумма исходного QCOW2 до/после совпала (`b1076e9e6e92b9a3f2e96a050f8dac1299e2db94b44161ea5c59b5374881c8c3`), исторический manifest проверен повторно. Временные копии удалены. Извлечён один persistent system journal, отобраны только 51 классифицированное событие за 02:10–02:22:30 UTC 28 ноября. Содержимое сохранённого target record: generation=3, reservation=active, phase=running, completion=null, pending.state=prepared. Journal: main-exited 02:17:45.912462, failed 02:17:45.976742. Docker context-cancelled и broken-pipe регулярно встречаются около :39/:40 каждой минуты, в том числе до выхода worker; нельзя связать их с конкретным nonce/exec. D1 доказал возможность потери stdout при timeout, но ни офлайн журнал, ни старая трасса не устанавливают точную длительность конкретного PHP exec и не доказывают корневую причину. SHA-256 классифицированного журнала `9ac44da9142257dcd51db3a8042507dd9c0550facc532449cd99b01d1dfd7801`; состояния `73fd2f1a34c2e4d77a485b0762a07eb3d61d7c67f8d24777d8c6798f3984aed9`. Не создавать receipt на основе этих наблюдений; сохранённый active/unknown не изменён.

### Узкое исправление существующей защиты (без новой схемы)

Из `inspect_plan` ранее следовало только attached ⊆ top-level Compose networks, а не сети самого сервиса traefik. Кроме того, resume/rollback не сравнивали текущий attachment set с сохранённым checkpoint. RED: top-level unused definition допущен; resume достиг Docker pull, rollback достиг image load при незаписанной сети. GREEN: `declared_proxy_networks()` разрешает только networks, назначенные traefik, включая нормализованное имя external alias; `recovery_networks()` требует непустой уникальный список имён checkpoint, доказуемые назначения в сохранённом Compose и отсутствие лишних текущих attachments. Частично восстановленный/отсутствующий proxy в resume по-прежнему возможен, если ожидаемые имена объявлены. Rollback выполняет read-only Compose config старой конфигурации до image load. Регрессии на malformed/duplicate record и устаревшую запись, не назначенную сервису, также проходят. Нет изменений checkpoint schema, receipt, Make, PHP, OCI pins, `SUPPORTED=False`. Существующий `_known_completion` не допускает failed-before-dispatch receipt для handoff с унаследованным незавершённым checkpoint, поэтому новая pre-mutation проверка не разрешает такой release.

### Runtime V3 на отдельном D4 child overlay

Исходник `032813b`, локальная fixture revision `a280ca1b00c17bcb067edf74ccca7c07d643f515`: только guard fix в coolify_proxy_upgrade.py и fixture-only SUPPORTED=True; worker без трассировки. Ubuntu 26.04.1 x86_64, Docker 29.10.1, Compose 5.8.1, Coolify 4.7.10, 4 vCPU/6 GiB RAM. Дочерний sparse overlay от выключенного D3 с released/15. После загрузки отсутствовали две fixture networks, остановленный backend всё ещё ссылался на прежние IDs, Compose содержал имена. Запуск backend отказал: network not found. Причина удаления не установлена. Только на D4 overlay вручную восстановлены одноразовые networks и backend, прежние имена/другие IDs; reservation/checkpoint 15 не переписывались. Это не доказательство сохранения IDs через reboot. Sentinel был пересоздан ambient работой платформы и утратил установленный в контейнер CA; для этого среза проверялись HTTPS приложения и HTTPS Coolify `/api/health` снаружи по доверенному CA, без отключения TLS. Доставка Sentinel не переквалифицирована. В измеряемом цикле Sentinel healthy, ID не изменился.

Отдельная реальная provenance проба: сеть, подключённая только к старому proxy, отсутствует у других managed peers и в model allNetworks. После временного присоединения к managed fixture backend она обнаруживается standalone label-based discovery, но по-прежнему отсутствует в модели. Затем отключена от backend. Это опровергает достаточность label-only admission. На неприкреплённой одноразовой сети подтверждена смена ID при удалении и создании с тем же именем.

| Поколение | Операция | Результат |
| --- | --- | --- |
| 16 | rollback к checkpoint 15 при новой ручной attachment | failed-before-dispatch, код 2, ledger только header, released; proxy image/container/networks/Compose digest/checkpoint set неизменны, TLS OK |
| 17 | rollback после удаления fixture attachment | complete, 3.7.14, код 0, исходный checkpoint image ID, чистый ledger (14 записей) |
| 18 | upgrade с unused top-level network (но нет назначения traefik) | предварительный preflight код 2; failed-before-dispatch, код 2, ledger header, released; proxy и checkpoint set неизменны, TLS OK |
| 19 | upgrade после восстановления точной исходной native конфигурации | complete, 3.7.16, код 0, чистый ledger (16 записей), released, pending absent, три network IDs сохранены относительно восстановленной D4 baseline, Coolify и backend unchanged, TLS OK |

V3 только для этих upgrade/rollback сценариев; новый отказ resume при лишней сети и compatibility old checkpoint проверены V2, не V3. Последний тест не включает новый dynamic-network admission или доказательство сохранности ID старых schema 1 checkpoint. SHA-256 манифеста семи локальных файлов D4: `dcdb114f035532d97093e9bdba4ac92c59aea8689acdc1bdffe7946a5d80f455`. Сырые материалы не публиковались.

Проверки: focused proxy/adapter 21 PASS до дополнительного теста, validate-platform-lifecycle PASS, 57 platform lifecycle PASS; 268 operator CLI (263 PASS/5 PHP skipped, PHP не менялся), ci-fast-source PASS (Node 23.11.1 через WSL), qa-static PASS, 202 файла без lint errors/warnings. D3 GitHub checks Documentation build + Repository CI fast-source SUCCESS, deploy skipped.

### Решение владельца перед расширением допуска

Составлена отдельная [D4 design proposal](2026-12-01-cli12-dynamic-network-admission-proposal.ru.md), статус PROPOSED, не принятая ADR. Upstream standalone StartProxy использует разные источники для создания и подключения сетей; нужна совместная модельная и фактическая provenance, exact Network IDs в приватном checkpoint и проверка до/после native операции. Предлагаемая schema 2 требует согласования; v1 не мигрируется задним числом. Согласование до изменения private receipt/schema/pins или поддержки динамических attachments. CLI-11/12 OPEN: исторический отказ не атрибутирован, новая D4 qualification не проведена, Ubuntu 24.04 V2, остальные mutation paths имеют лишь начальные interlock. Не заявлять полный support. Production, старые active/unknown snapshots и релизы неизменны.


## 2026-12-01 · CLI-12.D4.1/2 — approved design, V2 network evidence and checkpoint API

Владелец утвердил [D4 design](2026-12-01-cli12-dynamic-network-admission-proposal.ru.md) и private schema 2. До code edits уточнены source/target data shapes, compatibility и критерии D4.1–5. Применены solo-vps-project-engineer/runtime-evidence/project-critic/roadmap; ECC 2.2.3 architecture-decision-records, tdd-workflow, security-review, verification-loop; отдельный проход критика по review-agent без делегирования. RED/GREEN сохранены в последовательности тестов и отчёте, не публиковался намеренно падающий commit. Это срез source behavior, не разрешение SUPPORTED=True.

### D4.1: source proof (V2)

Точный upstream v4.7.10/f55221789d0f3: standalone reconnect сканирует managed peers, тогда как ensure использует model allNetworks. Для service ownership использованы современные coolify.serviceUuid и coolify.service.subUuid плюс Compose project/service; numeric legacy labels не допускают dynamic networks. Дополнительно проверены 11 direct source dependencies (Application, ApplicationPreview, StandaloneDocker, ServiceApplication, ServiceDatabase, BaseModel, ValidationPatterns, ResourceStartActivity, CalculatesExcludedStatus, HasSafeStringAttribute, parsers.php): Git/OCI SHA-256 совпали, суммарно 44 PHP pins.

Реализованы: nonce-bound private network-model (read-only, restart запрещён, ssh_calls=batch_calls=0, отдельный receipt shape только этого mode); фиксированная Docker inventory projection через существующий DockerOutcome, исключающая старый proxy из managed witnesses и не расширяющая shell argv allowlist; чистый classifier D∪M==A, E⊆planned, R/model membership для dynamic, unique Docker IDs и взаимное соответствие endpoints. Начальный scope — local bridge, non-internal, running modern service members, действительный server/destination. Apps/previews, raw internal keys, legacy numeric labels, stopped dynamic peers и неопределённые attachments не допускаются. При отсутствии proxy partial допускается только с сохранённым expected evidence; collector пока отказывает stopped proxy. Новый scope ещё не подключён к guarded mutation.

TDD: classifier absent import RED, GREEN после реализации; model receipt shape / inventory API отсутствовали (RED), GREEN. Критик добавил cross-network Endpoint ID reuse/conflicting owner, обратную согласованность Docker inspect, неполный или лишний planned/ensure set и проверку pristine ledger при отказе read-only inventory. Поведенческий RED на обратном endpoint mismatch, GREEN; одна ошибка тестовой фикстуры (повторная инициализация одного ledger) исправлена без ослабления assertions. Все 52 целевых proxy/adapter/network/ledger tests PASS.

### D4.2: storage API (V2)

В существующем checkpoint добавлен optional schema=2 и member network-evidence.json с SHA-256 в files, canonical map network name→ID/kind/peer container+endpoint+service/member UUID. Member связан с installation_id, host_keys_sha256, exact checkpoint path и release fingerprint. Create O_EXCL, fsync файла и каталога; read ограничен, nofollow/nonblock, root-private directory, regular/single-link/0600 file, duplicate JSON keys запрещены, checksum и binding проверяются. transaction.json читается через проверенный дескриптор; v2 требует exact field set/root-owned 0600, v1 без migration, неизвестная schema отвергается. Legacy writer без network_binding не принимает v2. RED: не существовали create/read API и v2 arguments, GREEN. Negative tests: swapped installation/host fingerprint/path/network set, modified hash/member, duplicate fields, unsafe mode, symlink/hardlink/FIFO, no overwrite, v1 bytes unchanged, unsupported version retained. Binding пока передаётся только unit fixture; вычисление из sealed worker context и проверка pending pointer при dispatch — D4.3, не выполнены в этом срезе. Hashes выявляют повреждение/несовпадение в root-private state; не являются защитой от произвольного root attacker.

### Проверки и остатки

На контроллере с уже доступным exact Coolify OCI выполнены PHP lint и 6/6 PHP bridge tests в isolated read-only network-none контейнерах, плюс реальные Docker Go-format peer/network inspect на одноразовом контейнере с тестовыми labels. Перенос только трёх публичных исходных файлов; SHA-256 архива acbb9d6b46b08bb65cfbe4a31baff33e2e40349d91ed5b905d4e3111e1bc2fcc, проверен до выполнения. Temporary OCI containers и рабочая копия удалены. Первый lint запуск не мог прочитать public source bind mount 0600 (image user != host uid); исправлена только permission fixture 0644. Это не исполнение networkModel() на DB и не V3 lifecycle.

ci-fast-source PASS: 272 operator CLI (266 PASS, 6 PHP skipped на WSL, все 6 отдельно PASS в OCI), platform lifecycle 72 PASS. Первый broad run при umask077 упал в unrelated recovery kit test: mkdir(0755) создал private directory; narrow test при 022 PASS, повтор CI в штатном umask022 PASS. Пустая попытка запуска без login shell не нашла make; использован обычный login PATH. QA static PASS, 0 lint failure/warning. Полный coverage процент не измерялся. Make public commands, public receipt, ADR и release manifest не изменены; в существующий test-platform-lifecycle добавлен новый test module. Source-only D4.1/2, D4.3–5 OPEN. Никакие тестовые VM не запускались, сохранённые active/unknown snapshots не изменялись. Штатный SUPPORTED=False; production/merge/release не выполнялись. Историческая причина 4.7.8 и полная сериализация остальных mutation paths остаются открытыми.

SHA-256 локального QA manifest: 3e95a51105ee731c257168691dd0f81f98a821c1000aba8040f22a6cf9d11e59.


## 2026-12-01 · CLI-12.D4.3 — guarded v2 lifecycle, bounded V3

### Реализация по согласованному плану

База f6ea63b; DESIGN APPROVED D4, без нового ADR или публичного result. Использованы solo-vps project-engineer/project-critic/runtime-evidence/roadmap, TDD и verification-loop ECC; отдельное read-only review. RED/GREEN: sealed resource/binding, запрет create/remove и same-name connect, проверка compose-up, затем v2 upgrade/recovery с pending и before/after drift, и замечания критика. В приватный Ansible bundle включён networks resource; Python module загружается из sealed archive. Binding = installation_id + SHA-256 канонического отсортированного множества локальных SSH public keys с LF. Snapshot использует nonce-bound native network-model до и после read-only Docker inventory, сверяет proxy identity/attachments с предварительным inspect, проверяет model/peer/endpoint/NetworkID. До первого writer существующий scoped docker-wrapper однократно переводится из unarmed в armed с точной map; отдельного persistent network journal не добавлено. Неожиданные network-create/remove, connect к иному ID и исчезновение ожидаемой сети блокируются. Критик воспроизвёл недостаточный допуск sidecar networks и отсутствие повторной проверки перед container remove: добавлены external-only Compose definitions для всех services, sidecar только в доказанном наборе или network_mode:none, prior proxy identity до restart, проверка IDs перед proxy stop/remove/start и compose-up. Unarmed writer и неизвестные сети не допускаются.

Guarded upgrade создаёт schema 2 в существующем checkpoint и exact pending; повторная проверка native configuration и сетевой proof перед save/restart, exact postcheck после health и проверки сохранённой конфигурации до commit complete. Recovery v2 сверяет member hash/binding, original/target configuration digests и pending (только prepared, остальные поля exact), не мигрирует v1. Legacy v1 route остаётся прежним; guarded v1 recovery требует доказуемую текущую declared-only полную сетевую картину, исторические IDs не восстанавливаются задним числом. Stopped proxy остаётся отказом; absent proxy допускается только в v2 resume при exact saved proof, rollback по-прежнему требует существующий proxy. Known interruption повторно проверяет v2 member и exact network proof до receipt. При отсутствии полной closure сохраняется unknown/active; handoff не может освободиться через failed-before-dispatch. Публичные Make команды, release manifest, terminal receipt и схемы reservation/ledger не изменены. Старый public proxy-upgrade-preflight сохраняет declared-only границу; его согласование с будущим dynamic admission — обязательный gate до включения поддержки.

### Runtime V3

Новый sparse child выключенной D3 VM, Ubuntu 26.04.1/Coolify 4.7.10, Docker 29.10.1, Compose 5.8.1, 4 vCPU/6 GiB. Strict loopback SSH pin, cloud instance identity проверена. D3 baseline generation 15 released. Две лабораторные сети отсутствовали после загрузки (как в D4); восстановлены только disposable fixture backend/networks. Backend запущен с реальными modern service UUID/subUUID + Compose project/service labels, сопоставлен с существующей native Service/ServiceApplication моделью, не выдаётся за полноценное развёртывание приложения через панель. Native SaveProxyConfiguration/StartProxy подготовили 3.7.14, в сохранённом Compose прокси только сеть coolify, ещё две подключены native discovery. TLS к приложению проверен с тестовым CA снаружи. Доставка Sentinel не переквалифицирована; тестовый CA внутри контейнера при загрузке мог исчезнуть. Измерения относятся к IDs после явного восстановления fixture, не к сохранению IDs через reboot.

| Поколение | Результат |
| --- | --- |
| 16 | Make upgrade 3.7.14→3.7.16; complete/released, checkpoint schema=2, member digest/binding и 2 service peer witnesses подтверждены, 3 Network IDs/исходный backend/TLS сохранены, 20 ledger entries |
| 17 | На final candidate ручная extra attachment; rollback v2 failed-before-dispatch/released, ledger header only; proxy/config/checkpoint неизменны; удалена только disposable manual attachment |
| 18 | Rollback v2 к checkpoint 16, complete/released, исходный Docker image ID, 18 ledger entries; сети/backend/TLS сохранены |
| 19 | Повторный native upgrade final candidate, complete/released, schema 2, 20 ledger entries |
| 20 | Rollback к checkpoint 19, исходный image ID, complete/released, 18 ledger entries |
| 21 | Existing private controlled interrupt после native save, checkpoint-interrupted/active; exact v2 pending/member, release refused, clean ledger |
| 22 | Exact handoff/resume, complete/released, тот же checkpoint/member bytes, pending absent, repeated release unchanged, 3 Network IDs/backend/Coolify и HTTPS сохранены |

Поколение 16 выполнено на промежуточном lab commit d34a6fae592a3f6a1cdf07d2746d81465f5c1e5e. Поколения 17–22 на local fixture 2ffda19a77af2aafbd1484bfcd31ec951adbf962; точные изменённые файлы final source сравнены с fixture, отличие только SUPPORTED=True. Для 21/22 использован существующий приватный target hook из exact sealed worker предыдущего поколения, проверены SHA-256 12 members archive. Не заявляется public CLI interrupt option. В отдельном процессе sampled reservation 487 раз: только active/21 и active/22, 0 bad samples. Конкурент prepare blocked 23, submit blocked 8/unadmitted 15, старый release blocked 18/checkpoint-interrupted 5; чужой scope не создан. Обе ledger чисты, нет network-create/remove; v2 member побайтово неизменен. После exact resume итоговая reservation released/22. Это bounded V3, не доказательство атомарности действий панели Coolify: исключительное окно обслуживания обязательно, между проверками внешние процессы всё ещё могут менять конфигурацию. Не заявлять бесшовный restart или глобальную сериализацию.

### Verification и оставшиеся задачи

Focused RED/GREEN 64/64 PASS final. ci-fast-source PASS (278 operator CLI: 272 PASS, 6 PHP skipped; PHP unchanged from f6ea63b, 6/6 ранее в exact OCI), 78 platform lifecycle PASS. qa-static PASS (202 files, 0 errors/warnings; локальное информационное предупреждение PATH). Проверки документации и secret scan перед публикацией. GitHub CI f6ea63b был зелёным. D4.3 source wiring и перечисленные runtime paths завершены; D4.4 остаётся OPEN: controlled drift после dispatch, same-name replacement отрицательный v2 recovery, suppressed connect failure, actual lost receipt на новом worker и согласование preflight; D4.5 — exact final qualification, Ubuntu 24.04 V3 и remaining mutation paths. Исторический отказ 4.7.8 не объяснён. SUPPORTED=False, no release/merge/production. Сохранённые старые unknown snapshots не изменялись.

SHA-256 манифеста 12 локальных материалов D4.3: 013e1ec573fa7289cf0694fa170b4186e186405093234812c33825a97710d464. Сырые записи/IDs остаются приватными.


## 2026-12-01 · CLI-12.D4.4 — qualified preflight and controlled failure evidence

Approved D4, base 8725714. Project engineer/critic/runtime evidence/roadmap and ECC TDD/verification/security review applied; no new ADR or public command. Prior GitHub CI and Documentation successful. First source slice: public proxy-upgrade-preflight still used legacy declared-only inspection even with qualified adapter. RED for missing shared dynamic proof, native writers/read-only Docker requests; GREEN for qualified preflight using the exact existing source pins, nonce-bound model, shared classifier, existing target/native locks. Uses temporary private inventory directory/ledger, no launcher or operation ticket, no checkpoint; legacy path unchanged when SUPPORTED=False. It cannot call native save/get/qualify/restart, Docker mutation or arm a writer. Separate critic RED on unsanitized KeyError/TypeError; fixed bounded failure and regression proves no fallback to legacy. Preflight remains observation, not future admission guarantee; helper staging can change local files.

### Bounded V3 on Ubuntu 26.04.1

Two independent sparse children of the stopped D3 fixture (released/15), exact Coolify 4.7.10, Docker 29.10.1, Compose 5.8.1. Both have reconstructed disposable model/backend with modern service labels, native configuration only declares coolify and StartProxy attaches two extra service networks. Reboot fixture network loss is not a product result. External HTTPS verified with lab CA, not public ACME or full Sentinel delivery. Strict SSH pin and instance identity verified. No production or historical 4.7.8 disk mutation.

| Trial | Exact observation |
| --- | --- |
| Qualified public Make preflight | exit 0, upgrade_required=true, reservation/proxy/config/checkpoint set unchanged, temporary inventory removed |
| Upgrade generation 16, fixture 438144345d2dc8fa02f32a0878c520625247d701 | complete/released, 3.7.16, schema 2, two dynamic proofs, 3 exact IDs/backend/HTTPS preserved, 20 clean ledger entries |
| Same-name network recreation, rollback generation 17 | new network ID with same names and reattached proxy/backend, HTTPS OK, old v2 checkpoint refusal failed-before-dispatch/released, pristine ledger, checkpoint and proxy/config unchanged |
| Actual nested connect failure, generation 18 | test-only commit a06e2a8ac5e5c9b69bedf452593468e5647eed88 removes solely the disposable external network after guard validation and entered record; original network-connect argv returns 1. Worker failed exit 1, ledger ends entered without succeeded, receipt absent. Independent exact observe unknown, release blocked, active reservation unchanged |
| Receipt transport timeout, independent generation 16 | fixture f7d3ac15bc1a7c5b6f99080835c7672f8b10b786: only restart docker exec timeout 30 s and PHP delay 45 s after actual listener completed and receipt constructed. Actual worker exits 1, marker confirms listener and receipt bytes, all Docker ledger pairs clean, 3.7.16/3 Network IDs/backend/HTTPS healthy; completion absent, pending schema2 prepared, observe unknown/release blocked/active reservation unchanged |

Faults are intentional disposable fixtures, not source changes or causal proof of historical 4.7.8. Connect controller harness reached its 180s limit; independent exact RPC confirmed stopped worker/unknown, no release. Two failed overlays stopped and retained with their reservations/checkpoints, never reused. Test-only timeouts not in product. The connect fault specifically exercises post-dispatch external network deletion and suppressed native connect failure; arbitrary panel/service-concurrency and all possible timing windows are not qualified by this trial.

### Source verification and remaining gates

94 focused tests PASS; final ci-fast-source 281 operator CLI (275 PASS, 6 PHP skipped here; bridge unchanged, prior exact OCI PASS), 79 platform lifecycle PASS, qa-static PASS 202 files/0 failure/warning. Last change to preflight exception sanitization validated V2; positive live preflight used the earlier source-identical functional path. No new receipt format, state schema or public Make command. Historical missing-receipt cause still unknown, other platform roles still only have initial interlocks. D4.4 bounded V3 for named fault scenarios and preflight; D4.5 requires final exact source replay with admission-only fixture on both LTS, including direct entry and remaining mutation-path qualification. SUPPORTED=False.

SHA-256 private evidence manifests: 70f4f2ecb0b79df7eae1fde00ff82e1b0d55e0db0b428407740e9b7c26f84808 (preflight/connect); 096b6677d3269b43674aff8080d6da2084c81947cad657bf3bbacd4860ea5c2b (receipt). Raw identifiers and logs stay local.


## 2026-12-01 · CLI-12.D4.5 — Noble exact-candidate replay (bounded V3)

Новая независимая QEMU/KVM VM, official Ubuntu 24.04 minimal cloud image, SHA-256 d80fe50055e780901549d0dfab203551d79e31cb0fa9ac2b4d45efa1e8a51052 (сверен с официальным SHA256SUMS по HTTPS); Ubuntu 24.04.5 LTS, kernel 6.8.0-151-generic, Docker 29.10.1, Compose 5.8.1, Coolify 4.7.10 exact pinned amd64 OCI. Отдельные disposable keys, guest instance identity и Ed25519 host key сверены с cloud-init serial fingerprint до SSH мутаций. 4 vCPU/6 GiB, одна запущенная тестовая VM. База e6ea9e4fdcce51b8a4ab33adeef776aa9a9d6ae9, fixture ac8f555ce2506f8515768fcdb7f65d3a3bd52032 отличается ровно SUPPORTED=True. Synthetic lab registration не опубликованный release и не проверка публичной регистрации stable tag.

Штатный make bootstrap завершился ok=134 changed=25 failed=0. Первый make platform установил healthy containers, но правильно отказал на controller management-port check: тестовый QEMU ошибочно пробрасывал 8000. Не ослабляли firewall/verification; выключили VM, исключили hostfwd 8000, восстановили ранее разрешённый временный ACL /dev/kvm после его исчезновения, повторили platform: ok=112 changed=8 failed=0. SSH-hardening и полноценный HTTPS/Sentinel onboarding не выполнялись. Тестовый Service/ServiceApplication с modern UUID labels и двумя dynamic networks подготовлен напрямую в disposable native model; небольшой реальный backend, локальный CA и HTTPS, без утверждения полного панельного deploy или публичного ACME. Native StartProxy подготовил source Traefik 3.7.14, proxy Compose содержит только coolify. Первоначальная ошибка harness parsing known_hosts comments исправлена до записи регистрации и создания service.

| Noble trial | Результат |
| --- | --- |
| Public preflight | PASS на двух dynamic attachments |
| Extra manual proxy-only network | Preflight refused; generation 1 failed-before-dispatch/released, exit 2, pristine ledger; proxy ID unchanged |
| Direct Ansible upgrade, generation 2 | complete/released 3.7.16, schema 2 + member checksum verified, 20 ledger entries |
| Make rollback, generation 3 | complete/released 3.7.14, exact original image ID, 18 ledger entries |
| Make upgrade, generation 4 | complete/released 3.7.16, 20 ledger entries |
| Repeat same Make request | Exact receipt for generation 4; reservation and ledger bytes unchanged. This is not a new NO_OP attempt |
| New admission, generation 5 | Separate temporary lab controller state for the same installation; complete/released 3.7.16 changed=false, 2 ledger entries; temp controller removed |
| Public preflight at target | PASS, no pending checkpoint |

All successful operations preserved 3 network IDs, backend and Coolify container identity, verified TLS endpoint with lab CA. Six PHP source/transport tests executed through exact OCI on Noble: 6/6 PASS, temporary bridge removed. Combined with prior 275 operator CLI pass in e6ea9e4 source CI, all 281 covered across controller/OCI (not one local native run). GitHub fast-source + Documentation success at e6ea9e4. Final reservation released/5, no pending; raw IDs and logs private.

D4.5 bounded V3 extends Ubuntu 24.04 from prior V2 to actual bootstrap/platform + native upgrade/rollback and new NO_OP, including positive direct Ansible and negative public preflight/Make. Not full qualification: v2 interruption/handoff/SSH-loss/fault replay on Noble and exact final 26.04 direct/race paths still require explicit evidence, no full Sentinel or SSH hardening qualification, other mutation roles still lack full-operation reservation and 4.7.8 historical root cause unproven. Do not open SUPPORTED or claim full CLI-12 completion; production, release, merge, earlier unknown overlays untouched.

Noble private evidence manifest SHA-256: 61a95c034d6a22b51f4c7c50fd707bb9238ea79343ea794070c4ddbad9db51fd.


## 2026-12-01 · CLI-12.D4.5 — Noble SSH-loss, checkpoint handoff and reboot refusal (bounded V3)

Срез D4.5 по утверждённому D4: цель — подтвердить живого исполнителя при потере SSH, known interruption, release/handoff/resume и точный rollback на Ubuntu 24.04.5. Исполнитель: инженер runtime; отдельный проход критика по неизменяемости checkpoint, SSH-пину и конкуренции. Зависимости: e6ea9e4 и предыдущий Noble V3. Риск: дрейф Docker endpoint после boot; не переписывать proof/unknown, не ослаблять admission. Изменяются только этот журнал, task plan, D4 proposal status и Roadmap; код, public result, Make, ADR и support flag неизменны.

Новый sparse child выключенного Noble baseline (released/5), Ubuntu 24.04.5, exact Coolify 4.7.10, Docker 29.10.1, Compose 5.8.1, 4 vCPU/6 GiB. База кода e6ea9e4fdcce51b8a4ab33adeef776aa9a9d6ae9, admission-only fixture ac8f555ce2506f8515768fcdb7f65d3a3bd52032; текущий 286a95e меняет только документацию относительно e6ea9e4. Strict loopback SSH pin, hostname и cloud instance identity сверены до мутаций. Original Noble overlay оставлен неизменным. Локальная подготовка сначала отказала из-за созданного Python bytecode и отсутствующего make в non-login PATH; исправлены только лабораторные controller inputs до запуска операции.

| Поколение | Результат |
| --- | --- |
| 6 | После reboot rollback к прежнему checkpoint schema 2: failed-before-dispatch/released, код 2, ledger только header; HTTPS, Network IDs и backend Container ID сохранены, оба динамических backend Endpoint ID отличаются от сохранённых. Это подтверждённый drift и самостоятельная причина отказа по exact proof; не утверждается, что иных предикатов отказа нет. |
| Fixture reset | После release/6 native SaveProxyConfiguration/StartProxy подготовили исходный 3.7.14 на disposable child, не через продуктовый rollback; прежние transaction и network-evidence побайтово неизменны. Network IDs/backend/TLS сохранены. |
| 7 | Private controlled interrupt через существующий target hook, использован worker archive предыдущего поколения: 12 source/resource members сверены SHA-256 с admission-only fixture. При SIGKILL конкретного клиентского OpenSSH (-9) новый pinned SSH обнаружил тот же MainPID и ControlGroup. Ранний release blocked; checkpoint-interrupted/active, schema 2 member hash и exact pending, 4 clean ledger entries, прежний образ и HTTPS. Повторный release refused, запись неизменна. |
| 7 → 8 | Параллельные public Make и direct Ansible в отдельных временных controller directories при active/7 отказали (оба exit 2), pending/reservation неизменны. Exact handoff через приватный Ansible RPC с predecessor и checkpoint: 1 655 target samples (236 active/7, 1 418 active/8, 1 released/8, 0 invalid); не наблюдалось окна освобождения. Resume complete/released, 3.7.16, 18 clean ledger entries, checkpoint member unchanged, transaction complete, pending absent, repeated release unchanged; Network IDs/backend/Coolify и TLS сохранены. |
| 9 | Public Make rollback после resume: complete/released, код 0, 18 clean ledger entries, exact source image ID 3.7.14, network-evidence member unchanged, pending absent, Network IDs/backend/Coolify и HTTPS сохранены. |

Private test hook не является публичной опцией interruption. Сценарий SSH-loss относится к SSH transport submit, а не к аварии самого systemd worker или хоста. Sampling не является математическим доказательством отсутствия каждого возможного race; дополнительно сохранён атомарный handoff и проверена actual competition при активном checkpoint, не одновременный первичный admission на финальном Resolute. Reboot показал ограничение recovery v2: stable network/container IDs не компенсируют новый Endpoint ID. Не менять прежнее evidence и не автоматически допускать новый endpoint по имени. Рассмотрение изменения recovery policy требует отдельного решения владельца; текущий fail-closed guard сохранён.

D4.5 Noble extends bounded V3 to exact known interruption, SSH loss, active Make/direct refusal, handoff/resume, repeated release and exact rollback after resume. Noble fault injection и final 26.04 direct/race replay остаются OPEN; historical 4.7.8 cause unresolved, no full platform serialization, SSH hardening, ACME/Sentinel or panel concurrency qualification. SUPPORTED=False; no production, merge, release, historical unknown overlay mutation. Final child released/9, no pending.

Повторные source checks с pinned controller: test-operator-cli 281 (275 PASS, 6 PHP skipped в WSL; unchanged exact OCI 6/6 выше), validate-platform-lifecycle PASS, test-platform-lifecycle 79/79, documentation governance validate + 8/8 PASS. Код не менялся; broad ci-fast-source/qa-static не повторялись (e6ea9e4 previous results above). VM остановлена штатно, temporary KVM ACL удалён, overlay сохранён.

SHA-256 манифеста 16 локальных материалов: 7fb2d2afb84451cd82f029f0f2a723bd696a3a83e50941e6fcd78cb2cc1dfbf5. Сырые идентификаторы, controller tickets, конфигурации и журналы остаются локальными.


## 2026-12-01 · CLI-12.D4.5 — Noble negative completion evidence (bounded V3)

Карточка D4.5-F: цель — на текущем pinned Coolify подтвердить независимые от здоровья прокси условия closure для очереди и вложенного Docker. Исполнитель — runtime engineer, отдельный read-only critic pass. Зависимости: D4.4 и released/9 Noble child, source e6ea9e4, утверждённый D4. Файлы: test-only bridge либо Docker wrapper в отдельных detached fixtures, этот журнал, task plan, D4 status и Roadmap. Риски: смешивание двух unknown попыток, случайное освобождение, перенос результатов fault source на штатный worker. Ограничения: одна disposable VM одновременно, отдельные sparse children одного выключенного released/9 baseline, никаких изменений parent/old unknown или SUPPORTED=False. Приёмка: реальный запуск native listener/исходной Docker команды, stopped executor, отсутствие receipt, exact observe unknown, два release blocked, active reservation и pending schema 2 unchanged.

На Ubuntu 24.04.5 LTS, Coolify 4.7.10, Docker 29.10.1 / Compose 5.8.1, 4 vCPU/6 GiB, использованы два независимых QEMU/KVM child overlays. Strict loopback SSH host pin, hostname/instance identity, здоровый исходный Traefik 3.7.14, Network IDs/backend/Coolify и HTTPS с лабораторным CA сверены до dispatch в каждом. Рабочий candidate source e6ea9e4, admission-only fixture ac8f555, текущий опубликованный draft HEAD 7b151ad отличается от e6ea9e4 только документацией. Для обеих fault fixtures отдельная синтетическая controller registration с точным commit, без ослабления pin и без новой публичной опции.

| Сценарий / private fixture | Наблюдение |
| --- | --- |
| Queue, 10bccbca7cbdc41da0654e6f311219d8774fe176 (admission fixture + 11 строк только PHP bridge) | Generation 10: 06:10:56 UTC submit, 06:11:23 UTC verified result. В actual JobProcessing ожидаемого listener записан ограниченный marker started=true/completed=false, затем вызван exception. Worker failed exit 1; 16 clean ledger entries; target 3.7.16 и TLS работали, но completion absent. Exact observe unknown, release/repeat blocked, active/10 и prepared pending schema 2 unchanged. Marker доказывает достижение injected expected listener, не причину historical receipt loss. |
| Connect, fe2d94e6c8b0c757d56fa4297816a3f947f128e2 (admission fixture + изменение только Docker wrapper) | Независимое generation 10: 06:19:16 UTC submit, 06:19:42 UTC verified result. После guarded validation/entered удалена только disposable external network; фактическая исходная network-connect argv завершилась 1, сохранён marker original_argv=true. Worker exit 1, 13 ledger entries с unmatched connect, completion absent. Exact observe unknown, оба release blocked, active/10, pending schema 2 prepared и member bytes unchanged. Не утверждается сохранение всех сетей/HTTPS после преднамеренного удаления. |

Это V3 для двух именованных negative closure scenarios, а не uninstrumented fault replay или доказательство historical 4.7.8 cause. Сохранены отдельные active/unknown overlays, не использовать для последующих positive trials. На controller были повторены make test-operator-cli (275 PASS + 6 PHP skipped; exact OCI 6/6 earlier), validate-platform-lifecycle PASS, test-platform-lifecycle 79/79. Runtime-only fixture changes не вошли в product branch; broad source/QA не повторялись (e6ea9e4 results above). Initial KVM permission failure on both new children resolved by temporary user ACL on workstation; no changes to production or test VPS. Final 26.04 direct/race, reboot recovery policy и platform serialization/admission review остаются OPEN. SUPPORTED=False, no merge/release/production.

SHA-256 manifests of five private evidence files each: c50b9cc305c9a2d06f072246f6b683a861ac6328139f43964217f61f07248bf4 (queue), b6a55a0bb8fd8a535dc31878073b05983e481cfcaed790064efa21c529d27b2c (connect). Raw operation tickets, network/container IDs, local paths and logs remain private.

### Separate CLI-12 entrypoint coverage review (V1/V2 source boundary)

The following is an inventory of the platform mutation routes in the approved CLI-12 scope, not a new supported behavior. Source review of Makefile, playbooks, operation_guard role and solo_vps_operation_guard.py at 7b151ad (runtime code identical to e6ea9e4).

| Entry | Actual route | Reservation boundary |
| --- | --- | --- |
| make proxy-upgrade / proxy-upgrade-resume / proxy-upgrade-rollback; direct proxy-upgrade.yml | controller and private proxy-operation.yml when qualified; legacy role while disabled | Qualified candidate holds exact durable reservation, known handoff and bounded completion; shipped flag remains False. Legacy mutation has initial interlock and native lifecycle lock, not durable closure. |
| make proxy-upgrade-preflight; direct proxy-upgrade.yml preflight | solo_vps_proxy_preflight under target/native locks | Read-only runtime proof, helper staging under locks; not a reservation for a later writer. |
| make coolify-upgrade / coolify-upgrade-resume; matching direct playbooks | preflight, operation_guard inspect, upgrade / upgrade-resume role | Initial interlock only; not held across role tasks/migration or postchecks. |
| make platform / coolify; direct coolify.yml | preflight, operation_guard inspect, first/resume install, reconcile-runtime-access/proxy, verify | Initial interlock only; requires exclusive maintenance window, including reconcile of existing proxy. |
| make coolify-recover; direct recover-coolify.yml | preflight, operation_guard inspect, recover role | Initial interlock only; exclusive maintenance window. |
| make coolify-evaluate-upgrade / coolify-evaluate-resume; matching direct playbooks | preflight, inspect, evaluation directories, upgrade/resume, Sentinel check | Initial interlock only, before directory creation. Existing disposable-target constraints unchanged. |
| make recover; coolify-instance-restore-apply | recover prints a runbook; destructive hidden restore uses sudo local restore helper on replacement host | recover is not a writer; replacement restore has separate destructive-target contract, outside this durable reservation; no concurrent platform/proxy mutations. |
| Old checkout, native Coolify panel, manual Docker, host/Docker maintenance | outside participating new protocol | Exclusive maintenance window; no claim of global serialization. |

The inspect task calls the read-only gate and returns; it does not retain a lock across following tasks. Therefore a legacy writer can pass an initially empty gate and overlap later proxy admission (TOCTOU). Existing active-reservation refusal tests are not proof against that reverse ordering. Do not open admission solely on the proxy V3 matrix. Next slice must decide how the already approved target-reservation contract covers multi-task platform writers and prove detached migration closure; no implementation/ADR change in this evidence-only slice.


## 2026-12-01 · CLI-12.D4.5 — exact final Resolute direct/race replay (bounded V3)

Карточка D4.5-R: цель — direct Ansible и Make на неизменённом final worker, SSH-loss, exact release/retry и отрицательные interlock. Runtime engineer, отдельный critic pass. Зависимости: D4.3/4.4, e6ea9e4 и утверждённый D4; файлы: disposable harness, journal, task plan, D4 status, Roadmap. Риски: принять произвольную ошибку Ansible за reservation refusal, смешать preflight и lifetime fence, перенести исторические proof на reboot. Приёмка: проверенный source/OCI, real direct upgrade + exact rollback, actual competitor admission refusal, same PID/cgroup/invocation after SIGKILL SSH, early/repeat release, same saved ticket, exact proof and TLS. Никаких product code changes.

Новый sparse QEMU/KVM child выключенного D3 baseline released/15, Ubuntu 26.04.1 LTS kernel 7.0.0-43-generic, Docker 29.10.1, Compose 5.8.1, 4 vCPU/6 GiB. Coolify 4.7.10 observed image ID sha256:3fa2d560cb41a1761c1dc3ad2ef83f0171993041e3609a9369dda9bc381094f0. Exact source e6ea9e4fdcce51b8a4ab33adeef776aa9a9d6ae9; admission-only fixture ac8f555ce2506f8515768fcdb7f65d3a3bd52032 differs only SUPPORTED=True, product HEAD 1eed8ce contains only docs changes since e6ea9e4. Verified strict loopback SSH pin, instance identity, source 3.7.14, three network attachments, healthy existing Coolify and backend, external TLS with lab CA. Reconstructed disposable backend/service networks on child as in D4.3, no claim of ID preservation across reboot of the parent, full panel deploy or public ACME/Sentinel qualification.

| Generation | Observed result |
| --- | --- |
| 15 | Public qualified preflight PASS; reservation and proxy container unchanged, no pending. |
| 16 | Direct Ansible upgrade complete/released, 3.7.16, changed=true, 20 clean ledger entries, checkpoint schema 2, member checksum and installation/network ID proof verified, backend/Coolify/TLS preserved. |
| 17 | Make rollback complete/released, original 3.7.14 image ID, 18 clean ledger entries; checkpoint proof bytes unchanged, pending absent, HTTPS and network IDs preserved. |
| 18 | Make upgrade and actual competing direct Ansible after worker started. SIGKILL of specific descendant OpenSSH left the same MainPID, ControlGroup and InvocationID. Early release blocked while running. Competitor exit 2 with actual reservation admission refusal (bounded child-controller error recorded by existing test-only harness; no new ticket, not a missing receipt error). Make exit 2 retained exact local ticket and active reservation. New pinned observation verified terminal/stopped/complete. Repeated Make reconciled same ticket: complete/released, target 3.7.16, 20 clean ledger entries, repeated release unchanged, checkpoint schema 2/member digest/Network IDs verified, backend/Coolify and TLS preserved, pending absent. |

While generation 18 was terminal/stopped but reservation still active, direct coolify-upgrade.yml, coolify-upgrade-resume.yml, coolify.yml, recover-coolify.yml, coolify-evaluate-upgrade.yml and coolify-evaluate-resume.yml each refused at the initial operation guard (exit 2, changed=0, reservation unchanged). No reverse-order guarantee: separate V2 temporary-directory model with actual guard inspect and ProxyOperation + FakeProxySystemd observed initial empty gate, still-running simulated legacy writer, subsequent prepare=ready and submit=pending/active. This is local proof of TOCTOU, not a real conflicting platform mutation. See [D5 proposed design and remaining entrypoint work](2026-12-01-cli12-platform-serialization-proposal.ru.md).

Runtime V3 final D4.5 proxy matrix now covers exact source on both LTS for named scenarios; prior fault trials used deliberate separate fixtures, no historical 4.7.8 causal proof. Source focused checks at 1eed8ce: 281 operator CLI (275 PASS, 6 PHP skipped in WSL; unchanged exact OCI 6/6 above), validate-platform-lifecycle PASS, 79 platform lifecycle and 7 operator-surface tests PASS. First broad source run in WSL stopped at missing node after preceding tests; repeated on Linux workstation with pinned QA runtime and Node, ci-fast-source PASS; qa-static PASS (202 files, 0 failure/warning; informational local PATH warning). QA manifest SHA-256 6dc9ade869e29aa13652ec313df3c343cc04c6b558a0a1dac03b57222f3e5098. Final VM released/18, power down observed, overlay retained. Earlier unknown snapshots unmodified. No production, merge, release, or admission change. SUPPORTED=False. D5 platform serialization, reboot policy and final admission review remain open; CLI-11/12 not complete.

SHA-256 manifest of 21 local runtime evidence files: e44a8148a27be59b427e51de6183ce745da7d5493f478b9d43b0ac8be90720f8. Raw paths, identifiers, tickets and logs remain private.


## 2026-12-01 · CLI-12.D5.1 follow-up

[Platform startup completion research](2026-12-01-cli12-platform-startup-closure.ru.md): official 4.7.8/4.7.10 source + exact OCI verified; independent child of final Resolute released/18, read-only migration inventory and isolated foreground failure primitive (PHP exit 37 → wrapper 0 in both images). This is bounded V3 for named probes, not a full guarded platform upgrade or proof of historical 4.7.8 receipt-loss cause. Native startup-owned queued/Docker/SSH work requires separate D5.2 design; SUPPORTED=False, prior unknown overlays unchanged.


## 2026-12-01 · CLI-12.D5.2 design feasibility

[Scoped platform executor proposal](2026-12-01-cli12-platform-executor-design.ru.md): synthetic local Ansible runner on independent Resolute released/18 and Noble released/9 children confirmed offline exact core 2.21.3, module/script cgroup, target-local delegation and a synthetic controller acknowledgement barrier (bounded V3, not product guard). Existing guard/ProxyOperation V2 model shows unknown released schema 1 scope advances without terminal proof; unknown schema 2 remains blocked. Proposed typed private reservation v2, shared strict validation and finite native startup closure provider need owner review. No real platform transition or product code change, SUPPORTED=False.


## 2026-12-01 · D5.3A.1 shared v2 guard

[Typed reservation v2 evidence](2026-12-01-cli12-typed-reservation-v2.ru.md): new bb3fe9d worker, lab-only admission, independent Resolute child released/18 old v1, qualified preflight, g19 v2 NO_OP/retry, g20 independent controller v2 NO_OP, request/predecessor/terminal digests, old reader refuses v2, current reader accepts verified released; HTTPS and IDs preserved. V3 bounded to those paths, no fresh full native mutation or Noble replay at new revision. Platform writer and receipt remain unqualified, SUPPORTED=False.
