# Solo VPS

<p data-solo-home>Solo VPS 可在一台 Ubuntu 服务器上配置 Docker 和 Coolify。通过 Coolify 控制面板，你可以部署应用、创建数据库、绑定域名并启用 HTTPS。</p>

<div class="intro-actions" markdown="span">[快速入门](quick-start.md) [命令参考](command-reference.md)</div>

**[Mini](mini.md)** 在 Ubuntu 24.04 amd64 上为一台应用服务器增加一个独立 HTTPS 入口。可信执行器可以运行已签署的计划。默认仍为单机安装。

已有入口和备份？先用离线示例[检查现有基础设施](existing.md)。

需要更多容量？在私有网络中[准备专用部署节点](workers.md)，再用实验性的[服务器清单](nodes.md)将其注册到 Coolify 4.7.13。入口主机维持原有角色。

两台主机就绪后，在维护窗口中[迁移符合条件的服务](portable.md)。核对数据库和上传文件后，再决定哪一侧可以写入。

更新面板、Docker 或 Ubuntu 之前，先[检查单项维护计划](maintenance.md)。管理员可另行选择已准备的兼容版本。

在预先准备好且未注册用户的隔离主机上[演练恢复](rebuild.md)。核验 Coolify、可迁移服务的数据库和上传文件，再单独决定何时切换流量。

需要安装已审查的安全更新？可以[委托一次安装](delegation.md)。所有者在离线工作站签署软件包计划，智能体只需两条受限命令即可启动任务并查看结果。

迁移应用前先[比较主机](advisor.md)。运行 `bin/solo-vps advisor demo` 查看旧服务器仍然在用时，流量费用会如何变化。

连接中断？[离线阅读已保存的结果](receipts.md)，无需向代理提供服务器权限。

## 从哪里开始

首次安装请准备一台全新的 VPS，系统使用 **Ubuntu 26.04 LTS**（推荐）或 **24.04 LTS**。在确认新管理员可以通过 SSH 登录之前，请保持服务商的控制台处于打开状态。

想按终端提示操作，可以使用[安装向导](setup.md)。想逐条执行命令，请按[手动安装指南](quick-start.md)操作。两种方式任选其一。

实验性的[智能体安装](agents.md)和 Coolify Stable 通道仅适用于 Ubuntu 24.04 amd64。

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
