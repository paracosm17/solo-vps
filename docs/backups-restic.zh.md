# 使用 restic 备份 Solo VPS

使用 restic 将恢复 Coolify 所需的文件保存到兼容 S3 的存储中。异地存储无需第二台 VPS。[第 6 章：异地备份](operations/offsite-backups.md)介绍数据库单独备份及恢复验证。接入其他存储服务或维护现有 restic 仓库时，可查阅本页。

新的 v2 配置会单独保存 [CPU 和内存历史](charts.md#backup)。请检查 `chart-list` 和 `restore-charts`。`CORE_SAVED_CHARTS_MISSING` 表示核心快照存在，但图表不完整。现有 v1 配置需要显式迁移。

<a id="v200"></a>

<a id="v210"></a>
<a id="v211"></a>
<a id="v220"></a>
<a id="v230"></a>

## v2.4.0 向导

在控制端打开经过核验的完整项目副本。运行 `bin/solo-vps backup` 进入交互流程，也可以直接传入选项预览方案。

```bash
bin/solo-vps backup --repository existing --schedule daily --postgres --uploads --json
```

退出码 0 表示方案已生成。检查异地存储、下文的配置、单独保存的密钥、Coolify 数据库和应用备份。按第 3 节在工作电脑上准备并下发运行凭据。向导不会收集凭据。两个应用选项只增加需要操作者自行完成的检查。PostgreSQL 继续使用 Coolify 的备份计划，上传文件另行备份。

如需试运行，请在 VPS 上以配置好的管理员身份使用完整项目副本，确认清单指向这台 VPS，并在整个过程中由一人操作。新建空仓库时明确选用 `new`。可正常打开的现有仓库选用 `existing`。希望保留手动执行时选用 `manual`。

```bash
bin/solo-vps backup --repository existing --schedule daily --postgres --uploads --run
```

核对方案后，再输入提示要求的确认语句。向导会安装 restic 和运行文件、连接存储、写入快照、检查时效和完整性，再按快照的完整 ID 恢复到临时目录。通过恢复验证后才能启用每日备份。向导会在安装前和修改策略前检查运行中的单元和启用的定时器。它不会禁用定时器或开启清理。并行管理可能导致检查结果失效。

退出码为 2 时，检查停止的步骤。连接丢失后，先检查 systemd 单元和仓库，再决定是否重试。仓库成功创建后不要再次初始化。如果定时器已启用，运行 `make verify-backup-runtime` 和 `make backup-status`。正式依赖备份之前，单独验证数据库和上传文件可恢复。

## restic 备份的文件范围

默认从以下目录备份。

```text
/data/coolify
```

以下目录除外。

```text
/data/coolify/ssh/mux
/data/coolify/databases
/data/coolify/backups
```

v2 配置还会排除 `/data/coolify/sentinel`。启用历史后，同一快照中单独的 `/run/solo-vps-charts/capture-…/` 目录会包含 `host.sqlite` 和已注册传感器的文件。v1 配置保留原路径集合。按[恢复步骤](charts.md#restore)核验首份完整快照。

**这些文件用于恢复 Coolify 的文件和控制平面。** 应用数据需要单独备份。

应用 PostgreSQL 使用独立的逻辑备份。应用的持久卷需要按各自的数据特性制定备份流程。

## 准备工作

启用备份前，请准备以下条件。

- 兼容 S3 的存储桶，且其可用性独立于 VPS。
- 仅授权访问该存储桶的凭据。
- 工作电脑上的 age 私钥和 SOPS 策略。
- Solo VPS 配置中的非敏感仓库地址信息。
- 经验证可用的管理员连接。

如果暂时没有外部存储，可以继续使用平台，稍后再配置备份。在此期间，VPS 丢失后的恢复材料不完整。

默认示例使用 [Backblaze B2](backup-storage-backblaze-b2.md)，也可以使用 [Cloudflare R2](backup-storage-cloudflare-r2.md)。

## 1. 填写仓库地址信息

**位置：Solo VPS 持久配置文件**

```yaml
backup:
  repository:
    endpoint: https://s3.example.com
    bucket: solo-vps-backups
    prefix: solo-vps
    region: us-east-1
```

这些字段可以公开。凭据请另行保存。

Solo VPS 根据端点、存储桶、前缀和 `server.hostname` 为每台主机生成实际仓库路径。

## 2. 安装并验证 restic

**位置：VPS 上的 Solo VPS 目录。以配置好的管理员身份运行。**

Solo VPS 当前固定使用 restic `0.19.1`，校验二进制文件的校验和后，将其安装到 `/usr/local/bin/restic`。

```bash
make backup-tooling
make verify-backup-tooling
make backup-readiness
```

`backup-readiness` 只读取本地设置，不连接仓库。

如果发现已安装的 restic 与预期冲突，先确认它由谁管理及需要迁移哪些任务，再决定如何处理。

## 3. 生成加密的备份凭据文件

加密文件包含以下字段。

```text
AWS_ACCESS_KEY_ID
AWS_SECRET_ACCESS_KEY
AWS_SESSION_TOKEN   可选
RESTIC_PASSWORD
```

密文保存在源码目录外的 `backup.enc.yaml` 中。**age 私钥留在工作电脑上。**

### Windows PowerShell

项目通过互联网下载且脚本被拦截时，可执行一次以下命令。

```powershell
Get-ChildItem .\scripts\windows\*.ps1 | Unblock-File
```

初始化或重新检查已保存的公开 SOPS 策略。

```powershell
.\scripts\windows\init-sops-policy.ps1
```

创建并测试加密文件。

```powershell
.\scripts\windows\init-backup-secrets.ps1
.\scripts\windows\test-backup-secrets.ps1
```

通过 SSH 标准输入下发解密后的值。工作电脑上不会生成明文文件。

```powershell
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\push-backup-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

### Linux

```bash
make secrets-tools
make check-secrets-tools
make backup-secrets-init
make backup-secrets-check
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make backup-secrets-push BACKUP_VPS_HOST="$SERVER_IP" BACKUP_VPS_USER="$ADMIN_USER"
```

### 在 VPS 上验证

```bash
make verify-backup-credentials
```

VPS 上的运行凭据文件如下。

```text
/etc/solo-vps/backup/credentials.json
```

只有 root 可以读取此文件。辅助工具验证结构和元数据，执行时不会输出秘密值。

对于已有仓库，请找回原始的 `backup.enc.yaml` 和对应的 age 私钥。重新生成文件会产生不同的 restic 密码。如果无法解密现有文件，先检查私钥和策略。连接失败或密码错误时，不能据此判断仓库为空。

## 4. 安装备份服务

**位置：VPS 上的 Solo VPS 目录。以配置好的管理员身份运行。**

```bash
make backup-runtime
make verify-backup-runtime
```

此操作安装仅 root 可访问的运行文件及 systemd 单元。仓库和快照通过安全检查前不会自动启用定时备份。

## 5. 初始化或接入仓库

**只选择一种方式。**

### 新的空仓库

```bash
make backup-repository-init
```

此命令会写入外部存储。如果发现仓库已经存在并可打开，初始化会失败。

### 已有仓库

```bash
make backup-repository-adopt
```

此命令先确认配置指向可用的 restic 仓库，再让 Solo VPS 使用它。

## 6. 创建首个备份

```bash
make backup
```

`make backup` 创建一个加密快照，再检查仓库和快照时效。

也可以分别运行以下操作。

```bash
make backup-now
make backup-status
make backup-check
```

**预期结果**

最近一个匹配的快照在允许的时间范围内，仓库可以打开，检查顺利完成，输出中没有凭据。

## 7. 验证快照恢复

通过恢复测试，确认快照中的数据可以读回。

```bash
make backup-restore-test
```

测试将最近一个匹配快照还原到 `/var/tmp` 下的私有临时目录，检查恢复范围，再删除测试目录。运行中的 `/data/coolify` 不会被覆盖。

在原 VPS 丢失时，请使用另一条分阶段恢复流程。该流程会保留临时目录中的恢复材料，供替代主机下一步使用。 [从丢失的 VPS 恢复](disaster-recovery.md)

## 8. 通过验证后启用定时备份

确认仓库可访问、快照未过期且恢复验证成功后，启用定时器。

```bash
make backup-schedule-enable
```

默认每日约 `03:15` 运行，另有随机延迟。

在启用会删除快照的维护任务前，查看保留策略的试运行结果。

```bash
make backup-retention-plan
```

仅在核对试运行结果后执行。

```bash
BACKUP_RETENTION_CONFIRM=I_HAVE_REVIEWED_THE_BACKUP_RETENTION_PLAN \
make backup-maintenance-schedule-enable
```

快照保留和空间清理作为独立任务运行。

## 凭据和恢复安全

- 存储凭据及 restic 密码保存在公开配置之外。
- 正式使用的 age 私钥留在工作电脑上。
- VPS 只接收运行所需的凭据，且只有 root 可读取。
- restic 凭据不通过命令行参数传递。
- `/var/lib/docker` 和 `/var/lib/postgresql` 不属于原始文件备份范围。
- 恢复的 restic 文件先存放在独立目录，不能直接覆盖新安装的 Coolify。

## 仍需单独保留的资料

另外准备以下恢复材料。

- Coolify 实例数据库备份。
- 应用 PostgreSQL 的逻辑备份。
- 用于重新部署的 Git 提交和按摘要固定的 GHCR 镜像。
- 存放在 VPS 之外的恢复包。
- 重要持久卷各自的备份及恢复步骤。

[数据库备份](database-backups.md) · [从丢失的 VPS 恢复](disaster-recovery.md)
