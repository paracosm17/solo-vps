# 安装并访问 Coolify

按照[快速入门](quick-start.md)可以从一台全新的 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13 VPS 开始，完成安装并首次通过 HTTPS 登录。本页说明 Coolify 安装阶段、验证方法，以及安装中途停止时的处理方式。

## 准备主机

运行 `make apply`，确认工作站登录和服务商救援访问均可用，然后完成 [SSH 加固](ssh-hardening.md)。使用配置中的管理员账户重新连接。标准首次安装检查要求至少 2 个 vCPU、标称 2 GiB 内存、根文件系统上 30 GiB 可用空间、Docker Engine 29.x，以及 Compose 2.24.4 或更高版本。`8000/6001/6002` 端口必须空闲，`/data/coolify` 下应没有其他 Coolify 安装的数据。

如需在安装前单独执行只读检查，请在控制端的代码目录中运行 `make coolify-readiness`。如果报告已有状态，先查明来源，再修改文件。

## 启动固定版本

在当前控制端的代码目录中运行以下命令。如果控制端就在 VPS 上，请以管理员身份重新连接后再运行：

```bash
make platform
```

Solo VPS 按固定的 Compose 配置启动 `docker.io/coollabsio/coolify:{{ solo_vps_coolify_target }}`，生成首次安装的密钥和本地 SSH 身份，并在健康状态和端口发布检查通过后记录安装归属。Solo VPS 管理主机的 SSH、Docker 和防火墙。Coolify 在 `/data/coolify` 下管理运行环境和应用状态。

首次启动成功后，检查会报告平台正常，管理端口绑定到 `127.0.0.1`，其中 `8000` 用于网页和 API，`6001/6002` 用于实时通信。请保持这些端口仅供本机使用。Coolify 的公开 Traefik 代理使用 TCP `80/443` 提供路由和证书服务。支持的公开代理配置范围不包括 TCP `8080` 和 UDP `443`。

## 登录并验证

按照[快速入门](quick-start.md)从工作站打开 SSH 隧道，然后访问 `http://127.0.0.1:18000`。创建第一个账户时保持隧道连接。在 **Welcome to Coolify** 页面选择 **Skip Setup**，使用已有的本机服务器。参照快速入门和[管理面板域名](operations/coolify-dashboard-domain.md)，设置面板的 HTTPS 地址，并在该服务器上配置 Sentinel。Sentinel 的 `8888` 端口应保持私有。

等到面板显示 **Sentinel In Sync** 后，在当前控制端的代码目录中运行：

```bash
make verify-coolify
```

命令会读取受管标记，检查 Coolify 和 Sentinel 的镜像身份和服务健康状态，确认 Sentinel HTTPS 配置与本地 SSH 集成，并验证私有端口发布和主机集成。确认关闭工作站隧道后仍可打开 HTTPS 管理面板。

## 排查中断或重复运行

| 现象 | 处理方法 |
| --- | --- |
| 本机端口转发失败 | 保留管理面板现有设置。释放 SSH 提示中指明的工作站端口，再使用 `ExitOnForwardFailure=yes` 重新打开隧道。 |
| 首次安装检查报告端口占用或已有数据 | 先确定监听进程或现有安装的来源。查明创建者和代码版本前，保留 `/data/coolify`。 |
| 已知的首次安装中断，留有 `.solo-vps-installing` | 使用原安装的身份和配置重试 `make platform`。受管的续装流程会保留现有密钥和本地 SSH 密钥。 |
| 早期 Solo VPS 的首次安装中断，且没有标记 | 阅读[命令参考](command-reference.md)中的 `make coolify-recover` 流程。它只适用于来源已知并经过核查的中断安装。 |
| 受管运行目录或本机备份目录报告 `Permission denied` | 通过 `make platform` 修复受管配置，再运行 `make verify-coolify`。如果错误仍然存在，请保留完整报错。避免递归修改 `/data/coolify` 下的文件归属或权限。 |
| 升级仍未完成 | 查看原有[更新渠道和阶段](operations/updates.md)。按实际渠道使用 Stable 计划或 Reviewed 升级续跑流程。 |

## 修复现有安装的受管配置

对已有的受支持安装，`make platform` 会验证记录中的版本，并修复受支持范围内的集成状态。早期 Reviewed 安装如果发布了额外的代理端口，这一步可能重建 Traefik，导致 HTTP/HTTPS 短暂中断。如果保存的配置会改变镜像或移除额外的应用网络，修复会停止以便人工检查。请检查 Coolify 的代理配置，按受支持的方式重启代理，再次验证。

变更版本时，请参见[升级指南](upgrades.md)和[当前更新流程](operations/updates.md)。Reviewed 支持从 `{{ solo_vps_coolify_origin }}` 升至 `{{ solo_vps_coolify_target }}`。如果已安装 Stable 补丁，请以注册的 Stable 渠道和安装凭据记录为准。
