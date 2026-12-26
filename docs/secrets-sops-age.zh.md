# 使用 SOPS 和 age 管理基础设施凭据

在准备备份和监控凭据的工作站上安装 SOPS 和 age。将 age 私钥保存在工作站上，并另存一份受保护的备份。对应的接收者公钥和 SOPS 策略可以与加密文件一起保存。将某项功能所需的凭据安装到 VPS 时，服务器只保存该功能运行所需的值，文件仅 root 可读。

应用运行时的密钥在 Coolify 中设置，CI 凭据在 GitHub 中设置。

## SOPS 保护哪些内容

当前支持以下加密凭据文件。

```text
backup.enc.yaml           restic/S3 runtime credentials
observability.enc.yaml    Grafana Cloud Logs credentials
metrics.enc.yaml          Grafana Cloud Metrics credentials
```

可以根据自己的备份策略保存密文、接收者公钥和策略元数据。若丢失 age 私钥的所有副本，就无法恢复密文中的数据。

## Windows 工作站 {#windows-workstation}

如果 PowerShell 阻止运行从互联网下载的项目脚本，仅解除对以下辅助脚本的限制。

```powershell
Get-ChildItem .\scripts\windows\*.ps1 | Unblock-File
```

这会移除指定脚本的互联网来源标记，保留 PowerShell 的执行策略。使用 `RemoteSigned` 即可，无需改为 `Unrestricted`。如果脚本仍然受限，运行 `Get-ExecutionPolicy -List`。组织设置的 `MachinePolicy` 或 `UserPolicy` 可能覆盖本地设置，需要由组织管理员处理。

安装项目指定的工具。安装程序会核对校验和。

```powershell
.\scripts\windows\install-secrets-tools.ps1
```

准备生产环境的 age 身份文件。

```powershell
.\scripts\windows\new-age-key.ps1
```

重复执行时，脚本会检查并保留已有的密钥。脚本还会设置文件和目录的 NTFS 访问控制列表，仅允许当前用户、`SYSTEM` 和本地管理员访问。

私钥文件位于以下路径。

```text
%USERPROFILE%\.config\solo-vps\age-key.txt
```

将私钥备份到自己控制的安全位置。不要提交到 Git，也不要复制到 VPS。

初始化供后续使用的公开 SOPS 策略。

```powershell
.\scripts\windows\init-sops-policy.ps1
```

生成的公开策略和接收者信息位于仓库之外的 `%LOCALAPPDATA%\solo-vps\state\sops\`。用同一密钥重复运行是安全的。如果还留有另一把密钥的状态，脚本会显示两个接收者和加密文件数量。需要读取旧凭据时，请找回原私钥。

如果你明确要重新配置，且只需要清空当前状态，可以使用 `-StartFresh`。脚本将策略和 `*.enc.yaml` 文件移动到 `%LOCALAPPDATA%\solo-vps\archive\workstation-secrets\<timestamp>\`，保留当前私钥。

用不含敏感信息的临时数据测试生产密钥。

```powershell
.\scripts\windows\test-age-key.ps1
```

## Linux 工作站 {#linux-workstation}

在 Linux 工作站上进入 Solo VPS 源码目录，安装并检查指定版本的工具。

```bash
make secrets-tools
make check-secrets-tools
python3 scripts/secrets_toolchain.py paths --manifest tools/secrets-toolchain.json
```

在最后一条命令输出的 `age-keygen=` 行找到 Linux 版 `age-keygen` 的路径。执行以下命令时输入该路径。如果已有生产身份文件，直接沿用。否则命令会创建仅所有者可访问的身份文件。

```bash
read -r -p 'Pinned age-keygen path: ' AGE_KEYGEN_BIN
AGE_IDENTITY_FILE="$HOME/.config/solo-vps/age-key.txt"
install -d -m 700 "$HOME/.config/solo-vps"
if [ ! -e "$AGE_IDENTITY_FILE" ]; then
  (umask 077 && "$AGE_KEYGEN_BIN" -o "$AGE_IDENTITY_FILE")
fi
```

从私钥导出接收者公钥并初始化策略。命令成功后才能创建加密的凭据文件。

```bash
AGE_RECIPIENT=$("$AGE_KEYGEN_BIN" -y "$AGE_IDENTITY_FILE") &&
  make init-sops-policy SOPS_AGE_RECIPIENT="$AGE_RECIPIENT"
```

手动使用 SOPS 时，把 `SOPS_AGE_KEY_FILE` 设为身份文件路径，并用 `make paths` 查找策略文件。请另行保存一份受保护的私钥备份。

## 确认 VPS 上没有私钥

**在 VPS 上以受管管理员身份执行。**

```bash
make verify-vps-secrets-boundary
```

此检查为只读操作，仅检查受管管理员和 root 的标准 Solo VPS 及 SOPS 密钥路径。它不会扫描其他文件或删除任何内容。

预期结果如下。

```text
production age private identity on VPS: absent
```

## 备份凭据

在工作站创建并检查加密文件 `backup.enc.yaml`。通过 SSH 标准输入将解密后的运行时凭据传到 VPS。

在 Linux 上执行以下命令。

```bash
make backup-secrets-init
make backup-secrets-check
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make backup-secrets-push BACKUP_VPS_HOST="$SERVER_IP" BACKUP_VPS_USER="$ADMIN_USER"
```

在 Windows 上执行以下命令。

```powershell
.\scripts\windows\init-backup-secrets.ps1
.\scripts\windows\test-backup-secrets.ps1
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\push-backup-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

**age 私钥始终保留在工作站上。** 详见 [restic 异地备份](backups-restic.md)。

## Grafana Cloud 凭据

如果启用了历史日志功能，请使用 `observability.enc.yaml` 保存加密的 Grafana Cloud 凭据。

在 Linux 上执行以下命令。

```bash
make observability-secrets-init
make observability-secrets-check
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make observability-secrets-push OBSERVABILITY_VPS_HOST="$SERVER_IP" OBSERVABILITY_VPS_USER="$ADMIN_USER"
```

在 Windows 上执行以下命令。

```powershell
.\scripts\windows\init-observability-secrets.ps1
.\scripts\windows\test-observability-secrets.ps1
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\push-observability-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

后续步骤见[日志采集与查询](operations/observability.md)。

## 仓库策略

公开仓库仅包含模板、占位符和示例公钥，例如 `.sops.yaml.example`。不要向上游提交自己的接收者公钥、加密的个人基础设施状态或私钥。

SOPS 保护静态文件。将服务运行所需的凭据安装到 VPS 之后，服务器上的 `root` 仍能读取它们。

## 恢复所需的密钥

至少保留一份受保护的工作站 age 私钥备份。灾难恢复时，可以从恢复包或异地副本中取回加密的凭据文件。只有对应的私钥才能解密这些文件。
