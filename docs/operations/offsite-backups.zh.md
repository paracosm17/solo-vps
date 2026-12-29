# 6. 将备份保存到 VPS 之外

此处独立命令用于 **single**。[Mini](../mini.md) 请使用 `bin/solo-vps mini status --profile "$profile"`。不要在成员上执行单机写入。

第 4 章的本地备份可用于处理应用误操作或迁移失败。如果 VPS 或其磁盘丢失，本地副本也可能一并丢失。

本章将三类恢复材料保存到兼容 S3 的存储中。单独保存密钥，并验证 PostgreSQL 归档和 restic 快照可以恢复。

<div class="solo-delivery-flow" role="list" aria-label="保存在 VPS 之外的材料">
  <div role="listitem"><span>1</span><div><strong>PostgreSQL · Coolify</strong><p>将应用数据库的逻辑备份上传到 Backblaze B2。</p></div></div>
  <div role="listitem"><span>2</span><div><strong>Coolify · 控制平面</strong><p>单独保存项目、资源、设置和部署历史。</p></div></div>
  <div role="listitem"><span>3</span><div><strong>Solo VPS · restic</strong><p>在服务器外保存 /data/coolify 所需文件的加密快照。</p></div></div>
  <div role="listitem"><span>4</span><div><strong>密钥 · VPS 之外</strong><p>APP_KEY 和 age 私钥分别保存在服务器及存储桶之外。</p></div></div>
</div>

本章使用 **Backblaze B2**，一种兼容 S3 API 的托管对象存储。开通 B2 无需信用卡，前 10 GB 存储免费，也无需第二台 VPS。

如果账户或地区不适合使用 Backblaze，可以用 [Cloudflare R2](../backup-storage-cloudflare-r2.md)。这里选用 B2，是为了让默认流程无需绑定国际支付卡。

将[图表备份到 Yandex Object Storage](../charts.md#backup) 时请使用自己的存储桶，按完整快照 ID 测试恢复。每个配置只选择一个存储目的地。

## 准备工作

请准备以下条件。

- 第 1 章中已经运行的 Coolify。
- 第 4 章的 PostgreSQL 测试数据库。
- 工作电脑上的 `solo-vps` 项目副本。
- 第 3 章配置好的 age 密钥和 SOPS 策略。
- 一个 Backblaze B2 账户。

如果已删除第 4 章的测试数据库，先重复该章第 1、2 步。本章仍须使用独立的临时数据库作为恢复目标。

Coolify 和 restic 会写入不同的对象路径，因此可以共用一个私有 B2 存储桶。如果以后需要进一步隔离，可分别使用两个桶和两套密钥。

## 1. 创建 Backblaze B2 账户和私有存储桶

注册免费的 Backblaze 账户并启用 B2 Cloud Storage。开始使用时无需绑定支付卡。

注册时选择账户地区。如果 VPS 位于欧洲且有欧洲地区可选，请选择欧洲。账户与所选地区绑定，存储桶端点也使用该地区。

登录后，打开 **B2 Cloud Storage → Buckets → Create a Bucket**。

填写以下设置。

| 设置 | 值 |
| --- | --- |
| Bucket name | 唯一名称，例如 `solo-vps-backups-abc123` |
| Files in Bucket are | `Private` |
| Object Lock | 首次测试时关闭 |

保持存储桶私有。

创建后，从存储桶中复制 **Endpoint**。地址格式如下。

```text
s3.<REGION>.backblazeb2.com
```

在 Coolify 和 Solo VPS 中输入时，加上 `https://`。

```text
https://s3.<REGION>.backblazeb2.com
```

同时记录 `<REGION>`，即 `s3.` 和 `.backblazeb2.com` 之间的部分。

## 2. 为备份存储桶创建应用密钥

打开 **B2 Cloud Storage → Application Keys → Add a New Application Key**。

使用以下设置。

| 字段 | 值 |
| --- | --- |
| Name of Key | `solo-vps-backups` |
| Allow Access to Bucket(s) | 仅选择备份存储桶 |
| Type of Access | `Read and Write` |
| Allow List All Bucket Names | 启用 |
| File Name Prefix | 留空 |
| Duration | 留空，创建长期有效的密钥 |

一些 S3 客户端和连接检查需要 `Allow List All Bucket Names`。对象访问权限仍仅限所选存储桶。

点击 **Create New Key**，将以下值保存到密码管理器。

- **keyID**，用于 `Access Key ID`。
- **applicationKey**，用于 `Secret Access Key`。

`applicationKey` 只显示一次。不要提交这些值到 Git，或将它们粘贴到聊天中。

## 3. 将 Backblaze B2 添加到 Coolify

在 Coolify 中打开 **S3 Storages → Add**。

填写以下字段。

| 字段 | 值 |
| --- | --- |
| Name | `solo-vps-b2` |
| Endpoint | 存储桶的 `https://s3.<REGION>.backblazeb2.com` |
| Bucket | B2 存储桶的准确名称 |
| Region | 端点中的 `<REGION>`，例如 `us-west-004` |
| Access Key | Backblaze 的 `keyID` |
| Secret Key | Backblaze 的 `applicationKey` |

点击 **Validate Connection & Continue**。

验证成功后再继续。遇到 `403` 时，先检查应用密钥是否配置 **Read and Write**、所选桶是否正确，以及是否启用了 **Allow List All Bucket Names**。

## 4. 将 PostgreSQL 备份上传到 B2

在 **`solo-vps-db-demo → Backups`** 中打开现有计划。

在 **S3** 小节中完成以下操作。

1. 启用 **S3**。
2. 选择 `solo-vps-b2`。
3. 保持 **Disable Local Backup** 关闭。
4. 设置合理的 S3 保留数量，例如 `7` 份。
5. 点击 **Save**。

在源数据库的 **Terminal** 中运行以下命令。

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "DELETE FROM solo_vps_backup_probe WHERE id IN (3,4); INSERT INTO solo_vps_backup_probe VALUES (3, 'before-offsite'); SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

确认存在 `3|before-offsite`，然后点击 **Backup Now**。

预期结果如下。

```text
Success
Backup Availability: Local Storage, S3 Storage
```

如果显示 `Success (S3 Warning)`，说明远端上传失败。请解决问题并重新执行。

打开 **Backblaze → B2 Cloud Storage → Buckets**，选择你的存储桶，点击 **Browse Files**，确认其中出现一个新的 Coolify 备份对象。

## 5. 直接从 S3 恢复 PostgreSQL

**完成异地备份后**，在源数据库中增加一条记录。

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "INSERT INTO solo_vps_backup_probe VALUES (4, 'after-offsite'); SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

源数据库现在包含 `4|after-offsite`，而 B2 对象在添加这条记录前就已创建。

在 Coolify 中新建一个**空的 PostgreSQL 资源**，使用**相同主版本**，例如 `solo-vps-db-offsite-restore`。不要将应用连接到它。每次演练都新建独立的临时资源。Coolify 调用 `pg_restore` 时不会先清空已有的表，因此即便对话框提示将替换现有数据，只要出现 `relation already exists`、`duplicate key` 等错误，恢复就没有成功。

在 Coolify 4.7.10 的临时资源中打开 **Backups → Import backup**。在 **Backup contents** 中选择 **Backup contains one database**，保持 **Replace objects that already exist** 和 **Keep owners and privileges** 关闭。

1. 选择 **Storage** 作为来源，并在 **Storage** 列表中选择 `solo-vps-b2`。
2. 在 **Backblaze → Browse Files** 复制第 4 步所上传备份的完整对象键，格式类似 `data/coolify/backups/databases/.../pg-dump-....dmp`。如果从 Coolify 的 **Backups → Executions** 复制路径，去掉开头的 `/`。
3. 将对象键粘贴到 **File path**，点击 **Check file**。等待显示匹配的文件名及大于零的文件大小。
4. 点击 **Restore from storage**，确认目标是临时数据库，然后等待 **Database Restore Output** 完成。如果 `pg_restore` 报错，请先排查，再检查数据库记录。

如果没有 **Storage** 选项，请从 B2 下载同一个对象。在该临时资源中打开 **Import backup → File**，上传归档并点击 **Restore from file**。这样也能验证异地副本。

在已恢复数据库的 **Terminal** 中运行以下查询。

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "SELECT id, value FROM solo_vps_backup_probe WHERE id IN (3,4) ORDER BY id;"
```

预期只有这一行。

```text
3|before-offsite
```

结果中应没有 `4|after-offsite`。这说明 S3 上的备份恢复到了当时保存的状态。

如需额外核验独立访问能力，可以直接从 Backblaze 下载同一个 `.dmp`。如果已经完成直接从 S3 恢复，则无需再做一次文件恢复。

## 6. 将 Coolify 控制平面备份到 B2

Coolify 自身的项目、资源、设置和保存的凭据在实例数据库中，需要另行备份。

在 Coolify 中打开 **Settings → Backup**。

如果出现 **Configure Backup**，点击它。如果 Coolify 要求先验证本地服务器，点击 **Validate Server**，验证后回到 **Backup**。

在 **Scheduled Backup** 中完成以下操作。

1. 启用 **Backup Enabled**。
2. 保持每日运行。
3. 启用 **S3 Enabled**。
4. 选择 `solo-vps-b2`。
5. 保持 **Disable Local Backup** 关闭。
6. 保存。
7. 点击 **Backup Now**。

执行结果必须为 **Success**，且 **Backup Availability** 中显示 **S3 Storage**。

在 B2 中确认出现单独的 Coolify 实例备份对象。

## 7. 在 VPS 之外保存 APP_KEY

Coolify 使用 `APP_KEY` 加密已保存的秘密值。从面板 `.dmp` 恢复这些凭据时，必须能取得同一密钥。

**位置：VPS，以配置好的管理员身份运行。**

```bash
sudo grep '^APP_KEY=' /data/coolify/source/.env
```

将完整的 `APP_KEY=...` 行复制到 VPS 之外的密码管理器或其他受保护的存储中。

`APP_KEY` 是秘密值。上面的命令只用于将其转存到密码管理器。不要将输出粘贴到工单、聊天、公开日志或截图中。提供核验材料时遮盖密钥值。

不要将它写入 Git、作为明文对象上传到 B2，或只留在 VPS 上。

## 8. 配置 Solo VPS 的 B2 仓库

Coolify 的数据库备份与 restic 的文件快照各自运行。接下来使用同一个私有存储桶来存储加密的文件快照。

**位置：VPS，以配置好的管理员身份运行。**

```bash
cd ~/solo-vps
nano ~/.local/share/solo-vps/config/config.yml
```

文件中已有 `backup` 小节。**修改已有的 `backup.repository`，不要再添加一个顶层 `backup:` 键。**

```yaml
backup:
  repository:
    endpoint: https://s3.<REGION>.backblazeb2.com
    bucket: <BUCKET_NAME>
    prefix: solo-vps
    region: <REGION>
```

使用 Backblaze 存储桶显示的准确端点及区域。

保存文件，然后运行以下命令。

```bash
make check-backup-policy
make backup-tooling
make verify-backup-tooling
make backup-readiness
```

`backup-readiness` 检查本地备份范围和策略，不会写入 B2。

## 9. 在工作电脑上准备 restic 凭据

复用第 3 章已验证的 age 私钥。无需生成新密钥。

**Windows PowerShell：在工作电脑的 `solo-vps` 目录中运行。**

```powershell
.\scripts\windows\init-sops-policy.ps1
.\scripts\windows\init-backup-secrets.ps1
.\scripts\windows\test-backup-secrets.ps1
```

`init-backup-secrets.ps1` 会询问以下信息。

- Access Key ID：填入 Backblaze 的 `keyID`。
- Secret Access Key：填入 Backblaze 的 `applicationKey`。
- 是否使用会话令牌：普通 Backblaze B2 输入 `N`。

创建新的加密文件时，工具会自动生成 restic 密码。如果已有仓库，请使用原加密文件和配套的 age 私钥。新密码无法打开既有仓库。

将运行凭据下发到 VPS。

```powershell
$ServerIp = 'YOUR_SERVER_IP'
$AdminUser = 'YOUR_ADMIN_USER'
.\scripts\windows\push-backup-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

在 Linux 工作电脑上，使用 [SOPS 和备份凭据命令](../backups-restic.md)。

**位置：VPS，以配置好的管理员身份运行。**

```bash
cd ~/solo-vps
make verify-backup-credentials
```

检查应成功完成，输出不应包含秘密值。

## 10. 接入 restic 仓库并创建首个快照

**位置：VPS，以配置好的管理员身份运行。**

```bash
make backup-runtime
make verify-backup-runtime
```

根据仓库是否已存在，**只选择一条命令**。

仓库确实还不存在时，执行初始化。

```bash
make backup-repository-init
```

看到 `PASS restic repository initialized` 后，直接创建快照即可，无需执行 `backup-repository-adopt`。

如果仓库已存在，并且已准备好它原有的凭据及密码，请改用以下命令。

```bash
make backup-repository-adopt
```

初始化或接入成功后，创建并检查快照。

```bash
make backup-now
make backup-status
```

现在 B2 中应有以 `solo-vps/<server-hostname>/` 为前缀的 restic 仓库。仓库中的对象由 restic 管理。

两种备份使用同一个桶下的不同路径。

```text
data/coolify/backups/...              Coolify：PostgreSQL 和控制平面备份
solo-vps/<hostname>/config            restic 仓库元数据
solo-vps/<hostname>/{data,index,keys,locks,snapshots}
                                      restic 内部对象
```

请勿在 Backblaze 界面中单独删除 `config`、`data`、`index`、`keys`、`locks` 或 `snapshots` 对象。通过 Solo VPS 和 restic 命令管理仓库。

## 11. 实际恢复一次 restic 快照

运行恢复测试，确认快照可以恢复。

```bash
make backup-restore-test
```

Solo VPS 将最新快照恢复到 `/var/tmp` 下的私有临时目录，检查 `/data/coolify` 的恢复范围，再删除测试目录。

预期看到以下输出。

```text
PASS Solo VPS filesystem recovery-material restore test
```

测试会保留运行中的 Coolify 安装不变。

## 12. 启用 restic 每日备份

恢复测试通过后，启用定时器。

```bash
make backup-schedule-enable
```

检查定时器及下次执行时间。

```bash
systemctl list-timers solo-vps-backup.timer --no-pager
```

默认每日约 `03:15` 执行，并附加一段较短的随机延迟。

## 13. 单独备份 age 私钥

SOPS 加密的 `backup.enc.yaml` 含存储凭据和 restic 密码。只有对应的 age 私钥可以打开它。

Windows 上的密钥位置如下。

```text
%USERPROFILE%\.config\solo-vps\age-key.txt
```

将**加密的副本保存在 VPS 和日常工作电脑之外**，例如加密的密码管理器附件或加密的移动存储设备。

验证此步骤时无需打印私钥。请将它保存在 Git 和 B2 明文对象之外。

## 现有恢复材料

| 丢失的内容 | 恢复材料 |
| --- | --- |
| 应用 PostgreSQL 数据 | B2 中的 Coolify `.dmp` |
| Coolify 项目、设置和历史 | B2 中的 Coolify 实例 `.dmp`，以及已保存的 `APP_KEY` |
| 所需的 `/data/coolify` 文件 | B2 中加密的 restic 仓库 |
| restic 和 S3 凭据 | SOPS 加密的 `backup.enc.yaml` 和单独保存的 age 私钥 |
| 应用源码或镜像 | Git 仓库或已发布的镜像 |

运行中的 PostgreSQL 目录不在 restic 原始文件备份范围内。使用已单独验证过的 Coolify 逻辑备份来恢复数据库。

整台 VPS 丢失后的恢复需要另一台主机。请在独立的临时 VPS 上完成演练，避免更改当前工作服务器。

**完成条件。** B2 中的 PostgreSQL 备份已直接恢复到空的测试数据库，或下载后按文件导入流程成功恢复；B2 中有 Coolify 实例备份；`make backup-restore-test` 已通过；restic 每日定时器已启用。

## 其他 S3 服务商

本章使用 Backblaze B2。如果你的账户或地区无法使用它，可选用其他兼容 S3 的服务商，使用私有存储桶、仅限该桶的凭据，并确保服务商的存储不受 VPS 故障影响。

[配置 Cloudflare R2](../backup-storage-cloudflare-r2.md)
