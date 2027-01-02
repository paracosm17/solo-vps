# 使用安装向导

在第一个会话中配置 操作系统、管理员访问权限和 Docker。在第二个会话中安装 Coolify、注册所有者，并验证是否能通过 HTTPS 访问控制台。v2.4.1 安装向导将配置和主机清单存放在源码目录之外。

**实测结果。** 三种 amd64 系统均通过安装、重启和新虚拟机恢复测试。另在全新 Debian 13 公网 VPS 上验证了 DNS、HTTPS、重启后登录及重复执行 `make platform` 零变更。[测量与限制](fit.md)。

新面板默认记录 CPU 和内存历史。[检查图表、接入传感器并设置 S3 备份](charts.md)。

## 准备工作

- 使用全新安装 Ubuntu 26.04 LTS、Ubuntu 24.04 LTS 或 Debian 13 (amd64) 的服务器，要求 systemd、cgroup v2、2 vCPU、2 GiB 内存及**根文件系统 `/` 上 30 GiB 可用空间**。为软件包和工具预留额外空间。确保可访问服务商的恢复控制台，并允许入站 TCP 22、80 和 443。
- 使用直接分配给这台服务器的公网 IPv4、由你控制的控制台域名，以及一条未启用代理的 A 记录。向导会核对 VPS 上解析的结果。这套流程适用于没有 NAT、域名只有一个地址、没有 AAAA 记录且未启用 DNS 代理的场景。
- 使用本地电脑上已有的 Ed25519 密钥，或按[管理员密钥说明](quick-start.md#human-admin-key)创建密钥。将两个密钥文件保留在电脑上，等待向导要求输入公钥行。安装期间只安排一名运维人员操作。
- 在 VPS 上以 root 身份，将**经审核的 v2.4.1 完整源码**放到空的 `/root/solo-vps` 目录。可从官方仓库检出经审核的提交，或使用经审核的源码归档。解压前，对照可信副本校验归档摘要。仅有启动器压缩包缺少 Ansible 角色和 Makefile。向导会检查本地源码是否发生变化，由你验证归档来源。

在 root 的 SSH 会话中安装依赖。如果完整源码已位于 `/root/solo-vps`，安装软件包后直接进入第 1 步。否则，请从官方仓库获取源码。

```bash
apt-get update && apt-get install -y --no-install-recommends make git python3 python3-yaml sudo ca-certificates openssh-client iproute2
```

在 VPS 上的同一会话中运行：

```bash
git clone --branch v2.4.1 --single-branch https://github.com/smisla-net/solo-vps.git /root/solo-vps &&
git -C /root/solo-vps rev-parse HEAD
```

将完整的提交 SHA 与 [v2.4.1 发布说明](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.1)中的值对照。源码应由 root 所有，其他用户只读。验证完成前，请保持两份项目副本原样。

## 1. 准备服务器

在 **VPS 上原先的 root SSH 会话中**运行第一条命令。

```bash
/root/solo-vps/bin/solo-vps setup
```

1. 选择服务器的 IPv4 地址，输入新管理员用户名。输入控制台的 DNS 名称，例如 `panel.example.com`，只填写域名。立即按向导提示设置 A 记录。默认主机名是 `solo-vps-01`，默认时区是 UTC。
2. 从 Ed25519 的 `.pub` 文件中粘贴一行公钥。输入内容不会显示。将向导显示的指纹与本地电脑上的密钥指纹对照。检查服务器和源码，打开服务商提供的恢复控制台，然后输入 `INSTALL`。
3. 保持 root 终端打开。Solo VPS 会准备控制端、管理员、SSH 密钥、防火墙、安全更新和 Docker，接着验证主机的基础配置，并准备管理员的工作目录。
4. **在本地电脑的另一个终端中**执行向导显示的 SSH 命令。在新会话中运行 `sudo -n id -u`，并保持会话打开。只有结果为 `0` 时，才返回 root 终端。输入 `RECOVERY` 确认可以通过控制台恢复，输入 `SECURE` 确认已单独验证管理员登录。向导随后会禁用 root 直接登录和密码登录，并验证 SSH 的切换结果。

如果使用自定义密钥文件名，请在本地电脑上执行的**两条**命令中，紧跟 `ssh` 加上 `-i ~/.ssh/my_key -o IdentitiesOnly=yes`。将 `my_key` 替换为与所粘贴公钥对应的本地私钥文件名。私钥保留在本地电脑上。

## 2. 打开控制台

**在本地电脑上**执行加固完成后显示的新 SSH 命令。它会打开一个新的管理员会话，并转发控制台的私有端口。保持终端打开。本地端口 18000、6001 和 6002 必须可用。

**在 VPS 上新的管理员会话中**运行第二条命令。免密 sudo 会启动原本由 root 所有的向导。向导会检查管理员的项目副本，然后以管理员身份安装平台并执行最后的检查。

```bash
sudo -n /root/solo-vps/bin/solo-vps setup
```

[Coolify 允许在启动后的十分钟内](https://coolify.io/docs/start-with-self-hosted)注册第一个所有者。向导还在检查平台时，倒计时就已开始。如果需要暂时离开，请在看到 `COOLIFY` 提示时按 Enter，回来后重新执行本步骤。

1. 输入 `COOLIFY`。收到提示后立即在浏览器中打开[私有控制台](http://127.0.0.1:18000)。创建所有者，选择 **Skip Setup**，并检查现有服务器和代理。密码只在 Coolify 中输入。
2. 在 Coolify 左侧栏打开 **Settings → Configuration → General**。将 **URL** 设为完整的控制台地址，例如 `https://coolify.example.com`，点击 **Save**，并在新标签页打开该地址登录。服务器还有一个独立的 **IP Address/Domain** 字段，用于 SSH 连接，应保留 `host.docker.internal`。如果服务器显示 **Proxy changes not applied**，先检查已保存的代理设置，再点击 **Restart proxy**，等待 **Proxy Running** 后再添加应用。重启会短暂中断经代理转发的流量。
3. 打开 **Servers → 你的服务器 → Sentinel → Configuration**。即使显示 **In sync**，Sentinel 也可能仍使用内部 HTTP 地址。确认 **Coolify URL** 与实例的完整 HTTPS 地址一致，并保持 **Debug logging** 关闭。如果 Sentinel 已禁用，请点击 **Enable Sentinel**。如有需要，保存后[同步 Sentinel](https://coolify.io/docs/core/observability/monitoring/sentinel)。Sentinel 已运行时，按钮显示为 **Restart**。
4. 出现 **Sentinel In Sync** 后，输入 `VERIFY`。向导先检查 DNS、TLS 证书和控制台的健康端点，再运行 `verify-coolify`、`verify` 和 `audit`。请在私有审计日志中查看所有警告。

**Dashboard ready** 表示上述检查已通过，同时你已确认可以在浏览器登录。现在可以关闭 SSH 隧道。接下来可在 Coolify 中打开 **New Resource**，或[设置应用自动部署](operations/first-app.md)。[备份与恢复](operations/after-basic-setup.md)需要单独配置。

**更新前**，请[对照发布清单检查运行版本](operations/updates.md)。全新安装的 Coolify 可能启动比已支持升级路径更新的 Traefik。如果代理镜像不一致，请保留正在运行的代理，等待经审核的升级路径。

## 暂停和故障

| 情况 | 下一步 |
| --- | --- |
| 想暂停 | 在确认提示处按 Enter。准备好后，以提示所示的用户身份重新运行同一条命令。安装完成后再次运行会重新检查控制台。 |
| `EXISTING_STATE` 或 `EXISTING_PLATFORM` | 保留现有数据并检查主机。对于已支持的现有版本，请参阅[注册说明](command-reference.md)。 |
| `Setup window closed` | 按照[首次注册说明](#setup-registration-window)处理。 |
| `DNS_PENDING`、`HTTPS_PENDING` 或 `CHECK_VERIFY_COOLIFY` | 检查 DNS、HTTPS、Sentinel 的 URL 和同步状态。对于 `HTTPS_PENDING`，即使浏览器可以访问，也要检查 VPS 上的完整证书链和信任状态。用管理员身份重试向导命令，已安装的平台会保留。 |
| `SOURCE_CHANGED`、`STATE_CHANGED` 或检查失败 | 保留两份项目副本，检查原始源码、配置文件和私有日志，并使用原先的账号。SSH 检查失败时，请保持可用的会话打开。 |
| `REVIEW_OPERATION` | 按下文处理。相关服务可能仍在运行。 |

**写入操作中断后**，在同一条向导命令后追加 `--check`。如果身份信息完整，向导会报告待处理阶段，并给出用于检查服务的只读命令。在 VPS 上检查服务状态、系统日志和 `/var/lib/solo-vps/operation-guard/setup.log` 中最近一次私有日志。请勿将原始日志或状态数据粘贴到对话中。[智能体](agents.md)可以使用 `--json`。

服务已停止或找不到服务，都不足以确定操作结果。保留操作预留记录、源码和事务标记。避免其他写入操作，包括直接运行 Make 恢复命令。向导不会自动接管中断的写入操作。如果结果仍未知，请保留机器以供诊断。如果只是一次性安装尝试且没有要保留的数据，可以在另一台全新服务器上单独开始。有重要数据时，请先暂停，与运维人员一起检查恢复计划，再考虑更换服务器。

### 首次注册的时限已过 {#setup-registration-window}

保持控制台只能经 SSH 隧道访问。如果这是一个尚未创建账号的新实例，平台安装已成功，且没有待处理操作，请重启 Coolify 容器。在 VPS 上以管理员身份运行：

```bash
sudo -n docker restart coolify
```

刷新 [http://127.0.0.1:18000](http://127.0.0.1:18000)，立即注册所有者。如果所有者账号已经存在，请使用正常登录页面。注册时限详见 [Coolify 首次注册说明](https://coolify.io/docs/start-with-self-hosted)。

<a id="systems-22"></a>

## 2.2 系统和检查

**已有服务器请按所安装版本的指南操作。** v2.1.1 安装技能只支持 Ubuntu 24.04 amd64。三种系统均可使用 [v2.4.1 技能](agents.md)。

向导检查全新主机的发行版和代号。技能在更改 DNS 前还会检查原生软件包架构。Stable 要求安装记录与实际系统一致。请勿原地更换发行版。

若智能体报告 `FAILED_HOST_UNITS`，保持现有会话开启。检查 `systemctl --failed`，再用 `systemctl status` 和 `journalctl -u` 查看每个失败的服务。[一款 Debian 13 镜像](https://github.com/smisla-net/solo-vps/blob/v2.4.1/reviews/v2.2-provider.zh.md)中的供应商脚本仍请求 OpenSSH 10 已移除的 DSA 密钥。请勿为了继续安装而清除失败状态。请供应商修复镜像或与管理员排查故障。重试前在控制台验证主机指纹，确认新登录正常且 systemd 不再报告故障。

`CHECK_LOGROTATE` 可以在首次每日定时任务运行前发现配置问题。实测中，一个全新镜像有两个文件为 `/var/log/btmp` 设定了不同的规则。若系统已安装 `logrotate`，智能体会在创建 DNS 记录前及下载源码前各检查一次。向导和 `make bootstrap` 会在配置新平台前检查。请以 root 身份执行以下诊断命令。

```bash
/usr/sbin/logrotate --debug --state /dev/null /etc/logrotate.conf
```

诊断不会更改日志或轮转状态。先确认哪些规则来自系统软件包，再与管理员商定修复方法。每份日志只保留一条经核验的规则。退出码为 0 后方可重试。Solo VPS 会保留供应商的原有配置。

Debian 需要启用有效的 `trixie-security` 仓库。每日 APT 自动更新仅使用这一来源。自动重启已禁用。请单独迁移应用数据和数据库。恢复时使用相同的系统版本及 Coolify 版本。

如果 Debian 上首次安装 Docker 时中断，请保留控制台访问权限。重试前先执行 `sudo dpkg --audit` 并查看 `/var/log/apt/history.log` 与 `/var/log/dpkg.log`。如果 Docker CE、CLI、containerd、Buildx 和 Compose 只装了一部分，角色会停止执行。空白测试机可直接换用新主机。如果已有数据，请先保护数据，再由管理员检查软件包状态。保留 Solo VPS 的日志和注册文件。
