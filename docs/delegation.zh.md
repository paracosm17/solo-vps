# 委托智能体执行一次安全更新

管理员可以把一组已审查的 Ubuntu 或 Debian 安全更新交给智能体。所有者在离线工作站上对具体请求签名。智能体能启动任务、查看结果并在响应丢失后核对记录，不能选择其他软件包或延长授权。

## 适用范围

使用已验证的 **v2.2.0** 完整源码。精简版 CLI 返回 `FULL_SOURCE`。此功能适用于向导安装的 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13（amd64） 单机，目前为实验功能。它沿用 [系统安全更新策略](maintenance.md)，仅支持部分来自可信 `noble-security`、`resolute-security` 或 `trixie-security` 源的候选包。管理员仍需处理其他安全修复。计划使用本地 APT 索引，需自行确认索引时间。

授权不涵盖 Docker、Coolify 更新，重启服务或主机，切换流量或迁移应用。软件包自身的安装脚本可能影响正在运行的服务。Mini 使用[单独的授权流程](mini.md)，不能在其成员上运行单机维护命令。一次只处理一台主机。先用原版本完成未结束的任务。

## 1. 配置执行环境

在 `/opt/solo-vps-agent` 准备经过核验的完整源码。root 拥有该目录，智能体可以读取源码。检查各级父目录、源码和依赖，排除链接、其他用户可写的内容和残留字节码。代码、状态、信任密钥及 Python 环境只能由 root 修改。使用系统可信的 `/usr/bin/python3`、Python APT 绑定、OpenSSH 和 sudo。

为智能体单独创建本地账户，例如 `solo-agent`，UID 须在 1000 至 65533 之间（含两端）。该账户不能有额外 sudo 权限、管理员组权限、Docker 套接字、私有配置、安装凭据或其他主机的 SSH 密钥。检查实际用户组、ACL 和 `sudo -l -U solo-agent`。禁止让不受信任的智能体以管理员身份运行。

所有者在可信工作站保管独立的 Ed25519 签名私钥。通过其他渠道核验指纹，只将单行公钥传到服务器。`owner.pub` 可以省略注释，也可以附加一个不含空格的单词。将 `PUBLIC_KEY` 设为其绝对路径。确认下面三个路径均未使用。任一步失败就停下检查，保留已有配置。

```bash
cd /opt/solo-vps-agent
sudo sh -eu -c '
  for path in /etc/solo-vps-agent /var/lib/solo-vps-agent /etc/sudoers.d/solo-agent
  do
    test ! -e "$path" && test ! -L "$path" || exit 1
  done
  mkdir -m 0700 /etc/solo-vps-agent /var/lib/solo-vps-agent
  install -o root -g root -m 0600 -- "$1" /etc/solo-vps-agent/owner.pub
' init "$PUBLIC_KEY"
sudo visudo -f /etc/sudoers.d/solo-agent
```

在新建的 sudoers 文件中写入以下一行。用 `sudo visudo -c` 检查配置，再验证额外命令和参数均会被拒绝。

```text
solo-agent ALL=(root) NOPASSWD:NOSETENV: /usr/bin/python3 -IB /opt/solo-vps-agent/scripts/maintenance_agent.py status, /usr/bin/python3 -IB /opt/solo-vps-agent/scripts/maintenance_agent.py run
```

## 2. 准备授权

管理员核对软件包版本、下载哈希、系统影响和备份。暂停冲突的操作，独立验证恢复成功，保留可用的带外控制台。

```bash
cd /opt/solo-vps-agent
sudo bin/solo-vps autopilot maintenance plan --json
```

`NO_OP` 表示无需授权。如果得到包含更新的 `PACKAGE_PLAN`，将 `PLAN` 设为审查过的 `plan_id`。示例用到 `jq`，应在生成计划前安装。保护工作目录中的所有文件，并检查每条命令的退出状态。

```bash
umask 077
work=$(mktemp -d)
sudo bin/solo-vps autopilot maintenance request --agent solo-agent \
  --approve-plan "$PLAN" --exclusive --restore-tested --lifetime 900 --json > "$work/request.json"
jq -e '.request_ok and .reason_code == "SIGNATURE_REQUIRED"' "$work/request.json"
jq -cS .request "$work/request.json" > "$work/request"
```

通过经过身份验证的通道只将生成的 `request` 文件发送到工作站。将 `REQUEST` 设为该文件路径，`SIGNING_KEY` 设为专用私钥路径。核对动作、操作编号、代次、智能体 UID、主机、本次启动标识、执行程序、计划哈希、软件包、前置确认和过期时间。将它们与独立记录对照。签名覆盖包括末尾换行在内的原始字节。不要仅根据智能体提供的请求签名。

签名前请独立核实操作系统。以下命令签署两个 Ubuntu 版本的 `ubuntu.install-security-plan`。Debian 13 的 `debian.install-security-plan` 仅需将 `-n solo-vps-ubuntu-v1` 替换为 `-n solo-vps-debian-v1`。操作与系统不符时请拒绝签名。在 Debian 上，后文的手动 `maintenance` 命令使用 `debian` 代替 `ubuntu`。

```bash
jq . "$REQUEST"
ssh-keygen -Y sign -f "$SIGNING_KEY" -n solo-vps-ubuntu-v1 "$REQUEST"
```

将分离签名送回服务器上的 `$work/request.sig`，私钥留在工作站。管理员在原主机上导入授权。

```bash
OP=$(jq -er .request.operation "$work/request.json")
sudo bin/solo-vps autopilot maintenance authorize --operation "$OP" \
  --signature-stdin --json < "$work/request.sig"
sudo bin/solo-vps autopilot maintenance status --json
```

有效期从**生成请求**开始，最长 900 秒。主机会同时检查系统时间和本次启动后的计时。在进入安装阶段之前仍可撤销授权。

```bash
sudo bin/solo-vps autopilot maintenance revoke --operation "$OP" --json
```

成功撤销会阻止进入安装阶段，即使软件包正在下载。如果授权锁被占用，再次查询状态并确认结果。收到 `ALREADY_ADMITTED` 时，请检查同一操作状态中的 `phase`。该操作可能已完成（`DONE`）或已取消（`CANCELLED`）。如果安装程序仍在运行，请等待其完成，然后再次查询状态。

## 3. 以智能体身份执行

```bash
cd /opt/solo-vps-agent
bin/solo-vps autopilot maintenance status --json
bin/solo-vps autopilot maintenance run --json
```

两条命令都返回单个 `solo-vps.delegation.v1` JSON 文档。`status` 读取记录。只有 `run` 可以启动授权任务或核对其结果。主机下载完成后在持有软件包锁的情况下再次核对计划和授权。请求过期、撤销或发生变化时禁止准入。主机写入 `ADMITTED` 后，dpkg 可以在过期后开始或完成安装。中断后，`run` 和 `maintenance resume ubuntu` 核对同一个已委托任务时均返回 `changes=0`。`finish-receipt` 首次成功时只会更新记录，返回 `changes=1`，不会调用 APT。原始软件包清单保留在主机记录中。授权本身不会创建定时任务。由智能体或可信调度器决定调用时间。

| 结果 | 下一步 |
| --- | --- |
| `REQUESTED` | 等待所有者签名或撤销。 |
| `READY` | 在有效期内调用 `run`。 |
| `OPERATION_ACTIVE` | 主机正忙，稍后核对同一操作。 |
| `ADMITTED` | 检查状态。在原启动周期内，`run` 可以验证已有结果。 |
| `CHECKED` | 按 `CHECK_RESERVATION` 核对原预留。若仍有同一预留，管理员核对任务后可通过 `maintenance resume ubuntu` 复核并释放。只有已释放的任务才能用 `finish-receipt` 完成记录。 |
| `PERMIT_EXPIRED`、`NEW_BOOT` 或 `PERMIT_DRIFT` | 停止并请所有者检查记录。先撤销未使用的授权，再生成新请求。 |
| `DONE` 或 `REPEAT` | 查看安装程序的结果。重复调用不会再次安装。 |
| 证据缺失、部分安装或其他拒绝 | 保留日志和授权，请管理员比对两份记录。 |

## 4. 核验并结束授权

管理员比对授权、[维护记录](maintenance.md)和实际版本。

```bash
sudo bin/solo-vps maintenance status --json
sudo bin/solo-vps autopilot maintenance status --json
```

如果主机在释放已验证的任务后重启，但授权仍为 `CHECKED`，管理员可只完成回执记录。核对原操作、软件包日志、安装版本和预留已解除，使用原来的 `OP`。此命令会验证原签名，不调用 APT，不续期，也不检查应用健康状态。记录不一致时请停止。

释放预留后，即使代理账户已删除或执行器已更换，管理员仍可用原公钥和相符的记录验证历史签名。预留解除前保留原执行器。出现 `PERMIT_NOT_DURABLE` 或 `RELEASE_NOT_DURABLE` 时先检查存储和两份记录，切勿重新安装。

```bash
sudo bin/solo-vps autopilot maintenance finish-receipt --operation "$OP" --json
```

只有安装结果为 `SUCCESS` 且版本验证成功，才可以确认完成。即使版本相符也必须检查 `UNKNOWN` 或 `FAILED`。另外从外部验证应用，单独处理必要的重启。状态和重复调用不能证明公网服务健康。超时或响应丢失后，主机可能仍保留操作锁。没有收到响应不能作为再次安装的许可。

如果任务停在 `ARMED`，智能体无权从该阶段安装。管理员需要核对原软件包、任务已停止及主机状态未变，才能按支持的步骤取消。若处于 `INSTALLING` 且仍为旧版或版本混合，需人工检查。禁止删除锁或修改日志来强制重试。

公钥与最新授权记录位于两个受保护的目录。新记录会替换之前的终态记录，需另外保存审计证据。整机回滚也可能回滚授权和时钟。恢复前先禁用此 sudo 规则，并通过外部记录核对授权。停止委托时，撤销待处理的授权，等待已获准的任务结束，验证记录。通过 `visudo` 移除此账户的专用规则并检查新策略。保留已验证的记录，只清理本次传输产生的临时文件。
