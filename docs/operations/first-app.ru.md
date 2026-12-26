# Запустите приложение и настройте CI/CD

После [настройки VPS](../quick-start.md) или [установки через мастер](../setup.md) у вас есть доступ к Coolify по HTTPS. Теперь создайте небольшое приложение и выпустите две его версии. Первую запустите из готового образа вручную. Вторая дойдёт до VPS после слияния изменений на GitHub. Затем измените настройку приложения и проверьте журналы.

В этом сценарии GitHub Actions проверяет код и собирает образ, GHCR хранит его, а Coolify разворачивает точную версию образа. В Coolify выбирайте ресурс **Docker Image**.

Форма **«Ваши значения для команд»** подставляет IP, имя администратора и домены в копируемые команды. Значения хранятся в текущей вкладке до её закрытия. Очистить их можно кнопкой в форме. При отключённом JavaScript команды запросят значения в терминале. Ключи, пароли и токены храните отдельно.

## Перед началом

На компьютере нужны Git, Python 3.12 или новее и полные исходники Solo VPS той же версии, которую вы установили на сервере. Если исходники уже есть, откройте каталог с `Makefile` и `scripts`. Для установки v0.5.0 получить чистую копию можно из Git:

```bash
git clone --branch v0.5.0 https://github.com/paracosm17/solo-vps.git solo-vps
```

Если этот каталог уже существует, укажите новый путь назначения. Можно также распаковать проверенный архив исходников в отдельный каталог.

Понадобится учётная запись GitHub с рабочим доступом на запись по Git. Для примера используйте новый публичный репозиторий и публичный образ. Добавляйте туда только файлы демонстрационного приложения, без рабочих секретов и закрытого кода.

| Имя | Значение |
| --- | --- |
| `SERVER_IP` | Публичный IPv4 вашего VPS |
| `ADMIN_USER` | Имя администратора из поля `admin.user` |
| `APP_DOMAIN` | Домен тестового приложения, например `app.example.com` |
| `GITHUB_OWNER` | Имя пользователя или организации на GitHub. В имени образа используйте нижний регистр |
| `APPLICATION_REPOSITORY_URL` | URL нового репозитория, скопированный с GitHub |

Приложение называем `solo-vps-demo`. Его каталог будет рядом с `solo-vps`, а не внутри него. База данных для примера не нужна.

## 1. Создайте репозиторий на GitHub

**В браузере, на GitHub:**

1. Нажмите **+ → New repository**.
2. В **Repository name** укажите `solo-vps-demo`.
3. Выберите **Public**.
4. Оставьте создание README, `.gitignore` и лицензии выключенным.
5. Нажмите **Create repository**.
6. На странице пустого репозитория скопируйте его HTTPS или SSH URL — тот, для которого у вас настроен `git push`.

Оставьте эту вкладку открытой. Используйте новый пустой репозиторий: правила и файлы старого проекта могут помешать первому push.

## 2. Создайте приложение на компьютере

**На компьютере, откройте терминал в каталоге solo-vps:**

=== "Windows PowerShell"

    ```powershell
    python scripts/create_app.py ../solo-vps-demo
    ```

=== "Linux"

    ```bash
    python3 scripts/create_app.py ../solo-vps-demo
    ```

Дождитесь `Created application:` с путём нового каталога. Только после этого переходите дальше. Если каталог уже существует, выберите свободное имя и используйте его в следующих командах.

**В том же терминале компьютера, PowerShell или Linux:**

```bash
cd ../solo-vps-demo
git init -b main
```

Для коммита нужны имя и адрес автора. Эти команды запросят только недостающие значения и сохранят их в настройках нового репозитория.

=== "Windows PowerShell"

    ```powershell
    if (-not (git config user.name)) { git config --local user.name (Read-Host 'Имя автора Git') }
    if (-not (git config user.email)) { git config --local user.email (Read-Host 'Email автора Git') }
    ```

=== "Linux"

    ```bash
    if ! git config user.name >/dev/null; then
      printf '%s' 'Имя автора Git: '; read -r GIT_AUTHOR_NAME
      git config --local user.name "$GIT_AUTHOR_NAME"
    fi
    if ! git config user.email >/dev/null; then
      printf '%s' 'Email автора Git: '; read -r GIT_AUTHOR_EMAIL
      git config --local user.email "$GIT_AUTHOR_EMAIL"
    fi
    ```

**В том же терминале:**

```bash
git add .
git commit -m "Create demo application"
```

Теперь в отдельном репозитории есть приложение, Dockerfile и готовый workflow `.github/workflows/app.yml`.

## 3. Отправьте приложение и дождитесь первого образа

**На компьютере, в каталоге solo-vps-demo:**

=== "Windows PowerShell"

    ```powershell
    $ApplicationRepositoryUrl = Read-Host 'URL нового репозитория приложения'
    git remote add origin $ApplicationRepositoryUrl
    git push -u origin main
    ```

=== "Linux"

    ```bash
    printf '%s' 'URL нового репозитория приложения: '; read -r APPLICATION_REPOSITORY_URL
    git remote add origin "$APPLICATION_REPOSITORY_URL"
    git push -u origin main
    ```

Если при повторе Git сообщает, что `origin` уже существует, проверьте его через `git remote -v` и не добавляйте ещё раз. Продолжайте, только если он указывает на новый репозиторий приложения.

**На GitHub, в репозитории solo-vps-demo → Actions:**

1. Откройте запуск **Hello app CI** для первого коммита.
2. Дождитесь зелёных **Application tests**, **Application migration preflight**, **Publish main image** и **Verify published image by digest**.
3. В summary запуска скопируйте значение **Published immutable image**. Оно выглядит так:

```text
ghcr.io/<github-owner>/solo-vps-demo@sha256:<64-hex-digest>
```

Это точная ссылка на собранный образ. Сохраните её для следующего шага. **Build pull request image** и **Deploy immutable image to Coolify** сейчас пропущены — это ожидаемо. Переменную `SOLO_VPS_DEPLOY_ENABLED` пока не создавайте.

**На GitHub, в профиле владельца репозитория → Packages:**

1. Откройте пакет `solo-vps-demo`, затем **Package settings**.
2. В **Danger Zone → Change visibility** выберите **Public** и подтвердите изменение видимости именно этого демонстрационного пакета.

Если пакет уже Public, ничего менять не нужно. Видимость репозитория и пакета настраивается отдельно.

## 4. Подготовьте домен приложения

**В DNS-панели вашего домена** создайте запись:

| Тип | Имя | Значение |
| --- | --- | --- |
| A | `app` | IPv4 VPS |

В примере получится `app.example.com`. В Cloudflare выберите **DNS only**. AAAA-запись нужна только при настроенном рабочем IPv6.

## 5. Создайте приложение в Coolify

1. Откройте **Projects** и создайте проект `solo-vps-demo`.
2. В его окружении `production` нажмите **New Resource** и выберите **Docker Image**. Выберите существующий сервер с именем из `server.hostname` или с именем, которое вы задали в панели.
3. В поле **Image name** введите часть опубликованной ссылки до `@`, например `ghcr.io/<github-owner>/solo-vps-demo`. Подставьте имя владельца в нижнем регистре. Нажмите **Create application**.

В **приложение → Configuration → General** задайте:

| Поле | Значение |
| --- | --- |
| **Name** | `solo-vps-demo` |
| **Image** | Часть опубликованной ссылки до `@` |
| **Tag** | Часть `sha256:…` из ссылки, в которой двоеточие заменено на дефис: `sha256-…` |
| **Container → Custom Docker options** | Оставьте пустым |

В поле **Tag** укажите все 64 символа идентификатора после `sha256-`. В некоторых сборках поля называются **Docker Image** и **Docker Image Tag or Hash**. Нажмите **Save**.

На странице **General → Internal access** нажмите **Edit networking**. Если поля портов уже видны в **General**, измените их прямо там. В поле **Ports exposes** укажите `8080`, поле **Port mappings** оставьте пустым, затем нажмите **Save**. Coolify передаёт HTTPS-запросы прокси на порт 8080 внутри контейнера.

В настройках приложения откройте **Domains → Add domain**. Выберите **Protocol → https**, в поле **Domain** введите свой домен, например `app.example.com`, и нажмите **Save**. Если поле **Domains** находится непосредственно на странице **General**, введите туда полный адрес `https://app.example.com` и нажмите **Save**.

Оставьте дополнительную проверку **Health Check** выключенной. У образа уже есть проверка `/healthz`, заданная в Dockerfile.

## 6. Запустите первую версию

**В Coolify, в приложении:**

1. Нажмите **Deploy**.
2. Откройте **Deployments** и лог текущего запуска.
3. Дождитесь успешного завершения и состояния **Running / Healthy**.

**В браузере** откройте свой домен:

- `https://app.example.com/` — JSON с `version: "1"` и `message: "Hello from Solo VPS"`;
- `https://app.example.com/healthz` — `{"status":"ok"}`.

В приложении Coolify откройте **Logs**: там должны появиться строки этих HTTP-запросов.

Продолжайте после успешного первого деплоя. Он нужен, чтобы CI мог обновлять уже работающее приложение.

## 7. Создайте отдельный SSH-ключ для CI {#ci-key}

**На компьютере, в новом терминале:**

Этот ключ будет использовать GitHub Actions. Ваш личный ключ администратора для CI не нужен. Если такой CI-ключ уже создан, пропустите `ssh-keygen` и используйте существующий. Не подтверждайте перезапись ключа.

=== "Windows PowerShell"

    ```powershell
    $SshDir = Join-Path $HOME '.ssh'
    $CiKey = Join-Path $SshDir 'solo-vps-demo-ci'
    New-Item -ItemType Directory -Force -Path $SshDir | Out-Null
    ssh-keygen -t ed25519 -f $CiKey -C 'solo-vps-demo CI'
    ```

    На оба запроса passphrase нажмите **Enter**, оставив пароль пустым: CI работает без интерактивного ввода.

    Передайте на VPS только публичную часть:

    ```powershell
    $ServerIp = Read-Host 'IPv4 VPS'
    $AdminUser = Read-Host 'Имя администратора Linux'
    scp "$CiKey.pub" "${AdminUser}@${ServerIp}:/home/${AdminUser}/.ssh/solo-vps-demo-ci.pub"
    ```

=== "Linux"

    ```bash
    mkdir -p ~/.ssh
    chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -f ~/.ssh/solo-vps-demo-ci -C 'solo-vps-demo CI'
    ```

    На оба запроса passphrase нажмите **Enter**, оставив пароль пустым: CI работает без интерактивного ввода.

    Передайте на VPS только публичную часть:

    ```bash
    printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
    printf '%s' 'Имя администратора Linux: '; read -r ADMIN_USER
    scp ~/.ssh/solo-vps-demo-ci.pub "${ADMIN_USER}@${SERVER_IP}:/home/${ADMIN_USER}/.ssh/solo-vps-demo-ci.pub"
    ```

Приватный файл без `.pub` остаётся на компьютере.

## 8. Создайте на VPS учётную запись для CI

**На компьютере, подключитесь к VPS:**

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

**В этой SSH-сессии на VPS под администратором:**

```bash
cd ~/solo-vps
nano ~/.local/share/solo-vps/config/config.yml
```

Добавьте в конец файла, без отступа перед `ci_deploy`:

```yaml
ci_deploy:
  ssh_public_key_file: ~/.ssh/solo-vps-demo-ci.pub
```

Если такой раздел уже есть, измените его поле вместо создания второго. Закомментированный пример начинается с `#` и не является активной настройкой. Остальной файл сохраните. В nano: **Ctrl+O → Enter → Ctrl+X**.

**На VPS под администратором, в том же каталоге:**

```bash
printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
make plan-ci-deploy-transport CI_DEPLOY_SERVER_HOST="$SERVER_IP" CI_DEPLOY_PUBLIC_KEY_FILE="$HOME/.ssh/solo-vps-demo-ci.pub"
```

Проверьте в плане: ваш `server_host`, пользователь `solo-vps-ci`, адрес API `127.0.0.1:8000`. Теперь примените его:

```bash
CI_DEPLOY_TRANSPORT_CONFIRM=I_HAVE_REVIEWED_THE_RESTRICTED_CI_SSH_TRANSPORT make ci-deploy-transport
```

Ожидайте итог `failed=0`, `unreachable=0` и сообщение, что CI identity ограничена forwarding к `127.0.0.1:8000`. Проверка уже включена в команду.

Создан пользователь `solo-vps-ci` без shell, sudo и доступа к Docker. Он позволяет CI обращаться к Coolify API через SSH-туннель. Настроенный администратор остаётся обычным доступом для человека.

## 9. Подготовьте отпечаток ключа CI и ключ сервера

**В открытой доверенной SSH-сессии на VPS под администратором:**

Сейчас получите два значения для шага 11. Оставьте вывод в этом терминале или сохраните значения с их именами в заметку: через несколько минут вставите их в GitHub в том же порядке.

**Первое — `SOLO_VPS_DEPLOY_SSH_FINGERPRINT`, отпечаток ключа CI:**

```bash
ssh-keygen -lf ~/.ssh/solo-vps-demo-ci.pub -E sha256 | awk '{print $2}'
```

Команда выводит только готовое значение `SHA256:...`. Скопируйте его **целиком, вместе с `SHA256:`**. Этот префикс обязателен; одни символы после двоеточия не подойдут. Отдельное число `256` в полном выводе `ssh-keygen` — длина ключа, его эта команда уже убрала.

**Второе — `SOLO_VPS_SSH_KNOWN_HOSTS`, строка ключа самого сервера:**

**На VPS, в открытой доверенной SSH-сессии (не в WSL на компьютере):**

```bash
printf '%s' 'IPv4 VPS: '; read -r SERVER_IP
awk -v host="$SERVER_IP" '{print host " " $1 " " $2}' /etc/ssh/ssh_host_ed25519_key.pub
```

Скопируйте всю одну строку `IP ssh-ed25519 ...`. Это значение для `SOLO_VPS_SSH_KNOWN_HOSTS`. IP должен совпадать с `SOLO_VPS_DEPLOY_HOST`.

Первое значение проверяет ключ, с которым входит CI. Второе позволяет CI узнать ваш сервер. Оба публичные; приватный серверный ключ не нужен.

## 10. Создайте токен API в Coolify

**В Coolify под владельцем или администратором команды:**

1. В **Settings → Configuration → Advanced** в разделе **API and MCP** переведите **API access** в **Enabled**.
2. В команде с приложением откройте **Keys & Tokens → API Tokens** и нажмите **New token**.
3. В **Description** введите `solo-vps-demo CI`, а в **Expires in** выберите **30 days**.
4. Откройте **Selected permissions**. Если включён **Root**, сначала снимите его, затем выберите **Read**, **Write** и **Deploy**. Оставьте остальные права выключенными. В **Resources** для этого примера выберите **All resources in the team**. Токен действует в команде Coolify.
5. Нажмите **Create token**, скопируйте значение, которое Coolify показывает один раз, и сохраните его в менеджере паролей под именем `COOLIFY_API_TOKEN`.

В адресе страницы приложения скопируйте часть после `/application/` до следующего `/` или `?`. Это UUID приложения для `COOLIFY_RESOURCE_UUID`. Идентификаторы проекта и сервера находятся в других частях URL.

## 11. Заполните окружение production в GitHub {#github-production}

**На GitHub, в репозитории solo-vps-demo:**

1. Откройте **Settings → Environments**.
2. Нажмите **New environment**, введите `production`, затем **Configure environment**. Если оно уже существует, откройте его.
3. В **Environment secrets → Add Secret** создайте два секрета:

| Name | Secret |
| --- | --- |
| `SOLO_VPS_DEPLOY_SSH_KEY` | Весь приватный CI-ключ, включая строки `BEGIN OPENSSH PRIVATE KEY` и `END OPENSSH PRIVATE KEY` |
| `COOLIFY_API_TOKEN` | Единый токен с правами `read`, `write`, `deploy` |

Чтобы скопировать приватный **CI-ключ**, выполните **на компьютере**:

Если ранее создали ключ в другом каталоге, используйте его фактический путь: в PowerShell задайте его в `$CiKey`, в Linux подставьте в `cat`. Новый ключ создавать не нужно.

=== "Windows PowerShell"

    ```powershell
    $CiKey = Join-Path (Join-Path $HOME '.ssh') 'solo-vps-demo-ci'
    Get-Content -Raw -LiteralPath $CiKey | Set-Clipboard
    ```

    Вставьте содержимое буфера в `SOLO_VPS_DEPLOY_SSH_KEY` и сохраните secret.

=== "Linux"

    ```bash
    cat ~/.ssh/solo-vps-demo-ci
    ```

    Скопируйте весь вывод в `SOLO_VPS_DEPLOY_SSH_KEY` и сохраните secret. Это приватный ключ: не отправляйте вывод в чат и не сохраняйте его в репозиторий.

**На той же странице GitHub → production**, в **Environment variables → Add Variable** создайте:

| Name | Value |
| --- | --- |
| `SOLO_VPS_DEPLOY_HOST` | Только значение `SERVER_IP`, без пользователя, протокола и порта |
| `SOLO_VPS_DEPLOY_SSH_FINGERPRINT` | Первое значение из шага 9: отпечаток ключа CI целиком, **включая `SHA256:`** |
| `SOLO_VPS_SSH_KNOWN_HOSTS` | Второе значение из шага 9: полная строка `IP ssh-ed25519 ...` |
| `COOLIFY_RESOURCE_UUID` | UUID приложения из шага 10 |

Теперь в `production` должны быть **два секрета и четыре переменные**.

## 12. Включите автоматическое развёртывание

**На GitHub, в репозитории solo-vps-demo:**

1. Откройте **Settings → Secrets and variables → Actions → Variables**.
2. Нажмите **New repository variable**.
3. В **Name** укажите `SOLO_VPS_DEPLOY_ENABLED`, в **Value** — `true`.
4. Нажмите **Add variable**.

Эту переменную добавьте **на уровне репозитория**. Она включает задание развёртывания для следующего коммита в `main`.

## 13. Выпустите вторую версию через pull request

**На компьютере, в терминале каталога solo-vps-demo:**

```bash
git switch -c demo-version-2
```

В редакторе откройте `app.py`. Замените только эту строку:

```python
APP_VERSION: Final = "1"
```

на:

```python
APP_VERSION: Final = "2"
```

Сохраните файл. **В том же терминале компьютера:**

```bash
git add app.py
git commit -m "Show application version 2"
git push -u origin demo-version-2
```

**На GitHub:**

1. Откройте **Pull requests → New pull request**.
2. Выберите base `main`, compare `demo-version-2` и нажмите **Create pull request**.
3. Дождитесь зелёных тестов, migration preflight и **Build pull request image**. PR ещё не публикует и не деплоит приложение.
4. Нажмите **Merge pull request → Confirm merge**.
5. Откройте **Actions** и запуск для нового коммита в `main`.
6. Дождитесь успешных публикации, проверки digest и **Deploy immutable image to Coolify**. Если для окружения настроено согласование, сначала подтвердите ожидающий deployment.

**В браузере** обновите `https://app.example.com/`. Теперь должно быть `version: "2"`. В **Coolify → приложение → Deployments** появится новый деплой.

Это и есть рабочий CI/CD: изменение в GitHub прошло проверки и попало на VPS автоматически. Во время работающего deploy job не запускайте ручной Deploy этого же приложения.

## 14. Измените переменную окружения

**В Coolify → приложение → Environment Variables:**

1. Нажмите **Add** и выберите **Production**, если Coolify показывает выбор области.
2. В поле **Name** задайте `APP_MESSAGE`, в **Value** — `Hello from Coolify`.
3. В **Runtime** выберите **Available in the container**. В **Build time** выберите **Not available during build**.
4. Нажмите **Add variable**.
5. После завершения работы CI нажмите **Redeploy** в Coolify и дождитесь успешного запуска.

Обновите `https://app.example.com/`. Версия останется `2`, а сообщение станет `Hello from Coolify`. Пересобирать образ или менять Git для этого не требуется.

Пароли и токены работающего приложения добавляйте здесь с тем же режимом **Runtime**. Пример с `APP_MESSAGE` показывает значение в HTTP-ответе. Для секретов исключите вывод в ответах и журналах и хранение в исходниках или Dockerfile.

GitHub хранит два секрета для развёртывания. Coolify хранит переменные и секреты работающего приложения.

## 15. Проверьте журналы и результат выпуска

**В браузере** ещё раз откройте `/` и `/healthz` приложения.

**В Coolify → приложение → Logs** найдите свежие строки `GET /` и `GET /healthz` с кодом `200`. Здесь вывод работающего приложения.

| Что произошло | Где смотреть |
| --- | --- |
| Не прошли тесты, сборка или автоматический деплой | GitHub → репозиторий → Actions → запуск → красный job |
| Контейнер не запустился | Coolify → приложение → Deployments → последний деплой |
| Ошибка в работающем приложении | Coolify → приложение → Logs |
| Нужно изменить ENV или секрет | Coolify → приложение → Environment Variables |

## Результат

По HTTPS-адресу открывается версия `2` с сообщением `Hello from Coolify`. В GitHub Actions виден успешный запуск после слияния, а в Coolify — новое развёртывание и журналы запросов.

- [Использовать шаблон CI/CD для своего приложения](../ci-ghcr.md)
- [Настроить параметры и секреты приложения](application-config-and-secrets.md)
- [Разобраться с повседневной работой](operator-ui.md)
- [Настроить уведомления о сбоях](external-uptime.md), [резервные копии вне VPS](../backups-restic.md), [копирование и восстановление PostgreSQL](../database-backups.md) и [хранение истории журналов](observability.md)

## Если шаг не завершился

Если перед подключением к VPS GitHub Actions сообщает об ошибке `SOLO_VPS_DEPLOY_SSH_FINGERPRINT`, проверьте переменную в **Settings → Environments → production → Environment variables**. Вставьте полный отпечаток ключа CI из шага 9, включая `SHA256:`. В текущем запуске ветки `main` выберите **Re-run jobs → Re-run failed jobs**. Если в `main` уже есть новый коммит, откройте запуск для него: проверка актуальности пропускает развёртывание старого коммита.

| Симптом | Что проверить |
| --- | --- |
| Каталог уже существует | Выберите свободное имя и повторите создание примера |
| Первый push отклонён | URL должен вести в новый пустой репозиторий; проверьте доступ Git и правила репозитория |
| Coolify не скачивает образ | Пакет GHCR должен быть Public; проверьте поля **Image** и **Tag** после создания ресурса |
| Домен не открывается | A-запись, отсутствие ошибочной AAAA, порты 80/443 у провайдера, Proxy Running и лог деплоя |
| Deploy job пропущен после merge | `SOLO_VPS_DEPLOY_ENABLED=true` нужна в repository variables; смотрите запуск `main`, не PR |
| SSH-проверка CI не прошла | Secret должен содержать приватный CI-ключ; fingerprint — от него; known_hosts — от сервера с тем же IP |
| API отвечает 401/403 | API Access, срок токена и права `read`, `write`, `deploy` у `COOLIFY_API_TOKEN` |
| CI сообщил о таймауте или неизвестном результате | Откройте **Coolify → Deployments**. Первоначальное развёртывание ещё может выполняться. См. [инструкцию по восстановлению](deployment-rollback.md) |

Для уточнений: [деплой Docker Image в Coolify](https://coolify.io/docs/applications/), [API-токены Coolify](https://coolify.io/docs/api-reference/authorization), [окружения GitHub](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).
