# Настройте VPS и Coolify

Этот способ установки позволяет самому выполнить каждый этап. В конце вы войдёте в Coolify по HTTPS и проверите настройку сервера. Если удобнее отвечать на вопросы в терминале, используйте [мастер установки](setup.md). Для всех трёх систем на amd64 также доступен экспериментальный [навык агента](agents.md).

Перед каждым блоком указано, где работать. Команды на компьютере подходят для Windows PowerShell или Linux/WSL. Команды Make и Ansible выполняются на VPS.

Форма **«Ваши значения для команд»** подставляет IP, имя администратора и домены в копируемые команды. Данные хранятся в текущей вкладке до её закрытия. Очистить их можно кнопкой в форме. Оставьте пароли, ключи и токены за пределами формы. При отключённом JavaScript команды запросят значения в терминале.

На новой панели история CPU и RAM включена по умолчанию. [Проверьте графики, подключите датчик и настройте копирование в S3](charts.md).

## Перед началом

- Чистый VPS на amd64 с **Ubuntu 26.04 LTS** (рекомендуется), **Ubuntu 24.04 LTS** или **Debian 13**, не менее **2 vCPU, 2 GiB оперативной памяти и 30 GiB свободного места**. Для будущих приложений и баз данных выделите дополнительное место.
- Доступ по SSH под `root` и доступ к консоли восстановления у провайдера. Разрешите входящий TCP-трафик на портах **22, 80 и 443** в панели провайдера.
- Компьютер с `ssh` и `scp`, доступ к исходникам Solo VPS и к записям DNS вашего домена.

| Значение | Что указать |
| --- | --- |
| `SERVER_IP` | Публичный IPv4 вашего VPS |
| `ADMIN_USER` | Имя нового администратора Linux. В конфигурации это поле `admin.user` |
| `COOLIFY_DOMAIN` | Домен панели Coolify, например `coolify.example.com` |

**Результаты испытаний.** На трёх системах amd64 прошли установка, перезагрузка и восстановление на новой ВМ. На чистом Debian 13 VPS с публичным DNS проверили HTTPS, повторный вход после перезагрузки и повторное применение настроек Coolify без изменений. [Замеры и ограничения](fit.md).

До установки проверьте `systemctl --failed` на VPS. Если есть сбои, оставьте сессию SSH открытой и разберите их в консоли провайдера. [Как поступить при `FAILED_HOST_UNITS`](setup.md#systems-22).

## 1. Подключитесь к чистому серверу

**На компьютере:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'IPv4 VPS'
    ssh "root@$ServerIp"
    ```

=== "Linux"

    ```bash
    printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
    ssh "root@${SERVER_IP}"
    ```

При первом подключении сравните отпечаток SSH-ключа сервера с консолью провайдера, подтвердите подключение и введите выданный провайдером пароль.

Следующие команды выполняйте в открытом сеансе на VPS.

## 2. Установите необходимые пакеты и получите Solo VPS

**На VPS под root:**

```bash
apt-get update && apt-get install -y --no-install-recommends make git nano ca-certificates
```

Первая команда обновляет список пакетов. Вторая устанавливает инструменты для загрузки и настройки проекта.

Для всех трёх систем используйте [Solo VPS v2.2.0](https://github.com/smisla-net/solo-vps/releases/tag/v2.2.0). Выберите Git или ZIP.

=== "Git"

    **На VPS под root:**

    ```bash
    git clone --branch v2.2.0 https://github.com/smisla-net/solo-vps.git solo-vps &&
    cd solo-vps &&
    git rev-parse HEAD
    ```

    Сверьте все 40 символов последней строки с SHA коммита в [описании выпуска](https://github.com/smisla-net/solo-vps/releases/tag/v2.2.0). При несовпадении остановитесь. Сообщение о detached HEAD при выборе тега ожидаемо.

=== "ZIP"

    На рабочем компьютере сохраните [архив исходников v2.2.0](https://github.com/smisla-net/solo-vps/archive/refs/tags/v2.2.0.zip) как `solo-vps.zip`. В нём есть каталог `solo-vps-2.2.0`. Отдельный архив `solo-vps-setup.zip` содержит навык агента, тексты лицензий и ссылку на исходники.

    **На VPS под root:**

    ```bash
    apt-get install -y --no-install-recommends unzip &&
    mkdir -m 700 /root/solo-vps-upload
    ```

    Продолжайте, только если удалось создать новый закрытый каталог. Если он уже существует, остановитесь и проверьте его содержимое. Загрузите архив один раз.

    **На компьютере, в каталоге с архивом:**

    === "Windows PowerShell"

        ```powershell
        $ServerIp = Read-Host 'IPv4 VPS'
        scp solo-vps.zip "root@${ServerIp}:/root/solo-vps-upload/solo-vps.zip"
        ```

    === "Linux"

        ```bash
        printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
        scp solo-vps.zip "root@${SERVER_IP}:/root/solo-vps-upload/solo-vps.zip"
        ```

    **Вернитесь в терминал VPS под root:**

    ```bash
    test ! -e /root/solo-vps && test ! -L /root/solo-vps &&
    test ! -e /root/solo-vps-2.2.0 && test ! -L /root/solo-vps-2.2.0 &&
    unzip -q /root/solo-vps-upload/solo-vps.zip -d /root &&
    mv -T /root/solo-vps-2.2.0 /root/solo-vps &&
    cd /root/solo-vps && ls Makefile scripts ansible &&
    rm -- /root/solo-vps-upload/solo-vps.zip && rmdir /root/solo-vps-upload
    ```

    При любой ошибке остановитесь. Проверьте, что вы в `/root/solo-vps` и видите `Makefile`, `scripts` и `ansible`.

## 3. Подготовьте проект и заполните конфигурацию

**На VPS под root, в каталоге solo-vps:**

```bash
make setup &&
nano ~/.local/share/solo-vps/config/config.yml
```

`make setup` устанавливает инструменты автоматизации и создаёт конфигурацию. В открывшемся файле измените значения `server` и имя администратора:

```yaml
server:
  host: YOUR_SERVER_IP
  hostname: solo-vps-01
  timezone: UTC

admin:
  user: YOUR_ADMIN_USER
```

Это поля для редактирования, а не замена всего файла. Остальные настройки сохраните, в том числе поля SSH-ключей внутри `admin`.

`hostname` — короткое имя сервера. Часовой пояс `timezone` можно оставить `UTC`.

Сохраните файл сочетанием **Ctrl+O → Enter → Ctrl+X**.

## 4. Передайте публичный ключ администратора {#human-admin-key}

С этим ключом вы будете входить с компьютера под пользователем из `admin.user`. Приватный ключ остаётся на компьютере.

**На компьютере, в новом терминале:**

=== "Windows PowerShell"

    Укажите путь к обычному ключу `id_ed25519`:

    ```powershell
    $SshDir = Join-Path $HOME '.ssh'
    $AdminKey = Join-Path $SshDir 'id_ed25519'
    ```

    Если SSH-ключа ещё нет, создайте его следующими командами. На запрос passphrase задайте пароль для своего личного ключа.

    ```powershell
    New-Item -ItemType Directory -Force -Path $SshDir | Out-Null
    ssh-keygen -t ed25519 -f $AdminKey -C 'Solo VPS admin'
    ```

    Если ключ уже существует, используйте его без повторного создания. Передайте публичную часть:

    ```powershell
    $ServerIp = Read-Host 'IPv4 VPS'
    Get-Content -Raw -LiteralPath "$AdminKey.pub" | ssh "root@$ServerIp" 'cd ~/solo-vps && make human-admin-key-stdin'
    ```

=== "Linux"

    Если ключа `~/.ssh/id_ed25519` ещё нет, создайте его. На запрос passphrase задайте пароль для своего личного ключа.

    ```bash
    mkdir -p ~/.ssh
    chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C 'Solo VPS admin'
    ```

    Если ключ уже существует, используйте его без повторного создания. Передайте публичную часть:

    ```bash
    printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
    cat ~/.ssh/id_ed25519.pub | ssh "root@${SERVER_IP}" 'cd ~/solo-vps && make human-admin-key-stdin'
    ```

Ожидайте `PASS human admin workstation key configuration` и `private_key_received: false`.

## 5. Настройте сервер

Не закрывайте терминал root. Убедитесь, что можете открыть консоль восстановления у провайдера.

**В оставленном терминале VPS под root:**

```bash
cd ~/solo-vps
make use-bootstrap SSH_USER=root &&
make prepare-access &&
make apply
```

`make use-bootstrap` выбирает начального SSH-пользователя провайдера. `make prepare-access` добавляет локальный ключ автоматизации и доверяет SSH-ключу самого VPS. `make apply` создаёт администратора, настраивает фаервол, автоматические обновления безопасности и Docker. Проверка результата уже включена.

Дождитесь `PASS Solo VPS host apply`.

## 6. Войдите под администратором

**На компьютере, в другом терминале:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'IPv4 VPS'
    $AdminUser = Read-Host 'Имя администратора Linux'
    ssh "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
    printf '%s' 'Имя администратора Linux: '; read -r ADMIN_USER
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

**В новой SSH-сессии на VPS:**

```bash
sudo -n id -u
```

Ожидаемый ответ — `0`. Значит, новый администратор может выполнять команды через sudo без пароля. Оставьте эту сессию открытой.

## 7. Защитите SSH и перейдите под администратора

После успешного входа под администратором и ответа `0` можно отключить вход по паролю и прямой вход под root. Консоль провайдера должна оставаться доступной.

**В оставленном терминале VPS под root:**

```bash
cd ~/solo-vps
SSH_HARDENING_CONFIRM=I_HAVE_VERIFIED_PROVIDER_RECOVERY SSH_HARDENING_ADMIN_LOGIN_CONFIRM=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN make secure
```

Дождитесь `PASS Solo VPS SSH security transition`. Команда также подготавливает копию проекта для настроенного администратора.

**На компьютере, в новом терминале:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'IPv4 VPS'
    $AdminUser = Read-Host 'Имя администратора Linux'
    ssh "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
    printf '%s' 'Имя администратора Linux: '; read -r ADMIN_USER
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

**В этой новой SSH-сессии на VPS:**

```bash
cd ~/solo-vps
```

Дальнейшие серверные команды выполняйте в этом сеансе.

## 8. Подготовьте DNS и установите Coolify

**В DNS-панели вашего домена** создайте запись:

| Тип | Имя | Значение |
| --- | --- | --- |
| A | `coolify` | IPv4 VPS |

В примере получится `coolify.example.com`. В Cloudflare выберите **DNS only**. Добавляйте AAAA-запись только при настроенном рабочем IPv6.

Создайте запись до установки, чтобы DNS успел обновиться. Подготовьтесь к регистрации: [Coolify даёт десять минут](https://coolify.io/docs/start-with-self-hosted) с момента запуска для создания первой учётной записи.

**На VPS под администратором, в каталоге solo-vps:**

```bash
make platform
```

Команда устанавливает Coolify, подготавливает локальный сервер и proxy и проверяет первоначальный запуск. Полная проверка выполняется после настройки панели и Sentinel в шаге 10.

Дождитесь `PASS Solo VPS Coolify bootstrap`. Сразу переходите к регистрации.

## 9. Зарегистрируйтесь в Coolify

**На компьютере, в отдельном терминале:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'IPv4 VPS'
    $AdminUser = Read-Host 'Имя администратора Linux'
    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 -L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
    printf '%s' 'Имя администратора Linux: '; read -r ADMIN_USER
    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 -L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "${ADMIN_USER}@${SERVER_IP}"
    ```

Оставьте терминал открытым. Отсутствие приглашения командной строки нормально: работает SSH-туннель. На компьютере должны быть свободны порты 18000, 6001 и 6002.

**В браузере:**

1. Откройте [http://127.0.0.1:18000](http://127.0.0.1:18000).
2. Создайте первого администратора: имя, email и пароль.
3. На экране **Welcome to Coolify** выберите **Skip Setup**.
4. Откройте **Servers → `server.hostname`**.

Coolify создаёт встроенный локальный сервер, а Solo VPS задаёт ему отображаемое имя из `server.hostname`. Ранее заданное в панели имя сохраняется. Ожидайте **Server is reachable and validated** и **Proxy Running**. Используйте этот сервер; его SSH-адрес остаётся `host.docker.internal`.

## 10. Настройте домен панели

**В Coolify:**

1. Нажмите **Settings** в левом меню.
2. Откройте **Configuration → General**.
3. В поле **URL** укажите `https://coolify.example.com`, заменив домен своим.
4. Нажмите **Save**.
5. Откройте этот HTTPS-адрес в новой вкладке и войдите.

Это настройки всей панели. Поле **Servers → `server.hostname` → IP Address/Domain** отвечает за SSH-подключение к серверу; в нём остаётся `host.docker.internal`.

Если сервер показывает **Proxy changes not applied**, проверьте сохранённые настройки и нажмите **Restart proxy**. Перед продолжением дождитесь **Proxy Running**. Оставьте туннель открытым, пока вход по HTTPS и итоговые проверки не пройдут.

**В Coolify → Servers → имя сервера → Sentinel → Configuration** убедитесь, что **Coolify URL** совпадает с HTTPS-адресом панели. Оставьте **Debug logging** выключенным. Если Sentinel отключён, нажмите **Enable Sentinel**. Чтобы применить изменённый URL, нажмите **Sync** или **Restart**, если агент уже работает. Дождитесь **Sentinel In Sync**.

**На VPS под администратором, в каталоге solo-vps:**

```bash
make verify-coolify
make verify
make audit
```

Проверки подтверждают состояние ОС и Coolify, соответствие образов версионированной конфигурации и доступность Sentinel по HTTPS. После успешной проверки закройте туннель сочетанием **Ctrl+C** в его терминале.

## Что дальше

- [Запустите первое приложение из GitHub](operations/first-app.md), если нужна автоматическая доставка. Для готового сервиса откройте проект в Coolify и выберите **New Resource**. После запуска проверьте адрес, состояние и журналы приложения.
- [Выберите резервное копирование и мониторинг](operations/after-basic-setup.md) до размещения важных данных.

## Если установка остановилась

| Что произошло | Что проверить |
| --- | --- |
| В новом сеансе не работает вход или `sudo -n id -u` | Оставьте сеанс root открытым. Проверьте `admin.user` и соответствие публичного ключа приватному ключу, который использует ваш SSH-клиент. К шагу 7 переходите после ответа `0`. |
| Coolify сообщает `Setup window closed` | Сохраните туннель и откройте [решение для нового экземпляра без учётных записей](setup.md#setup-registration-window). |
| Панель не открывается по HTTPS | Проверьте A-запись, доступность портов 80/443 у провайдера, состояние прокси и точное значение **Settings → Configuration → General → URL**. См. [настройку HTTPS и диагностику](operations/coolify-dashboard-domain.md). |
| Sentinel не синхронизируется | Сверьте **Coolify URL** и проверьте, что VPS открывает этот HTTPS-адрес с доверенной цепочкой сертификатов. Примените настройки через **Sync** или **Restart**. |
