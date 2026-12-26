# 4. 备份和恢复 PostgreSQL

在 Coolify 中创建 PostgreSQL 本地备份，将它恢复到新数据库，再检查数据行。读回的记录会表明数据库恢复到了哪个时间点。

本地备份可用于处理误删及应用变更失败。备份和源数据库仍在同一台 VPS 上，服务器丢失时两者都可能丢失。完成本章后，按[异地备份指南](offsite-backups.md)保存独立副本。

<div class="solo-delivery-flow" role="list" aria-label="如何验证 PostgreSQL 备份">
  <div role="listitem"><span>1</span><div><strong>PostgreSQL · VPS</strong><p>写入一条容易辨认的测试记录。</p></div></div>
  <div role="listitem"><span>2</span><div><strong>Coolify 备份 · VPS</strong><p>由 Coolify 生成逻辑备份并保留本地副本。</p></div></div>
  <div role="listitem"><span>3</span><div><strong>独立的 PostgreSQL 数据库 · VPS</strong><p>恢复到临时空库并验证数据。</p></div></div>
</div>

## 准备工作

需要第 1 章中已经运行的 Coolify。初次演练请使用独立的临时库，**不要对生产数据库执行恢复**。

如果应用还未使用 PostgreSQL，可以专门为本章创建临时数据库。整个演练可在 Coolify 内完成，无需公开数据库端口。

示例使用两个资源。

- `solo-vps-db-demo`：源测试数据库。
- `solo-vps-db-restore`：用于恢复备份的独立数据库。

演练完成后，可以删除第二个资源。

## 1. 创建测试 PostgreSQL 数据库

**位置：Coolify。**

1. 打开示例应用所在的项目和环境。
2. 在该环境打开新增资源菜单，从 **Databases** 选择 **PostgreSQL**。
3. 选择与示例应用相同的服务器和目标位置。
4. 使用标准 PostgreSQL，无需安装额外扩展。记录所选**主版本**，以便恢复端选择相同版本。
5. 将资源命名为 `solo-vps-db-demo`。
6. 保持数据库的公网访问关闭。
7. 点击 **Start**，等待状态变为 **Running/Healthy**。

Coolify 为数据库分配独立的持久卷。正常替换容器时，卷中的数据会保留。若数据被删，仍需备份才能找回。 [Coolify 的 PostgreSQL 指南](https://coolify.io/docs/databases/postgresql)

## 2. 写入已知测试数据

打开 `solo-vps-db-demo` 的 **Terminal**。如果资源上没有该标签页，请打开侧栏的 **Terminal**，选择对应的 PostgreSQL 容器。

运行以下命令。

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "CREATE TABLE IF NOT EXISTS solo_vps_backup_probe (id integer PRIMARY KEY, value text NOT NULL); TRUNCATE solo_vps_backup_probe; INSERT INTO solo_vps_backup_probe VALUES (1, 'before-backup'); SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

预期输出如下。

```text
1|before-backup
```

稍后我们会在备份后改动源数据库，并用这条记录验证恢复后的副本仍处于 `before-backup` 状态。

## 3. 配置本地备份计划

打开 `solo-vps-db-demo → Backups`，点击 **Scheduled Backups** 旁的 **Add**。

首次演练使用以下设置。

| 设置 | 值 |
| --- | --- |
| Frequency | `daily` |
| Enabled | 开启 |
| S3 | 关闭 |
| Disable Local Backup | 如有此选项，保持关闭 |
| Number of backups to keep | `7` |
| Days to keep backups | `0` |
| Maximum storage (GB) | `0` |
| Timeout | 保持默认值 `3600` |

天数或空间设为 `0` 表示不对这一项设限。本例仅按份数保留最近七个本地副本。

如果要备份本资源配置的 PostgreSQL 数据库，将数据库选择框留空。本次演练保持 **Backup All Databases** 关闭。

保存计划。Coolify 会通过 `pg_dump` 生成 PostgreSQL 备份，并将本地文件保存到 `/data/coolify/backups`。具体文件路径以对应的执行详情为准。 [Coolify 的计划和保留字段说明](https://coolify.io/docs/databases/backups)

## 4. 立即创建备份

在刚创建的计划中点击 **Backup Now**。

等待新的执行完成，打开详情并确认以下信息。

- 状态为 **Success**。
- 文件大小大于 `0`。
- 列出的是预期数据库。
- **Local Storage** 可用。
- 本次只测试本地备份，S3 保持关闭。

点击 **Download**，将备份保存到工作电脑，供后面的独立恢复测试使用。本章之后再设置完整的异地备份流程。

**执行失败或文件大小为零时，先排查问题再继续。**

## 5. 备份后更改源数据库

回到 `solo-vps-db-demo` 的 **Terminal**，运行以下命令。

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "INSERT INTO solo_vps_backup_probe VALUES (2, 'after-backup'); SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

预期返回两行。

```text
1|before-backup
2|after-backup
```

第二行是在备份后写入的。这样可以根据恢复后的查询结果，判断读回的是已保存的备份状态。

## 6. 创建独立的恢复数据库

按第 1 步的方法创建第二个 **PostgreSQL** 资源。

- 资源名称为 `solo-vps-db-restore`。
- 使用相同的服务器和目标位置。
- 使用相同的 PostgreSQL **主版本**。
- 不发布公网端口。

启动资源并等待 **Running/Healthy**。测试表应由恢复流程创建。

## 7. 恢复已下载的备份

在 Coolify 4.7.10 中打开 **solo-vps-db-restore → Backups → Import backup**。选择文件之前，核对当前资源名称。

1. 在 **Backup contents** 下选择 **Backup contains one database**。保持 **Replace objects that already exist** 和 **Keep owners and privileges** 关闭。
2. 选择 **File**，上传第 4 步下载的归档，等待显示其文件名和大于零的大小。
3. 点击 **Restore from file**，在确认对话框核对目标是临时恢复资源。
4. 等待 **Database Restore Output** 完成。发现错误时先停止。若失败的导入已写入对象，下次请改用新建的空库。

早期版本的 Coolify 可能使用 **Configuration → Import Backup**，并将最后的操作标为 **Restore Database from File**。 [Coolify 数据库恢复参考](https://coolify.io/docs/databases/restore)

## 8. 验证恢复的数据

打开 `solo-vps-db-restore` 的 **Terminal** 并运行查询。

```bash
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h 127.0.0.1 \
  -U "$POSTGRES_USER" \
  -d "$POSTGRES_DB" \
  -v ON_ERROR_STOP=1 \
  -Atc "SELECT id, value FROM solo_vps_backup_probe ORDER BY id;"
```

预期结果如下。

```text
1|before-backup
```

`2|after-backup` 是备份之后写入的，所以恢复库中应没有这一行。

同时查询源数据库 `solo-vps-db-demo`，它仍应返回两行。对比结果可以证实备份含有实际数据，并已恢复到预期时间点。

## 故障排查

| 现象 | 检查方法 |
| --- | --- |
| 点击 **Backup Now** 未产生新记录 | 确认 PostgreSQL 已运行，核对计划和备份范围。 |
| 执行返回 **Failed** | 打开该次执行的错误详情，检查资源凭据和超时时间。 |
| `/data/coolify/backups/...` 下出现 `Permission denied` | 在 VPS 的 `~/solo-vps` 中执行 `make coolify` 和 `make verify-coolify`，然后重试 **Backup Now**。避免手动对 `/data/coolify` 递归执行 `chmod` 或 `chown`。 |
| 备份显示 **Success**，但未显示 **Local Storage** | 确认 **Disable Local Backup** 已关闭。 |
| 恢复不接受该文件 | 确认文件为 PostgreSQL 归档，且目标数据库使用兼容的主版本。 |
| `pg_restore` 报告对象已存在 | 使用新的独立空库作为恢复目标。 |
| 恢复后找不到测试表 | 查看计划备份的是哪个数据库，以及该 **Terminal** 使用的 `$POSTGRES_DB`。 |
| 恢复库中有 `after-backup` | 检查是否选了更新的备份，或是在第二次写入后才点击 **Backup Now**。 |

演练过程中保留源数据库，并在独立资源中恢复。

## 本地恢复已验证

如果数据库是应用的一部分，请保持计划启用。定期检查 **Executions**，在数据库架构有重要变化后，重新在独立数据库中演练恢复。

本地副本与源库位于同一 VPS。磁盘或服务器丢失时可能失去两者，因此重要数据需要保存在 VPS 之外。

**下一步：** 进入[第 5 章：外部可用性告警](external-uptime.md)，之后再配置异地备份和 VPS 丢失后的恢复。
