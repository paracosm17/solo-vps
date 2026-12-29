# 7. Следите за CPU, памятью и диском в Grafana

По метрикам видно, как со временем менялись нагрузка на процессор, доступная память и свободное место на диске VPS.

Solo VPS запускает отдельный процесс Grafana Alloy, который собирает показатели Linux и отправляет их в Grafana Cloud. Сбор журналов из главы 3 продолжает работать отдельно.

После главы вы должны уметь:

- найти метрики процессора, памяти и диска в **Grafana → Drilldown → Metrics**;
- рассчитать доли занятых ресурсов в **Explore**;
- получить тестовое письмо от Grafana;
- проверить срабатывание правила для диска, получить письмо и вернуть рабочий порог.

Если нужны только CPU и RAM, начните со [встроенной истории Coolify](../charts.md). Интеграция с Grafana в этой главе подключается отдельно.

## Перед началом

Нужны:

- работающий VPS после глав 1–2;
- одна версия Solo VPS на рабочей станции и на VPS;
- аккаунт Grafana Cloud. Если вы проходили главу 3, используйте **тот же стек**;
- рабочий SSH-доступ под настроенным `admin.user` на VPS.

Для метрик используется тот же закреплённый исполняемый файл Alloy и отдельная служба `solo-vps-metrics.service`. Он читает показатели хоста и использует собственную конфигурацию. Журналы приложений обслуживает `solo-vps-alloy.service`.

## 1. Получите три значения Grafana Cloud Metrics

**В браузере:** откройте [Grafana Cloud Portal](https://grafana.com/), выберите свой стек и найдите карточку **Prometheus**. Нажмите **Details**.

Сохраните в менеджере паролей:

1. **Remote Write Endpoint** — HTTPS-адрес, который заканчивается на `/api/prom/push`;
2. **User** — числовой идентификатор хранилища метрик;
3. отдельный токен политики доступа только с правом **`metrics:write`**.

Откройте **Cloud access policies**, создайте политику `solo-vps-metrics` для выбранного стека, добавьте право `metrics:write` и создайте токен. Сохраните значение в менеджере паролей.

[Официальная документация Grafana Cloud Metrics](https://grafana.com/docs/grafana-cloud/observe-and-act/send-data/metrics/metrics-prometheus/query-http-api/) описывает тот же набор: Remote Write Endpoint и User берутся из **Prometheus → Details**, а токен используется как пароль базовой HTTP-аутентификации.

## 2. Подготовьте локальное шифрование, если ещё не делали этого

Если главы 3 или 6 уже пройдены на этом компьютере и `test-age-key` проходит, существующий age-ключ **не пересоздавайте**.

### Windows PowerShell

**На компьютере, в каталоге Solo VPS:**

```powershell
Get-ChildItem .\scripts\windows\*.ps1 | Unblock-File
.\scripts\windows\install-secrets-tools.ps1
.\scripts\windows\new-age-key.ps1
.\scripts\windows\init-sops-policy.ps1
.\scripts\windows\test-age-key.ps1
```

При повторном запуске рабочий ключ и политика сохраняются. Ожидайте:

```text
PASS Solo VPS production age key SOPS roundtrip
```

Если `init-sops-policy.ps1` сообщает о несовпадении получателя, восстановите ключ age для ранее зашифрованных файлов или выполните [процедуру восстановления политики](../secrets-sops-age.md).

### Компьютер с Linux

**На компьютере, в каталоге Solo VPS:**

```bash
make secrets-tools
solo_age_keygen="$(python3 scripts/secrets_toolchain.py paths | sed -n 's/^age-keygen=//p')"
mkdir -p ~/.config/solo-vps
chmod 700 ~/.config/solo-vps
if [ ! -e ~/.config/solo-vps/age-key.txt ]; then
    "$solo_age_keygen" -o ~/.config/solo-vps/age-key.txt
fi
chmod 600 ~/.config/solo-vps/age-key.txt
make init-sops-policy SOPS_AGE_RECIPIENT="$("$solo_age_keygen" -y ~/.config/solo-vps/age-key.txt)"
```

Приватный age-ключ остаётся только на вашем компьютере и в вашей отдельной резервной копии. На VPS его не копируем.

## 3. Зашифруйте Metrics credentials и передайте их на VPS

### Windows PowerShell

**На компьютере, в каталоге Solo VPS:**

```powershell
$ServerIp = Read-Host 'Адрес VPS'
$AdminUser = Read-Host 'Имя настроенного администратора'
.\scripts\windows\init-metrics-secrets.ps1
.\scripts\windows\test-metrics-secrets.ps1
.\scripts\windows\push-metrics-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

Первая команда запросит:

```text
Grafana Cloud Prometheus remote write URL
Grafana Cloud Metrics user ID
Grafana Cloud access-policy token (metrics:write)
```

Токен при вводе скрыт. Если `metrics.enc.yaml` уже существует и подходит текущему age-ключу, команда проверит и повторно использует его без перезаписи.

**Ожидаемый результат:**

```text
PASS workstation-to-VPS metrics credential delivery
```

На VPS появляется `/etc/solo-vps/metrics/grafana-cloud.json` с владельцем `root:root` и режимом `0600`. Значения в терминал не печатаются.

Если для SSH нужен отдельный ключ, добавьте `-IdentityFile "$env:USERPROFILE\.ssh\your-admin-key"`.

### Компьютер с Linux

**На компьютере, в каталоге Solo VPS:**

```bash
read -r -p 'Адрес VPS: ' SERVER_IP
read -r -p 'Имя настроенного администратора: ' ADMIN_USER
make metrics-secrets-init
make metrics-secrets-check
make metrics-secrets-push METRICS_VPS_HOST="$SERVER_IP" METRICS_VPS_USER="$ADMIN_USER"
```

Если нужен конкретный ключ SSH, добавьте к команде отправки `METRICS_SSH_IDENTITY_FILE="$HOME/.ssh/your-admin-key"`. Если исходники на VPS находятся в другом каталоге, укажите `METRICS_REMOTE_PROJECT` в Linux или `-RemoteProject` в Windows. Сообщение об успешной доставке одинаково в обеих системах. Путь к зашифрованному файлу в Linux показывает `make paths`.

## 4. Запустите сбор метрик

**Подключитесь к VPS:**

=== "Linux / macOS"

    ```bash
    read -r -p 'Адрес VPS: ' SERVER_IP
    read -r -p 'Имя настроенного администратора: ' ADMIN_USER
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'Адрес VPS'
    $AdminUser = Read-Host 'Имя настроенного администратора'
    ssh "${AdminUser}@${ServerIp}"
    ```

**На VPS:**

```bash
cd ~/solo-vps
make metrics-runtime
```

`make metrics-runtime` проверит закреплённый Alloy, создаст отдельного пользователя `solo-vps-metrics` без прав root, установит конфигурацию и запустит службу с проверкой готовности. В Grafana отправляются сведения о CPU, файловой системе, средней нагрузке, памяти и версии системы.

Ожидайте в конце проверки:

```text
service: running/enabled
collector: prometheus.exporter.unix
remote_write: Grafana Cloud Metrics
```

Проверить службу вручную можно так:

```bash
systemctl status solo-vps-metrics.service --no-pager
```

Входящий публичный порт для метрик не открывается. Локальный HTTP-интерфейс Alloy слушает только `127.0.0.1:12346`.

## 5. Убедитесь, что метрики появились в Grafana

Подождите примерно 1–2 минуты после первого запуска.

**В Grafana:**

1. Откройте **Drilldown → Metrics**.
2. В **Data source** выберите источник Prometheus своего стека.
3. В правом верхнем углу поставьте диапазон хотя бы **Last 15 minutes** или **Last 1 hour**.
4. В поиске метрик введите `node_uname_info`.
5. Если метрика не появилась сразу, нажмите справа сверху кнопку с **круговыми стрелками ↻** рядом с диапазоном времени. Это обычное обновление запроса Grafana; перезапускать Alloy из-за этого не нужно.
6. Затем по очереди найдите:

```text
node_cpu_seconds_total
node_memory_MemAvailable_bytes
node_filesystem_avail_bytes
```

Можно добавить фильтр по метке:

```text
job = integrations/node_exporter
```

После первого запуска на графике может быть одна точка. Подождите несколько минут и снова нажмите **↻ Refresh**.

**Ожидаемый результат:** метрики находятся и показывают свежие точки времени для вашего VPS. Значение метки `instance` должно совпадать с именем хоста, например `prod-001`.

[Metrics Drilldown](https://grafana.com/docs/grafana-cloud/learn-and-build/visualizations/simplified-exploration/metrics/drill-down-metrics/) предназначен именно для такого поиска без PromQL. Если после обновления данных нужной метрики всё ещё нет, проверьте `make verify-metrics-runtime` на VPS.

Сборщик опрашивает хост каждые 60 секунд. Локальная проверка подтверждает состояние службы, а свежая точка в Grafana — доставку. Если в источнике есть данные с нескольких машин, используйте метку `instance` из результата `node_uname_info`, чтобы выбрать этот VPS и ограничить запрос оповещения.

## 6. Посмотрите три полезных процента

Drilldown удобен для поиска метрик. Для вычисляемых процентов используем **Explore**.

**В Grafana:** откройте **Explore**, выберите тот же источник Prometheus и переключите редактор запроса в **Code**. В этой главе `Code` нужен именно здесь, а не в Drilldown.

### Загрузка процессора, %

```promql
100 - (avg by (instance) (rate(node_cpu_seconds_total{job="integrations/node_exporter",mode="idle"}[5m])) * 100)
```

### Использованная память, %

```promql
100 * (1 - node_memory_MemAvailable_bytes{job="integrations/node_exporter"} / node_memory_MemTotal_bytes{job="integrations/node_exporter"})
```

### Использованный корневой диск, %

```promql
100 * (1 - node_filesystem_avail_bytes{job="integrations/node_exporter",mountpoint="/"} / node_filesystem_size_bytes{job="integrations/node_exporter",mountpoint="/"})
```

Выполните запросы по одному, чтобы оценить запас процессорного времени, памяти и свободного места.

!!! note "Как использовать запросы"
    Запросы можно сохранить в собственной панели Grafana. В следующем разделе настроим уведомление о нехватке места на диске.

## 7. Настройте письма от Grafana

Для получателя уведомлений используйте адрес, под которым вы входите в Grafana Cloud. Grafana может отклонить адрес, если он не принадлежит участнику организации.

Если уведомления должны приходить на другой адрес, сначала пригласите его владельца в организацию:

1. откройте **Grafana Cloud Portal** на `grafana.com` в браузере;
2. откройте **Org Settings → Members**;
3. нажмите **Invite New Member**;
4. укажите адрес получателя и роль **Viewer**;
5. примите приглашение из этого почтового ящика;
6. вернитесь в интерфейс своего стека и обновите страницу.

!!! warning "Приглашение даёт доступ к Grafana"
    Приглашайте владельца другого адреса, только если ему нужен доступ к организации. Для проверки можно использовать адрес нынешнего участника.

Теперь в интерфейсе стека откройте **Alerts & IRM → Alerting → Notification configuration → Contact points** и нажмите **Create contact point** / **New contact point**.

Заполните:

```text
Name: solo-vps-email
Integration: Email
Addresses: адрес участника организации Grafana
```

Нажмите **Save contact point**. Затем нажмите **Test** и отправьте тестовое уведомление.

Ожидайте письмо. Отдельный SMTP-сервер на VPS не нужен. **Проверьте папки «Спам» / Junk:** первое письмо от Grafana может попасть туда. Если это произошло, отметьте письмо как «Не спам», чтобы не пропустить уведомление о сбое позже.

Если Grafana показывает ошибку примерно такого вида:

```text
Failed to save the contact point
Invalid receiver: invalid email ... addresses ... are not members of this organization
```

Указанный адрес не принадлежит участнику текущей организации. Введите адрес, с которым вошли в Grafana Cloud, или пригласите нужного пользователя через **Org Settings → Members**.

Оставьте уведомления о восстановлении включёнными, чтобы получить письмо при выходе из состояния `Firing`.

[Управление участниками Grafana Cloud](https://grafana.com/docs/grafana-cloud/platform/security-and-account-management/account-management/cloud-portal/) описывает путь **Org Settings → Members → Invite New Member**.

## 8. Проверьте уведомление о диске временным порогом

На время проверки задайте порог свободного места `< 101%`. Так правило сработает на имеющихся данных, если запрос и проверка условия выполняются.

В этой инструкции используем **обычный упрощённый редактор Grafana**. Переключатель **Advanced options** в секции 2 оставьте **выключенным**. В этом режиме Grafana сравнивает последнее значение запроса с порогом.

### 8.1. Откройте создание правила

Откройте:

**Alerts & IRM → Alerting → Alert rules → New alert rule**.

На странице будут пронумерованные секции `1`–`6`.

В секции **1. Enter alert rule name** укажите:

```text
solo-vps-root-disk-low
```

### 8.2. Вставьте запрос свободного места

В секции **2. Define query and alert condition**:

1. в левом выпадающем списке выберите источник Prometheus вашего стека — тот же `...-prom`, который использовали в Explore;
2. справа над полем запроса нажмите **Code**;
3. вставьте:

```promql
100 * node_filesystem_avail_bytes{job="integrations/node_exporter",mountpoint="/"} / node_filesystem_size_bytes{job="integrations/node_exporter",mountpoint="/"}
```

4. нажмите **Run queries**.

Запрос возвращает **процент свободного места** на корневом диске `/`. Если сейчас свободно 85%, результат будет примерно `85`.

Если результата нет, сначала проверьте этот же PromQL в **Explore**, затем нажмите **Run queries** ещё раз. Сохраняйте правило только после того, как запрос вернёт значение.

### 8.3. Поставьте тестовый порог

Сразу **под запросом** находится маленький блок **Alert condition**. В текущем интерфейсе он выглядит примерно так:

```text
WHEN QUERY   IS ABOVE   0
```

Настройте именно эту строку:

1. `WHEN QUERY` оставьте как есть;
2. нажмите на **IS ABOVE** и выберите **IS BELOW**;
3. число `0` замените на `101`.

Должно получиться:

```text
WHEN QUERY   IS BELOW   101
```

Нажмите **Preview alert rule condition**. Поскольку свободного места всегда меньше 101%, предварительный просмотр должен показать, что условие выполняется.

### 8.4. Выберите папку

В секции **3. Add folder and labels** выберите папку — без него Grafana не сохранит правило.

Если подходящей папки ещё нет:

1. нажмите **New folder**;
2. создайте папку `Solo VPS`;
3. выберите её для правила.

Метки для первого правила необязательны.

### 8.5. Настройте частоту проверки

В секции **4. Set evaluation behavior**:

1. в **Select an evaluation group** выберите существующую группу с интервалом `1m`;
2. если такой группы нет, нажмите **New evaluation group**, назовите её `solo-vps-1m` и задайте **Evaluation interval: 1m**;
3. в **Pending period** нажмите **None**;
4. в **Keep firing for** оставьте **None**.

При следующей проверке правило должно перейти в `Firing`.

### 8.6. Выберите получателя

В секции **5. Configure notifications** найдите **Contact point** и выберите:

```text
solo-vps-email
```

Если `solo-vps-email` отсутствует в списке, не продолжайте: сначала закончите шаг 7 и добейтесь успешного **Test**.

Переключатель **Advanced options** здесь тоже не нужен.

### 8.7. Сохраните и дождитесь Firing

Секция **6. Configure notification message** необязательна. Для понятного письма можно заполнить:

```text
Summary: Solo VPS root disk has low free space
Description: Free space on / crossed the configured threshold.
```

Нажмите **Save** внизу страницы.

Затем:

1. откройте **Alerts & IRM → Alerting → Alert rules**;
2. найдите `solo-vps-root-disk-low`;
3. дождитесь следующей проверки условия — при интервале `1m` обычно достаточно одной-двух минут;
4. убедитесь, что состояние стало **Firing**;
5. дождитесь письма на адрес, указанный в `solo-vps-email`; если его нет во входящих, обязательно проверьте папки **«Спам» / Junk**.

Если состояние не обновляется, нажмите кнопку **↻ Refresh** в интерфейсе Grafana и проверьте правило снова.

!!! warning "101% — только тест"
    Сразу после проверки установите рабочий порог из следующего шага.

### 8.8. Установите рабочий порог

После получения тестового письма откройте это же правило на редактирование.

В секции **2** измените только число в строке **Alert condition**:

```text
WHEN QUERY   IS BELOW   15
```

В секции **4** измените:

```text
Pending period: 5m
Keep firing for: None
```

Сохраните правило.

Если на `/` свободно не менее 15%, после следующей проверки правило должно вернуться в **Normal**. При включённых уведомлениях о восстановлении Grafana отправит письмо. Такое письмо тоже может попасть в **«Спам» / Junk**.

Если на VPS меньше 15% свободного места, правило продолжит срабатывать. Освободите место или увеличьте диск.

**Итоговый смысл правила:** предупредить, если на `/` остаётся меньше 15% свободного места не кратковременно, а минимум пять минут подряд.

## 9. Что смотреть потом

Для обычной проверки:

```bash
cd ~/solo-vps
make verify-metrics-runtime
```

В Grafana начинайте с **Drilldown → Metrics** и проверьте загрузку процессора, память и файловую систему. В Explore переходите только когда нужен вычисляемый запрос или точное сравнение.

Когда приходит уведомление, выбирайте действие по показателю:

- мало места на `/` → найти растущие данные/логи и освободить место или увеличить диск;
- память стабильно близка к пределу → найти потребителя и решить, нужен ли больший VPS;
- CPU долго держится высоким → проверить нагрузку приложения и контейнеры.

Число ответов HTTP `500`, задержки запросов и длину очередей измеряйте средствами самого приложения.

## Если метрик нет

**На VPS:**

```bash
cd ~/solo-vps
make verify-metrics-credentials
make verify-metrics-runtime
sudo journalctl -u solo-vps-metrics.service -n 100 --no-pager
```

Проверьте также, что в Grafana выбран источник **Prometheus**, и диапазон времени включает последние несколько минут.

Если Grafana отвечает `401`/`403`, сверьте числовой идентификатор хранилища метрик, срок действия токена и право `metrics:write` для выбранного стека.

## Замените токен Metrics

Создайте токен с правом `metrics:write` для того же стека. Сформируйте новый зашифрованный файл вне исходников и передайте его явно. В Windows используйте `-OutputPath` при создании и `-EncryptedPath` при проверке и отправке. В Linux задайте один и тот же `METRICS_SECRET_FILE` для `make metrics-secrets-init`, `make metrics-secrets-check` и `make metrics-secrets-push`.

На VPS повторите `make metrics-runtime`. Убедитесь, что в Grafana появилась точка с временем позже замены токена, затем отзовите старый токен. Уже раскрытый токен отзовите сразу.

## Готово

Глава завершена, когда одновременно подтверждены четыре вещи:

1. `make verify-metrics-runtime` проходит без ошибок;
2. метрики процессора, памяти и файловой системы видны в **Drilldown → Metrics**;
3. письмо от точки доставки пришло;
4. `solo-vps-root-disk-low` реально переходил в `Firing`, письмо пришло, после установки рабочего порога `15%` правило вернулось в нормальное состояние.

По графикам можно отслеживать постепенное исчерпание ресурсов, а правило для диска сообщит о достижении порога.
