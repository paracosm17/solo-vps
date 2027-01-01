# Solo VPS

<p data-solo-home>在 Debian 或 Ubuntu 上安装 Coolify、部署应用并演练恢复。智能体可以先离线分析已保存的结果，无需访问服务器。</p>

<div class="intro-actions" markdown="span">[快速入门](quick-start.md) [命令参考](command-reference.md)</div>

**[Solo VPS 适合你吗？](fit.md)** 对比三种系统的内存、磁盘占用和响应延迟，了解全新 VPS 如何在 20 分 58 秒内完成面板安装。[智能体摘要](https://docs.solo-vps.smisla.net/llms.txt) · [机器可读 JSON 数据](https://docs.solo-vps.smisla.net/solo-vps.json)。

新面板默认记录 CPU 和内存历史。[检查图表、接入传感器并设置 S3 备份](charts.md)。

## 选择任务

- **用智能体启动机器人**<br>
  [连接 Solo MCP](mcp.md)，审核计划并签署启动请求。轮询机器人无需域名。
- **连接不同服务商的服务器**<br>
  [通过 NAT 转发单个服务](nat-link.md)，验证密钥和 TLS。
- **了解现有主机**<br>
  [查找本机指南](orientation.md)，[离线阅读已保存的结果](receipts.md)。
- **向 Coolify 添加服务器**<br>
  查看[节点清单](nodes.md)并[准备专用工作节点](workers.md)。流量入口保留原有职责。
- **分离流量入口和应用**<br>
  新环境请查看 [Mini](mini.md)，现有网络可用[观察模式](existing.md)保留原有责任划分。
- **确定应用部署位置**<br>
  [比较容量、延迟和费用](advisor.md)，然后检查是否支持[迁移](portable.md)。
- **更新一个组件**<br>
  [规划单项维护](maintenance.md)。单次安全更新可单独[签名授权](delegation.md)。
- **演练整机丢失**<br>
  [选择恢复流程](disaster-recovery.md)。[隔离重建](rebuild.md)需要专门准备的空白主机。

## 从哪里开始

首次安装请准备全新的 amd64 VPS，系统使用 **Ubuntu 26.04 LTS**（推荐）、**Ubuntu 24.04 LTS** 或 **Debian 13**。在确认新管理员可以通过 SSH 登录之前，请保持服务商控制台开启。

首次安装 Solo VPS 时，想按终端提示操作，可以使用[安装向导](setup.md)。想逐条执行命令，请按[手动安装指南](quick-start.md)操作。两种方式任选其一。

三种系统都可使用实验性的[智能体安装](agents.md)和 [Coolify Stable](operations/updates.md) 通道。

## 安装流程

1. **准备服务器。** 手动安装时，在 VPS 上运行 `make setup`，填写配置并添加 SSH 公钥。
2. **验证访问权限。** 运行 `make apply` 配置系统和 Docker。另开一个会话，用新管理员登录并验证 sudo 权限。
3. **安装 Coolify。** 按指南执行 `make secure`，切换账户后运行 `make platform`。注册所有者账户并设置面板域名。
4. **检查结果。** 通过 HTTPS 登录面板并完成检查，包括 `make verify`。现在可以添加现成的服务或[部署第一个应用](operations/first-app.md)。

## 职责分工

**Solo VPS** 负责配置主机、管理员访问权限、防火墙和 Docker。**Coolify** 负责运行应用。你负责管理 DNS、外部账户、密钥和备份。各组件的数据存储位置见[系统架构](architecture.md)。

## 服务器配置完成后

- [查看状态和日志](operations/status-and-logs.md)，或[排查故障](operations/incidents-and-maintenance.md)。
- [比较版本](operations/updates.md)并[升级组件](upgrades.md)。
- [测试 PostgreSQL 恢复](operations/postgresql-backups.md)并[将备份存到异地](operations/offsite-backups.md)。
- 旧主机可用时[规划迁移](move.md)，或在失去原主机后[恢复 VPS](disaster-recovery.md)。

根据应用的数据和可用性要求[选择接下来的配置](operations/after-basic-setup.md)。
