# Секреты инфраструктуры в SOPS и age

Настройте SOPS и age на компьютере, где вы готовите учётные данные для резервных копий и мониторинга. Храните там один закрытый ключ age и защитите его отдельную копию. Открытый ключ получателя и политику SOPS можно хранить вместе с зашифрованными файлами. При настройке функции на VPS попадают только нужные ей значения в файле с доступом для root.

Секреты приложения задавайте в Coolify, а учётные данные для CI — в GitHub.

## Что защищает SOPS

Solo VPS использует следующие зашифрованные файлы.

```text
backup.enc.yaml           Данные подключения restic и S3
observability.enc.yaml    Доступ к журналам Grafana Cloud Logs
metrics.enc.yaml          Доступ к метрикам Grafana Cloud Metrics
```

Зашифрованные файлы, открытый ключ получателя и политику SOPS можно включать в резервные копии. Для расшифровки нужен соответствующий закрытый ключ age. Сохраните его отдельно.

## Рабочая станция Windows

Если PowerShell блокирует скрипты из скачанной из Интернета копии проекта, разблокируйте только Windows-скрипты Solo VPS:

```powershell
Get-ChildItem .\scripts\windows\*.ps1 | Unblock-File
```

Команда снимает с этих файлов метку происхождения из Интернета и не меняет политику выполнения PowerShell. `RemoteSigned` подходит; переключать её на `Unrestricted` не нужно. Если после разблокировки скрипты всё ещё не запускаются, выполните `Get-ExecutionPolicy -List`: заданные организацией `MachinePolicy` или `UserPolicy` имеют приоритет над локальными настройками, и менять их должен администратор этой политики.

Установите инструменты проекта с проверкой контрольных сумм:

```powershell
.\scripts\windows\install-secrets-tools.ps1
```

Создайте закрытый ключ age для рабочего окружения.

```powershell
.\scripts\windows\new-age-key.ps1
```

При повторном запуске скрипт проверяет существующий ключ и сохраняет его. Доступ к файлу и папке в NTFS остаётся у текущего пользователя, `SYSTEM` и локальных администраторов.

Файл закрытого ключа находится здесь.

```text
%USERPROFILE%\.config\solo-vps\age-key.txt
```

Сохраните защищённую копию ключа там, где сможете получить её после потери компьютера. Оставьте ключ за пределами Git и VPS.

Создайте открытую политику SOPS.

```powershell
.\scripts\windows\init-sops-policy.ps1
```

Политика и открытый ключ получателя хранятся вне каталога исходников, в `%LOCALAPPDATA%\solo-vps\state\sops\`. При повторном запуске с тем же ключом настройки сохранятся. Если утилита обнаружит настройки от другого ключа, она покажет оба открытых ключа и число зашифрованных файлов. Чтобы открыть старые файлы, найдите прежний закрытый ключ. Если вы сознательно начинаете настройку заново, параметр `-StartFresh` перенесёт политику и `*.enc.yaml` в `%LOCALAPPDATA%\solo-vps\archive\workstation-secrets\<дата-время>\`. Текущий закрытый ключ при этом сохраняется.

Проверьте шифрование и расшифровку на временных данных без секретов.

```powershell
.\scripts\windows\test-age-key.ps1
```

## Рабочая станция Linux

Откройте каталог Solo VPS на компьютере с Linux. Установите и проверьте закреплённые версии утилит:

```bash
make secrets-tools
make check-secrets-tools
python3 scripts/secrets_toolchain.py paths --manifest tools/secrets-toolchain.json
```

Найдите путь к установленной утилите `age-keygen` в строке `age-keygen=` последней команды и введите его ниже. Если у вас уже есть рабочий ключ, скрипт его сохранит. При первом запуске файл создаётся с доступом только для владельца.

```bash
read -r -p 'Pinned age-keygen path: ' AGE_KEYGEN_BIN
AGE_IDENTITY_FILE="$HOME/.config/solo-vps/age-key.txt"
install -d -m 700 "$HOME/.config/solo-vps"
if [ ! -e "$AGE_IDENTITY_FILE" ]; then
  (umask 077 && "$AGE_KEYGEN_BIN" -o "$AGE_IDENTITY_FILE")
fi
```

Получите открытый ключ и создайте политику. Продолжайте настройку зашифрованных файлов только после успешного завершения команды.

```bash
AGE_RECIPIENT=$("$AGE_KEYGEN_BIN" -y "$AGE_IDENTITY_FILE") &&
  make init-sops-policy SOPS_AGE_RECIPIENT="$AGE_RECIPIENT"
```

При ручном запуске SOPS задайте путь к закрытому ключу через `SOPS_AGE_KEY_FILE`. Путь к политике показывает `make paths`. Храните защищённую копию закрытого ключа отдельно.

## Проверьте, что закрытого ключа нет на VPS

На VPS откройте каталог Solo VPS под настроенным администратором.

```bash
make verify-vps-secrets-boundary
```

Команда проверяет стандартные пути хранения ключей Solo VPS и SOPS для администратора и root. Она читает только эти пути.

Ожидаемый результат:

```text
production age private identity on VPS: absent
```

## Учётные данные для резервного копирования

Создайте и проверьте зашифрованный файл `backup.enc.yaml` на рабочем компьютере. Команда передаст расшифрованные значения через стандартный ввод SSH. На VPS они будут доступны службе резервного копирования.

Linux:

```bash
make backup-secrets-init
make backup-secrets-check
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make backup-secrets-push BACKUP_VPS_HOST="$SERVER_IP" BACKUP_VPS_USER="$ADMIN_USER"
```

Windows:

```powershell
.\scripts\windows\init-backup-secrets.ps1
.\scripts\windows\test-backup-secrets.ps1
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\push-backup-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

**Закрытый ключ age остаётся на рабочем компьютере.** [Настройка внешних копий через restic](backups-restic.md)

## Учётные данные Grafana Cloud

Для отправки журналов в Grafana Cloud используется зашифрованный файл `observability.enc.yaml`.

Linux:

```bash
make observability-secrets-init
make observability-secrets-check
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make observability-secrets-push OBSERVABILITY_VPS_HOST="$SERVER_IP" OBSERVABILITY_VPS_USER="$ADMIN_USER"
```

Windows:

```powershell
.\scripts\windows\init-observability-secrets.ps1
.\scripts\windows\test-observability-secrets.ps1
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\push-observability-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

[Настройка хранения журналов в Grafana Cloud](operations/observability.md)

## Политика репозитория

В общедоступном репозитории оставляйте шаблоны и примеры, например `.sops.yaml.example`. Храните настройки своей установки, зашифрованные файлы и закрытые ключи в отдельных защищённых каталогах.

SOPS защищает файл при хранении. После установки учётных данных на VPS к ним может обращаться пользователь `root` и служба, которая их использует.

## Сохраните закрытый ключ для восстановления

Сделайте как минимум одну защищённую копию закрытого ключа age. При восстановлении зашифрованные файлы можно взять из комплекта или внешнего хранилища. Для их расшифровки понадобится исходный ключ.
