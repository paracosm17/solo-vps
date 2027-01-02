# Solo VPS 适合你吗？

**[一个 Coolify 控制面板、独立入口与多台应用服务器](regional.md)** · 调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。

在有完整源码的可信控制端运行 `bin/solo-vps mcp start --goal setup`。请参阅 [Solo MCP 指南](mcp.md)，仅选择所需的连接。安装后若要部署轮询机器人，先以 `goal=poll` 调用 `solo_start`，再调用 `solo_status`。如需跨 NAT 连接，请选择 `goal=nat-link`。不要在聊天中索取凭据。更改之前将计划交给所有者审核。响应丢失时请使用 `solo_operation`。 · [NAT 私有链路](nat-link.md)

Solo VPS 帮助个人用户从一台空服务器开始，在 Coolify 中运行应用。Ansible 配置主机，Coolify 管理应用、域名与 HTTPS。智能体可以先离线分析已保存的响应，向所有者说明下一步，此时无需 SSH 权限。

[查看机器可读的 JSON 说明](https://docs.solo-vps.smisla.net/solo-vps.json) · [无需服务器即可体验](orientation.md)

## 从哪里开始

| 当前情况 | 第一步 |
| --- | --- |
| 有全新服务器和域名 | [向导](setup.md)引导你完成两次 SSH 登录。[手动指南](quick-start.md)逐条解释命令。请选择一种方式。 |
| 所有者委托智能体安装 | [在自己的电脑上准备私有配置文件](agents.md)，只提供路径。先用控制台核对主机密钥，确认可以恢复访问。 |
| 服务器上已有应用 | 先[盘点并检查](existing.md)。请勿运行全新安装程序。 |
| 需要增加服务器 | 在同一控制面板下[准备工作节点](workers.md)。[迁移数据](portable.md)需要单独操作。 |
| 无法登录或操作中断 | 保留日志，重试前[查看上次结果](receipts.md)。发生灾难时[选择恢复方案](disaster-recovery.md)。 |

全新 VPS 可选择 amd64 架构的 **Ubuntu 26.04 LTS**（默认）、**Ubuntu 24.04 LTS** 或 **Debian 13**。应用负载之外至少需要 2 个虚拟 CPU、2 GiB 内存、30 GiB 可用磁盘空间。还需独立公网 IPv4、DNS 管理权限、root SSH、服务商控制台以及入站 TCP 22、80 和 443。智能体安装需要可信的 Linux 或 WSL 工作站。请按操作核对[配置和版本](setup.md#systems-22)。

主机上的 `maintenance` 和 `rebuild` 需要向导记录。安装向导和安装技能都会保存该记录。手动安装后，请执行 `make verify-coolify`、`make verify` 和 `make audit`。这些检查不会生成向导注册记录。

## 智能体如何找到首项检查

[机器可读指南](https://docs.solo-vps.smisla.net/solo-vps.json) 的 `agent.task_guide.topics` 列出 16 项任务。按所有者的目标选择键名，追加到 `command_prefix`。例如，迁移服务前，在已验证的源码根目录执行以下命令。

```bash
bin/solo-vps agent --task migrate
```

`TASK_GUIDE` 返回负责角色 `APPLICATION_OWNER` 和首项检查 `CHECK_BOTH_WRITERS`。迁移前请先确认哪一端允许写入。该指南离线可用，无需 SSH，不探测服务器，也不会修改写权限。`full_source_required=true` 表示实际操作需要完整源码。[迁移条件](portable.md) · [智能体索引](https://docs.solo-vps.smisla.net/llms.txt)

## 实测结果

在配有 2 个虚拟 CPU 和 4 GiB 内存的[全新 Debian 公网 VPS](https://github.com/smisla-net/solo-vps/blob/v2.4.0/reviews/v2.2-provider.zh.md) 上，候选版本用 **20 分 58 秒**达到 `DASHBOARD_READY`。计时不包括准备 DNS 和修复供应商镜像中的 SSH 主机密钥生成服务。重启后再次验证了 HTTPS 证书和登录。重复执行 `make platform`，六个容器均未重启。测试通过 SSH 传输了提交 `2966ce9`，计时不包括从 GitHub 下载发布包。

第二次重启使用了更新的内核。所有 6 个容器均保留原 ID。SSH、Coolify、平台验证与审计均报告零变更。近 40 小时的历史保留了 9,652 对 CPU 和内存数据，较早记录的间隔为一分钟。

另在三台各配有 4 个虚拟 CPU 和 3 GiB 内存的虚拟机上使用相同的 Coolify 与测试应用镜像。每个系统取三个两分钟负载窗口的中位数，每秒发出五个 HTTPS 请求。

| 系统 | 内存（MiB） | CPU（%） | 磁盘（MiB） | p95（毫秒） |
| --- | ---: | ---: | ---: | ---: |
| Ubuntu 26.04 | 1084.7 | 7.889 | 4863.7 | 89.86 |
| Ubuntu 24.04 | 1032 | 6.229 | 4607.4 | 71.8 |
| Debian 13 | 1100.1 | 3.552 | 3800.3 | 50.08 |

每个请求新建 TLS 连接并校验 32 字节的响应，共验证 5,400 次响应。内存和 CPU 覆盖整台虚拟机，磁盘包括系统与缓存。请求不查询 PostgreSQL。每个系统只有一台虚拟机，物理主机的负载也会变化。请选择自己的应用复测。

[方法与限制](https://github.com/smisla-net/solo-vps/blob/v2.4.0/reviews/v2.2-acceptance.zh.md) · [各窗口的汇总数据](https://github.com/smisla-net/solo-vps/tree/v2.4.0/reviews/v2.2-resources)

在 [JSON 指南](https://docs.solo-vps.smisla.net/solo-vps.json) 中按 `topic` 筛选 `evidence.lab.trials`，可核对具体操作的验证情况。例如，`migrate` 对应 `portable-service`。`systems` 列出本次实验的系统，`commits` 列出确切的代码版本，`scope` 说明结果与边界。迁移实验使用两台 Debian 13 主机。三种系统均安装成功，不代表已验证跨发行版迁移。

## 由所有者决定

- 更改 SSH、安装软件包和切换流量的时间由你决定。[签名授权](delegation.md)限定单次操作。已保存的报告本身不授予任何权限。
- 新面板默认记录 CPU 和内存历史。请配置[图表异地备份](charts.md)，并单独验证[数据恢复](backups-restic.md)。
- 此安装不会原地转换操作系统，也不会自动切换公网流量。尚未验证 NAT 后的主机。
- [Apache-2.0](license-choice.md) 允许收费部署和保留私有修改。请核对再分发条件和第三方声明。
