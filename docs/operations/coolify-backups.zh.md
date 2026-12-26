# 备份 Coolify：本地归档或导出到工作电脑

更新主机或准备迁移前，请为 Coolify 控制平面保存一份加密副本。归档包括实例数据库转储、Coolify 配置、SSH 密钥、代理配置及证书、操作者配置和清单，以及平台元数据。清单为每个文件记录一项 SHA-256。

备份期间暂停部署、升级及设置变更。数据库与文件系统分别采集。请为应用 PostgreSQL 数据库和持久卷配置独立的备份流程。 [PostgreSQL 备份](postgresql-backups.md) · [异地备份](offsite-backups.md)

随归档记录 Coolify 的准确版本。如果使用 [Stable](updates.md)，请单独保存主机上的操作日志和更新回执，并保留经过验证的更新前备份。在同版本的替代主机上单独演练恢复。

## 选择归档的保存位置

| 命令 | 运行位置 | 结果 |
| --- | --- | --- |
| `make coolify-backup-local` | VPS，以现有管理员身份运行 | 本地 `.tar.gz.age`，无需下载，也无需私钥 |
| `make coolify-backup-export` | Linux 或 WSL 工作电脑 | 下载 `.tar.gz.age`，并在本机验证解密 |

两个命令共用一把非阻塞采集锁。它们会检查转储、归档内容及进程退出码，最后一次性以最终名称保存文件。已有文件不会被覆盖或清理。运行前确认平台正常，且没有尚未完成的安装或升级操作。

## 在 VPS 上创建本地备份

### 一次性准备

将 age 私钥留在工作电脑上。从工作电脑上现有的公开 SOPS 接收者文件，或从生成 age 密钥时的输出，取得**接收者公钥**（`age1...`）。不要在 VPS 上生成新密钥或向它复制 `age-key.txt`。

在 VPS 上，以现有管理员身份进入 `~/solo-vps`。

```bash
make coolify-backup-local-prepare SOPS_AGE_RECIPIENT=age1YOUR_PUBLIC_RECIPIENT
```

此命令复用现有的公开 SOPS 策略和接收者文件，安装并检查固定版本的 age 工具。无需配置 S3 或 restic。如果发现已有不同的接收者，命令会保留原值。请先核对当前密钥，再按已有换钥流程操作。使用自定义控制端路径时，传入与当前安装相同的 `SOLO_VPS_DATA_DIR`。

### 创建归档

```bash
make coolify-backup-local
```

命令会输出路径和密文的 SHA-256。默认保存在当前管理员的外部数据目录 `~/.local/share/solo-vps/backups/` 下。文件名含时间戳，权限为 `0600`。只有采集器使用非交互式 sudo。运行 Make 命令时不要加 `sudo`。

服务器在**加密前**检查明文转储、归档和输出流。服务器只有接收者公钥，无法解密结果。将副本保存到主机之外后，用独立保存的私钥验证解密。可以进一步在隔离数据库中测试转储恢复。单独保管私钥，丢失后将无法读取这些备份。

如果需要指定新文件名，使用 `COOLIFY_BACKUP_OUTPUT=/protected/path/backup.tar.gz.age`，将路径设在源代码目录之外。

### Windows PowerShell（无需 WSL）

Make 和加密工具在 Linux 上运行。可以在 Windows PowerShell 中，通过 OpenSSH 使用现有管理员密钥和已核验的主机密钥**远程运行 VPS 命令**，然后使用原生 SCP 下载密文。

```powershell
ssh ops@203.0.113.10 'cd ~/solo-vps && make coolify-backup-local'
scp 'ops@203.0.113.10:/home/ops/.local/share/solo-vps/backups/EXACT_FILE.tar.gz.age' "$env:USERPROFILE\solo-vps-backups\"
```

使用命令输出的准确文件名，并提前创建本机目标目录。age 私钥留在 Windows 上。此方法通过 SSH 和 SCP 调用 Linux 上的命令。

### 按需设置定时备份

第一次备份成功并已在主机之外验证后，管理员可以在**自己的** `crontab -e` 中添加以下示例，每六小时执行一次。

```cron
0 */6 * * * /usr/bin/make -C /home/ops/solo-vps coolify-backup-local >> /home/ops/.local/share/solo-vps/backups/cron.log 2>&1
```

按实际情况调整路径和间隔。定时任务需要手动启用。请为本地归档安排异地副本和保留期限。本命令不会删除旧备份。前一个采集还未完成时，第二次运行会失败。

## 从 Linux 或 WSL 导出到工作电脑

使用现有管理员 SSH 密钥、已核验的 `known_hosts` 和非交互式 sudo。工作电脑须有 `~/.config/solo-vps/age-key.txt` 或通过 `AGE_KEY_FILE` 指定的私钥。先运行一次 `make secrets-tools` 安装固定版本的加密工具。命令通过 SSH 发送临时采集器，无需在 VPS 上另行安装本功能的源码。

如果现有清单只有一台主机，运行以下命令。

```bash
make coolify-backup-export
```

如果控制端本身就在 VPS 上，可直接指定连接地址，无需维护第二份清单。

```bash
make coolify-backup-export BACKUP_VPS_HOST=203.0.113.10 BACKUP_VPS_USER=ops
```

远端默认路径是 `/home/<admin>/solo-vps` 和 `/home/<admin>/.local/share/solo-vps`。自定义路径时使用 `COOLIFY_BACKUP_REMOTE_SOURCE` 和 `COOLIFY_BACKUP_REMOTE_DATA_DIR`。通过清单连接时，只支持直连一台主机，可指定端口及私钥路径，不能使用继承或自定义连接设置。显式指定私钥时，使用 `BACKUP_SSH_IDENTITY_FILE`。

从 WSL 直接保存到 Windows 时，使用以下命令。

```bash
make coolify-backup-export \
  BACKUP_VPS_HOST=203.0.113.10 BACKUP_VPS_USER=ops \
  AGE_KEY_FILE=/mnt/c/Users/YOUR_USER/.config/solo-vps/age-key.txt \
  COOLIFY_BACKUP_OUTPUT=/mnt/c/Users/YOUR_USER/solo-vps-backups/pre-update.tar.gz.age
```

**文件已下载。** 导出工具会先在本机验证解密、整个输出流的 SHA-256 及清单中每个文件，再发布最终文件名。明文归档不会写入工作电脑的磁盘。

## 故障处理和恢复范围

如果采集停止，先查看错误，确认是否还有采集、部署或升级在运行。连接断开后，先检查最终文件是否已生成，再重新采集。异常终止可能留下私有暂存目录或 `.partial` 文件。重试时使用新文件名，并保留先前的备份和升级检查点。

导出成功表示密文可解密，且内容与清单匹配。要验证完整恢复，请在独立主机上恢复同版 Coolify 并检查面板，再另行恢复并验证应用数据。 [恢复流程](../disaster-recovery.md) · [升级后的恢复限制](../upgrades.md#rollback-and-recovery)
