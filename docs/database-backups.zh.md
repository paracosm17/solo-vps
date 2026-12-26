# 备份和恢复 PostgreSQL

Coolify 为它管理的 PostgreSQL 数据库定时创建逻辑备份。先[恢复本地副本](operations/postgresql-backups.md)，再[恢复异地副本](operations/offsite-backups.md)。本页介绍如何检查归档、通过脚本演练恢复，以及 Coolify API 工具的使用限制。

## 职责分工

Coolify 负责备份计划和逻辑转储。Solo VPS 的 **Coolify API 工具**通过回环地址管理一项明确选定的计划。定时转储仍由 Coolify 执行。

> **备份 API 工具。** 当前版本尚未验证通过 API 接管计划时能否确认目标存储。请使用 [Coolify 界面和直接恢复流程](operations/offsite-backups.md)。如果 API 响应无法确认存储身份，工具会停止。

```text
Coolify
  → 创建并管理数据库
  → 使用 pg_dump 创建自定义格式备份
  → 按计划备份并上传到 S3

Solo VPS
  → 提供建议的计划和保留策略
  → 通过回环地址管理并验证指定的备份计划
  → 检查归档结构
  → 检查临时恢复目标
  → 通过只读查询验证应用数据
```

## 默认策略

当前建议的初始值如下。

```text
执行频率：  每日（daily）
S3 副本：   启用
本地份数：  2
S3 保留期： 30 天
备份时效：  36 小时
```

备份执行后，还需到外部存储确认实际对象。

## 通过 Coolify API 查看计划

工具仅连接私有 Coolify API（`127.0.0.1:8000` 或经过核验的本地端口转发地址）。通过环境变量提供 API 令牌。

先生成不会修改配置的计划。

```bash
read -r -p 'Coolify database resource UUID: ' DATABASE_UUID
read -r -p 'Coolify S3 storage UUID: ' STORAGE_UUID
read -r -p 'PostgreSQL database name: ' DATABASE_NAME
make database-backup-plan \
  DATABASE_BACKUP_DATABASE_UUID="$DATABASE_UUID" \
  DATABASE_BACKUP_S3_STORAGE_UUID="$STORAGE_UUID" \
  DATABASE_BACKUP_DATABASES="$DATABASE_NAME"
```

数据库已有计划时，先检查并接入现有计划。修改配置或触发备份时，需要按 Makefile 要求显式确认。

Solo VPS 管理的计划 UUID 存在源码目录之外的控制端状态中。

## 执行并验证实际备份

在已安装的 Coolify 中打开数据库备份计划，点击 **Backup Now**，等待成功完成并确认归档大小大于零。在 **Backup Availability** 中查看 Coolify 是否报告存在 S3 副本。随后到服务商控制台找到该对象，恢复到新建的测试数据库。 [异地备份和恢复](operations/offsite-backups.md)

实验性的 API 验证工具会检查计划策略、执行状态、归档大小、时效以及 Coolify 报告的 S3 上传结果。输出中包含 `S3 object independently verified: no`。仍需在服务商控制台独立核对对象并测试恢复。

## PostgreSQL 归档格式

Coolify 文档给出的 PostgreSQL 备份采用自定义归档格式，恢复时不恢复对象所有权及访问控制列表。可以先检查下载的文件，无需写入数据库。

```bash
make database-restore-inspect DATABASE_RESTORE_ARCHIVE=/path/to/database.dump
```

归档检查只能验证文件结构。

## 在临时数据库中演练恢复

为演练创建独立的数据库。数据库名必须以以下前缀开头。

```text
solo_vps_restore_
```

目标数据库必须为空。通过私有的 `PGPASSFILE` 提供凭据。工具拒绝通过命令行参数传入密码，也不会使用 `PGPASSWORD`。

一次完整的恢复演练包含以下步骤。

```text
确认采用自定义格式的归档
→ 确认目标数据库为空
→ pg_restore
→ 运行一条 SELECT 只读查询验证应用数据
→ 与准确的预期结果比较
```

在 Linux 或 WSL 的 Solo VPS 目录中运行演练，并准备兼容的 `psql` 和 `pg_restore` 客户端。先创建独立的空库，再核对与隔离测试实例的连接。如果主机、端口或用户不是 `127.0.0.1`、`5432` 或 `postgres`，请分别通过 `DATABASE_RESTORE_HOST`、`DATABASE_RESTORE_PORT` 和 `DATABASE_RESTORE_USER` 指定。在私有密码文件中按 PostgreSQL 的 `host:port:database:user:password` 格式填写匹配条目，并将权限设为 `0600`。

使用以下 Make 目标。

下例针对第 4 章的 `solo_vps_backup_probe` 表。验证其他归档时，请换成能检查实际数据的查询，并提供已知的预期结果。

```bash
read -r -p 'Path to the PostgreSQL dump: ' RESTORE_ARCHIVE
read -r -p 'Path to the private PostgreSQL password file: ' RESTORE_PGPASS
make database-restore-exercise \
  DATABASE_RESTORE_ARCHIVE="$RESTORE_ARCHIVE" \
  DATABASE_RESTORE_DATABASE=solo_vps_restore_example \
  DATABASE_RESTORE_PGPASS_FILE="$RESTORE_PGPASS" \
  DATABASE_RESTORE_VERIFY_QUERY='SELECT value FROM solo_vps_backup_probe WHERE id = 1' \
  DATABASE_RESTORE_EXPECT='before-backup' \
  DATABASE_RESTORE_CONFIRM=I_HAVE_VERIFIED_A_DISPOSABLE_POSTGRES_RESTORE_TARGET
```

查询应验证应用实际依赖的数据。演练成功后，在[迁移清单](move.md)中记录归档的 SHA-256 和验证时间。

## 单独备份 Coolify 实例数据库

丢失 VPS 后，还需恢复包含项目、资源和面板设置的 **Coolify 实例数据库备份**。应用的 PostgreSQL 归档另行恢复。

## 应用迁移需要单独验证数据

`Application tests` 和容器镜像回滚不能验证数据库恢复。GitHub Actions 模板另有一项由应用负责的迁移预检。执行不可逆的结构或数据变更前，请准备经过验证的备份恢复方案，或准备后续修复迁移。

## 备份和恢复注意事项

- 应使用 PostgreSQL 逻辑转储，避免用 restic 直接复制运行中数据库的原始目录。
- 使用 Coolify 中已有的数据库定时转储，避免在主机上重复创建计划。
- 将数据库和 S3 密码保存在公开配置之外。
- 仅在私有网络路径上访问备份所需的 Coolify API。
- 通过恢复后的数据验证归档；仅有归档文件或 `pg_restore --list` 输出还不够。
- 演练恢复应使用独立空库，避免使用已有数据的生产库。
