# 6. Вынесите резервные копии за пределы VPS

Отдельные команды этой страницы предназначены для **single**. Для [Mini](../mini.md) используйте `bin/solo-vps mini status --profile "$profile"`. Не запускайте операции изменения отдельного узла.

Локальная копия из главы 4 помогает после ошибки приложения или неудачной миграции. Если пропадёт сам VPS или его диск, локальная копия пропадёт вместе с ним.

В этой главе вы сохраните три вида данных в S3-совместимом хранилище и отдельно сохраните ключи. Затем проверите восстановление архива PostgreSQL и снимка restic.

<div class="solo-delivery-flow" role="list" aria-label="Что хранится вне VPS">
  <div role="listitem"><span>1</span><div><strong>PostgreSQL · Coolify</strong><p>Логическая копия данных приложения отправляется в Backblaze B2.</p></div></div>
  <div role="listitem"><span>2</span><div><strong>Coolify · база панели</strong><p>Отдельная копия сохраняет проекты, ресурсы, настройки и историю развёртываний.</p></div></div>
  <div role="listitem"><span>3</span><div><strong>Solo VPS · restic</strong><p>Зашифрованный снимок сохраняет нужные файлы /data/coolify вне сервера.</p></div></div>
  <div role="listitem"><span>4</span><div><strong>Ключи · вне VPS</strong><p>APP_KEY и закрытый ключ age хранятся отдельно от сервера и бакета.</p></div></div>
</div>

Используем **Backblaze B2**, объектное хранилище с S3-совместимым API. Для начала работы банковская карта не нужна. Первые 10 ГБ хранилища бесплатны.

Если Backblaze недоступен для вашего аккаунта или региона, настройте [Cloudflare R2](../backup-storage-cloudflare-r2.md).

Для [копирования графиков в Yandex Object Storage](../charts.md#backup) используйте свой бакет и проверьте восстановление по полному идентификатору. Для одного профиля выберите одно хранилище.

## Перед началом

Нужны:

- работающий Coolify из главы 1;
- тестовая PostgreSQL из главы 4;
- локальная копия `solo-vps` на компьютере;
- рабочий ключ age и политика SOPS из главы 3;
- аккаунт Backblaze B2.

Если вы удалили тестовую базу из главы 4, повторите её шаги 1–2. Для проверки восстановления создайте отдельную пустую базу.

Coolify и restic можно подключить к одному закрытому бакету B2. Они пишут в разные части хранилища. Если нужно разграничить доступ, выделите каждой системе свой бакет и ключ.

## 1. Создайте аккаунт и закрытый бакет Backblaze B2

Откройте Backblaze и создайте бесплатный аккаунт B2 Cloud Storage. Банковская карта для старта не нужна.

При регистрации выберите регион аккаунта. Если VPS находится в Европе, выберите европейский регион, когда он доступен. Адрес хранилища будет связан с этим регионом.

После входа откройте **B2 Cloud Storage → Buckets → Create a Bucket**.

Заполните:

| Настройка | Значение |
| --- | --- |
| Bucket name | уникальное имя, например `solo-vps-backups-abc123` |
| Files in Bucket are | `Private` |
| Object Lock | не включайте для первого теста |

Оставьте доступ к бакету закрытым.

После создания бакета скопируйте значение **Endpoint**. Пример адреса

```text
s3.<REGION>.backblazeb2.com
```

Для Coolify и Solo VPS используйте его с `https://`:

```text
https://s3.<REGION>.backblazeb2.com
```

Запишите также `<REGION>`, часть адреса между `s3.` и `.backblazeb2.com`.

## 2. Создайте ключ доступа к бакету резервных копий

Откройте **B2 Cloud Storage → Application Keys → Add a New Application Key**.

Используйте:

| Поле | Значение |
| --- | --- |
| Name of Key | `solo-vps-backups` |
| Allow Access to Bucket(s) | только созданный бакет для копий |
| Type of Access | `Read and Write` |
| Allow List All Bucket Names | включить |
| File Name Prefix | оставить пустым |
| Duration | оставить пустым для постоянного ключа |

Клиенты S3 используют `Allow List All Bucket Names` для поиска бакета и проверки подключения. Ключ разрешает работу с объектами только в выбранном бакете.

Нажмите **Create New Key** и сохраните два значения в менеджере паролей.

- **keyID** — для поля **Access Key ID**;
- **applicationKey** — для поля **Secret Access Key**.

`applicationKey` показывается только при создании. Не добавляйте эти значения в Git и не присылайте их в чат.

## 3. Подключите Backblaze B2 к Coolify

В Coolify откройте **S3 Storages → Add**.

Заполните:

| Поле | Значение |
| --- | --- |
| Name | `solo-vps-b2` |
| Endpoint | адрес бакета вида `https://s3.<REGION>.backblazeb2.com` |
| Bucket | точное имя бакета B2 |
| Region | часть адреса `<REGION>`, например `us-west-004` |
| Access Key | Backblaze `keyID` |
| Secret Key | Backblaze `applicationKey` |

Нажмите **Validate Connection & Continue**.

Дождитесь успешной проверки подключения. При ответе `403` проверьте права **Read and Write**, выбранный бакет и параметр **Allow List All Bucket Names**.

## 4. Отправьте копию PostgreSQL в B2

Откройте действующее расписание в разделе

**`solo-vps-db-demo → Backups`**.

В секции **S3**:

1. включите **S3**;
2. выберите `solo-vps-b2`;
3. оставьте **Disable Local Backup** выключенным;
4. ограничьте число копий в S3, например семью;
5. нажмите **Save**.

Добавьте контрольную запись, которая должна попасть в копию B2.

Откройте **Terminal** исходной базы и выполните команду.

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "DELETE FROM solo_vps_backup_probe WHERE id IN (3,4); INSERT INTO solo_vps_backup_probe VALUES (3, 'before-offsite'); SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

Убедитесь, что есть строка:

```text
3|before-offsite
```

Вернитесь в **Backups** и нажмите **Backup Now**.

Нужен результат:

```text
Success
Backup Availability: Local Storage, S3 Storage
```

При `Success (S3 Warning)` локальный дамп создан, а загрузка в B2 не завершилась. Устраните ошибку и дождитесь удачной загрузки.

В панели **Backblaze → B2 Cloud Storage → Buckets** выберите созданный бакет и откройте **Browse Files**. Найдите новый файл резервной копии Coolify.

## 5. Восстановите PostgreSQL прямо из S3

После создания внешней копии измените исходную базу.

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "INSERT INTO solo_vps_backup_probe VALUES (4, 'after-offsite'); SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

Теперь источник содержит `4|after-offsite`, а объект в B2 был создан раньше.

Создайте в Coolify **новую пустую базу PostgreSQL той же основной версии**, например `solo-vps-db-offsite-restore`. Оставьте её без подключённых приложений. Для каждой проверки создавайте новую базу. Сообщения `relation already exists` и `duplicate key` означают, что восстановление не удалось.

На отдельной тестовой базе в Coolify 4.7.10 откройте **Backups → Import backup**. В поле **Backup contents** выберите **Backup contains one database**. Оставьте **Replace objects that already exist** и **Keep owners and privileges** выключенными.

1. Выберите источник **Storage**, затем `solo-vps-b2` в списке **Storage**.
2. В **Backblaze → Browse Files** скопируйте полный ключ объекта из шага 4. Он выглядит как `data/coolify/backups/databases/.../pg-dump-....dmp`. Если копируете путь из **Backups → Executions** в Coolify, уберите начальный `/`.
3. Вставьте ключ в **File path** и нажмите **Check file**. Дождитесь появления имени нужного файла и размера больше нуля.
4. Нажмите **Restore from storage**, подтвердите операцию на тестовой базе и дождитесь завершения **Database Restore Output**. При ошибке `pg_restore` остановитесь.

Если **Storage** недоступен, скачайте именно этот объект из B2. В том же тестовом ресурсе откройте **Import backup → File**, загрузите архив и нажмите **Restore from file**. Так вы тоже проверите внешнюю копию.

В **Terminal** восстановленной базы выполните запрос.

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "SELECT id, value FROM solo_vps_backup_probe WHERE id IN (3,4) ORDER BY id;"
```

Ожидайте только:

```text
3|before-offsite
```

Восстановленная база должна содержать только `3|before-offsite`. Строка `4|after-offsite` появилась после сохранения копии.

Если нужно проверить доступ к файлу без участия Coolify, скачайте тот же `.dmp` прямо из Backblaze.

## 6. Сохраните внешнюю копию панели Coolify

Проекты, ресурсы, настройки и сохранённые учётные данные находятся в собственной базе Coolify. Для неё нужно отдельное расписание.

В Coolify откройте **Settings → Backup**.

Если появилась кнопка **Configure Backup**, нажмите её. Если Coolify просит проверить локальный сервер, выполните **Validate Server** и вернитесь в **Backup**.

В разделе **Scheduled Backup** задайте параметры.

1. включите **Backup Enabled**;
2. оставьте ежедневное расписание;
3. включите **S3 Enabled**;
4. выберите `solo-vps-b2`;
5. оставьте **Disable Local Backup** выключенным;
6. сохраните настройки;
7. нажмите **Backup Now**.

Дождитесь **Success** и проверьте, что в **Backup Availability** указано **S3 Storage**.

Откройте бакет B2 и найдите отдельный файл резервной копии базы панели.

## 7. Сохраните APP_KEY вне VPS

Coolify шифрует сохранённые секреты ключом `APP_KEY`. Чтобы прочитать значения после восстановления базы панели из `.dmp`, сохраните исходный ключ.

**На VPS под настроенным администратором:**

```bash
sudo grep '^APP_KEY=' /data/coolify/source/.env
```

Скопируйте **всю строку `APP_KEY=...`** в менеджер паролей или защищённое хранилище за пределами VPS.

Команда показывает секрет. Перенесите его сразу в защищённое хранилище и скрывайте значение в журналах, отчётах и снимках экрана.

Оставьте этот ключ вне Git и открытых файлов в бакете. Копия должна быть доступна после потери VPS.

## 8. Укажите адрес репозитория restic в Solo VPS

Для зашифрованных снимков restic подключите тот же закрытый бакет B2. Restic разместит свои объекты по отдельному префиксу.

**На VPS под настроенным администратором:**

```bash
cd ~/solo-vps
nano ~/.local/share/solo-vps/config/config.yml
```

В файле уже есть раздел `backup`. Измените его подраздел `backup.repository`, сохранив остальные настройки.

```yaml
backup:
  repository:
    endpoint: https://s3.<REGION>.backblazeb2.com
    bucket: <BUCKET_NAME>
    prefix: solo-vps
    region: <REGION>
```

Используйте точные адрес и регион, указанные для бакета в Backblaze.

Сохраните файл и выполните:

```bash
make check-backup-policy
make backup-tooling
make verify-backup-tooling
make backup-readiness
```

Команда `backup-readiness` проверяет локальные каталоги и правила копирования без записи в B2.

## 9. Подготовьте учётные данные restic на компьютере

Возьмите рабочий ключ age, проверенный в главе 3.

**Windows PowerShell, в локальной папке `solo-vps`:**

```powershell
.\scripts\windows\init-sops-policy.ps1
.\scripts\windows\init-backup-secrets.ps1
.\scripts\windows\test-backup-secrets.ps1
```

`init-backup-secrets.ps1` попросит:

- Access Key ID — Backblaze `keyID`;
- Secret Access Key — Backblaze `applicationKey`;
- использует ли провайдер временный токен сеанса. Для обычного Backblaze B2 ответьте `N`.

При создании нового зашифрованного файла пароль restic генерируется автоматически. Для действующего репозитория возьмите его исходный файл и ключ age. Новый пароль не откроет существующий репозиторий.

Передайте учётные данные на VPS.

```powershell
$ServerIp = 'YOUR_SERVER_IP'
$AdminUser = 'YOUR_ADMIN_USER'
.\scripts\windows\push-backup-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

На компьютере с Linux используйте [команды SOPS и передачи учётных данных](../backups-restic.md).

**На VPS под настроенным администратором:**

```bash
cd ~/solo-vps
make verify-backup-credentials
```

Команда должна завершиться успешно без вывода ключей S3 и пароля restic.

## 10. Подключите репозиторий restic и сделайте первый снимок

**На VPS под настроенным администратором:**

```bash
make backup-runtime
make verify-backup-runtime
```

Выберите одну команду в зависимости от того, создаёте вы репозиторий впервые или подключаете действующий.

Для нового пустого репозитория выполните инициализацию.

```bash
make backup-repository-init
```

При результате `PASS restic repository initialized` переходите к созданию снимка.

Если репозиторий уже существует, используйте его исходные учётные данные и пароль, затем проверьте подключение.

```bash
make backup-repository-adopt
```

После успешного создания или подключения репозитория сделайте первый снимок.

```bash
make backup-now
make backup-status
```

В бакете B2 появятся объекты репозитория restic с префиксом `solo-vps/<server-hostname>/`.

Coolify и restic пишут в разные ветки одного бакета.

```text
data/coolify/backups/...              Coolify: копии PostgreSQL и базы панели
solo-vps/<hostname>/config            настройки репозитория restic
solo-vps/<hostname>/{data,index,keys,locks,snapshots}
                                      внутренние объекты restic
```

Управляйте объектами `config`, `data`, `index`, `keys`, `locks` и `snapshots` только через команды Solo VPS и restic.

## 11. Восстановите снимок restic для проверки

Выполните пробное восстановление на VPS.

```bash
make backup-restore-test
```

Solo VPS восстановит последний снимок в закрытую временную папку под `/var/tmp`, проверит состав файлов `/data/coolify` и удалит временную папку.

Нужен результат:

```text
PASS Solo VPS filesystem recovery-material restore test
```

Рабочие файлы Coolify остаются на месте.

## 12. Включите ежедневное копирование restic

Дождитесь успешной проверки восстановления и включите таймер.

```bash
make backup-schedule-enable
```

Проверьте, когда назначен следующий запуск.

```bash
systemctl list-timers solo-vps-backup.timer --no-pager
```

Копирование запускается ежедневно около `03:15` со случайной задержкой.

## 13. Сохраните закрытый ключ age отдельно от компьютера

Файл `backup.enc.yaml` хранит ключи S3 и пароль restic в зашифрованном виде. Для его открытия нужен исходный закрытый ключ age.

На Windows ключ находится здесь:

```text
%USERPROFILE%\.config\solo-vps\age-key.txt
```

Сохраните защищённую копию ключа вне VPS и основного компьютера. Подойдут зашифрованное вложение в менеджере паролей или зашифрованный внешний носитель.

Для проверки достаточно убедиться, что вы можете получить файл. Храните его вне Git и общедоступных файлов B2.

## Что теперь защищено

| Что потерялось | Откуда восстанавливать |
| --- | --- |
| данные PostgreSQL приложения | Coolify `.dmp` в B2 |
| проекты, настройки и история Coolify | отдельный архив базы панели в B2 и сохранённый `APP_KEY` |
| файлы `/data/coolify` | зашифрованный репозиторий restic в B2 |
| ключи S3 и пароль restic | файл `backup.enc.yaml` и отдельная копия закрытого ключа age |
| код и образ приложения | репозиторий Git и опубликованный образ |

Базы PostgreSQL восстанавливайте из проверенных логических копий Coolify. Снимок restic содержит файлы панели и её конфигурацию.

Полное восстановление после потери VPS проверяйте на отдельном временном сервере. [Порядок восстановления](../disaster-recovery.md)

**Результат.** Копия PostgreSQL из B2 восстановилась в пустую базу, отдельная копия панели появилась в B2, `make backup-restore-test` прошёл, а таймер restic включён.

## Альтернативные S3-провайдеры

Если Backblaze B2 недоступен для вашей страны или аккаунта, выберите другое S3-совместимое хранилище вне VPS с закрытым бакетом и ключом доступа, ограниченным этим бакетом.

Готовая альтернативная инструкция: [Cloudflare R2](../backup-storage-cloudflare-r2.md).
