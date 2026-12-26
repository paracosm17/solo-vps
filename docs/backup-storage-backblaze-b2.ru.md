# Внешние резервные копии в Backblaze B2

Создайте закрытый бакет B2 и настройте доступ к нему из Coolify и restic. Для начала работы в Backblaze B2 банковская карта не нужна. Первые 10 ГБ хранилища бесплатны. По мере роста копий проверяйте действующие условия хранения, скачивания и вызовов API. [Тарифы Backblaze](https://www.backblaze.com/cloud-storage/pricing)

При первой настройке пройдите [главу 6 о внешних копиях](operations/offsite-backups.md). В ней вы создадите бакет и проверите восстановление тестовой базы и снимка restic.

## 1. Создайте закрытый бакет

В кабинете **Backblaze → B2 Cloud Storage → Buckets** нажмите **Create a Bucket**.

Задайте следующие параметры.

```text
Files in Bucket are: Private
Object Lock:          выключено для первой проверки
```

После создания бакета скопируйте адрес S3 из поля **Endpoint**. Пример адреса

```text
s3.<REGION>.backblazeb2.com
```

Для подключения из Coolify и restic добавьте к адресу `https://`.

```text
https://s3.<REGION>.backblazeb2.com
```

Значение `<REGION>` находится между `s3.` и `.backblazeb2.com`.

## 2. Ограничьте ключ доступа одним бакетом

В кабинете **B2 Cloud Storage → Application Keys** нажмите **Add a New Application Key**.

Задайте параметры ключа.

```text
Allow Access to Bucket(s):   только бакет резервных копий
Type of Access:              Read and Write
Allow List All Bucket Names: включено
File Name Prefix:            оставить пустым
```

Некоторые клиенты S3 используют `Allow List All Bucket Names` для поиска и проверки бакета. Чтение и запись объектов разрешены только в выбранном бакете.

Сохраните эти два значения в менеджере паролей.

```text
keyID           -> AWS_ACCESS_KEY_ID
applicationKey  -> AWS_SECRET_ACCESS_KEY
```

`applicationKey` показывается только один раз.

## 3. Укажите адрес хранилища и регион в Solo VPS

В существующем разделе `backup.repository` укажите адрес, имя бакета, префикс и регион.

```yaml
backup:
  repository:
    endpoint: https://s3.<REGION>.backblazeb2.com
    bucket: <backup-bucket>
    prefix: solo-vps
    region: <REGION>
```

Храните учётные данные S3 и пароль restic отдельно от `config.yml`.

## 4. Подключите хранилище в Coolify

В Coolify откройте **S3 Storages → Add** и заполните поля.

```text
Endpoint:   https://s3.<REGION>.backblazeb2.com
Bucket:     <backup-bucket>
Region:     <REGION>
Access Key: keyID
Secret Key: applicationKey
```

Нажмите **Validate Connection & Continue** и дождитесь подтверждения подключения.

При ошибке `403` проверьте, что ключ создан с правами **Read and Write**, ограничен нужным бакетом и для него включён **Allow List All Bucket Names**.

## Проверьте копии и восстановление

После подключения в Coolify создайте копию PostgreSQL приложения и найдите её в бакете B2. Восстановите именно этот объект в пустую тестовую базу и проверьте известную строку. Затем отдельно сохраните базу панели Coolify. Для restic сначала сделайте снимок и проверьте его восстановление во временную папку. После этого включите таймер. Храните доступ к бакету, пароль restic и закрытый ключ age так, чтобы их можно было получить после потери VPS. [Глава 6](operations/offsite-backups.md)

## Альтернативы

Если Backblaze недоступен в вашем регионе или для вашего аккаунта, подключите другое S3-совместимое хранилище. [Настройка Cloudflare R2](backup-storage-cloudflare-r2.md)

## Справка

- Тарифы Backblaze B2: <https://www.backblaze.com/cloud-storage/pricing>
- Совместимость с API S3: <https://www.backblaze.com/docs/cloud-storage-s3-compatible-api>
- Создание бакетов: <https://www.backblaze.com/docs/cloud-storage-create-and-manage-buckets>
- Ключи доступа: <https://www.backblaze.com/docs/cloud-storage-create-and-manage-app-keys>
