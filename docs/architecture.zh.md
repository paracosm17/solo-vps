# Solo VPS 系统架构

**[一个 Coolify 控制面板、独立入口与多台应用服务器](regional.md)** · 调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。

对于由外部团队管理的入口，请[先查看各方提供的快照](existing.md)，保留两份控制器注册记录。

一台使用 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13（amd64） 的 VPS 运行 Docker、Coolify 和应用。管理命令在控制端执行，安装期间 VPS 本身可以充当控制端。所有者需要在独立的工作站上保留登录主机和恢复数据的手段。

普通主机通过 Sentinel 保存 CPU 和内存历史。独立[传感器](charts.md)通过 HTTPS 向专用 Coolify 服务发送成对采样，无权访问 Docker、面板 SSH 或 S3。接收端和本地 Sentinel 分别核验。

## 如何核实项目行为

要确认实际行为，请查阅代码、测试和运行记录。`README.md` 介绍当前支持的使用方式，`PROJECT_PASSPORT.md` 定义产品和架构边界。下文的架构决策说明各项约束的原因。`ROADMAP.md` 记录开发进度和待完成的测试。

## 基本架构

**[Mini](mini.md)** 在 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13（amd64） 上为一台应用服务器增加一个独立 HTTPS 入口。可信执行器可以运行已签署的计划。默认仍为单机安装。

- **Ansible** 配置登录权限、系统、防火墙和 Docker，并执行主机检查。
- **Coolify** 管理应用、域名、HTTPS、数据库、部署和实时日志。
- **GitHub Actions** 在 VPS 外构建并测试应用镜像，**GHCR** 存储镜像。
- **SOPS 和 age** 保护基础设施凭据。**restic 和异地存储** 保护选定的文件。数据库转储和控制面板导出文件分别有自己的恢复流程。

<a id="v200"></a>

<a id="v210"></a>
<a id="v211"></a>
<a id="v220"></a>
<a id="v230"></a>

## v2.4.0 首次安装

[工作站上的智能体技能](agents.md)在本机读取私有配置文件。服务器端仅接收公开的安装字段，并检查同一份安装历史。在尚未部署应用的主机上，程序按摘要锁定正在运行的代理镜像，并在任务完成前独占共享的操作位置。中断后必须先检查原因。此安装方式无法用于升级已有部署。

[安装向导](setup.md)临时将 VPS 作为控制端。两个会话通过 root 最初使用的源码目录交接。CLI 会核对主机、源码、版本清单、生成的配置和管理员的副本。向导的安装记录与正式版本的注册记录分开保存。

Ansible 负责维护带版本号的私有交接记录。只有当目标主机上没有其他操作占用共享位置时，才会为首次安装临时保留该位置。每个 Make 阶段都由临时的 systemd 服务同步执行。安装 Coolify 时，在同一服务中运行本地 Ansible，并核对安装、操作和阶段标识。管理员登录仍通过 SSH 验证。

只有当服务正常结束、操作归属未变且本阶段检查通过时，系统才会释放保留位置。无法确定结果时，后续写操作会被阻止。维护期间仍需人工确保旧版控制端、其他控制端或直接运行的剧本不会同时操作主机。

浏览器登录和工作站访问由操作者确认。向导会验证面板地址并检查平台、主机和审计结果。检查结果与安装完成记录分别保存。首次安装流程无法接管中断的写操作，也无法执行升级。

## 冷迁移后重新注册

[恢复管理能力的流程](move.md#recover-management)会保留由 Ansible 角色维护的标记和[共享操作保护机制](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0008-installation-identity-serialization-and-resume.md)。应用已批准的计划时，程序在持锁期间创建一个仅 root 可读的新文件 `recovered.json`。这份注册记录与本地向导历史不能并存。记录将新主机及其 SSH 主机密钥关联到已核实的 Stable 安装来源，并保存输入的哈希值。它不授予继续执行旧任务的权限。

管理员用当前发布版本对应的提交注册独立控制端。控制端的安装 ID 与主机的安装 ID 相互独立。首次在新主机上更新 Stable 时，会在新主机 ID 下写入独立的 `stable.json`。若有未完成的操作，必须优先处理。Reviewed 通道的适用条件保持不变。

## 组件关系

```text
工作站 ────── SSH / Ansible ─────► Ubuntu 或 Debian VPS
                                  ├─ Docker
GitHub Actions ──► GHCR ────────► ├─ Coolify ──► 应用和数据库
                                  └─ restic ───► 异地存储
```

此图说明各组件的职责。Coolify 收到指令后从 GHCR 拉取镜像。图中的连线不表示已开放的端口，也不能证明备份经过恢复测试。

## 主要流程

1. **安装。** 按[快速入门](quick-start.md)准备控制端、应用主机配置并验证新管理员会话。确认成功后再收紧 SSH 访问并安装平台。
2. **交付。** [GitHub Actions](ci-ghcr.md) 发布镜像，通过受限的 SSH 端口转发访问本机 Coolify API。Coolify 按摘要部署镜像。切回原镜像不会撤销数据库迁移。
3. **密钥管理。** age 私钥保存在工作站。所需的凭据通过 SSH 传入仅 root 可读的文件。应用密钥在 [Coolify](operations/application-config-and-secrets.md) 中设置。
4. **恢复。** [重建丢失的 VPS](disaster-recovery.md) 需要文件系统快照、面板数据库和应用数据。应在原主机可用时对这三者一起进行恢复测试。

## 出现问题时先查哪里

| 现象 | 优先检查 |
| --- | --- |
| SSH 登录或 sudo 失败 | [管理员访问权限](admin-access.md)、控制端主机清单和服务商控制台 |
| 发布镜像前工作流失败 | GitHub Actions 检查结果和 GHCR 中的镜像 |
| 部署完成但无法访问应用 | [Coolify 部署日志](operations/operator-ui.md)、域名、代理和健康检查 |
| 找不到数据库转储 | [Coolify 备份计划](database-backups.md)和最近一次执行记录 |
| 恢复后缺少上传文件 | [卷清单](move.md)和对应的异地副本 |

## 已采纳的架构决策

架构决策记录（ADR）界定项目承诺维护的范围。特定版本的实际行为还需通过运行测试确认。

| ADR | 状态 | 决策 |
| --- | --- | --- |
| [`ADR-0001`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0001-coolify-installation-boundary.md) | 已采纳 | 由 Ansible 负责主机和 Docker 基础配置，集成指定版本的 Coolify |
| [`ADR-0002`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0002-controller-side-sops-decryption.md) | 已采纳 | 生产环境的 age 私钥保留在操作者的工作站上，无需第二台控制服务器 |
| [`ADR-0003`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0003-coolify-native-database-backups.md) | 已采纳 | 对 Coolify 管理的 PostgreSQL 使用原生逻辑备份，避免设置重复的转储计划 |
| [`ADR-0004`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0004-external-operator-state.md) | 已采纳 | 每次安装的控制端状态存放在可替换的 Git 源码目录之外 |
| [`ADR-0005`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0005-coolify-sentinel-trust-boundary.md) | 已采纳 | 必须先在临时环境验证运行行为，才能在已审核的 Coolify 高信任范围内接入强制启用的 Sentinel |
| [`ADR-0006`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0006-reviewed-update-channels.md) | 已采纳 | 分开处理版本发现、按指定标签准备源码和经过审核的 Coolify 运行环境升级 |
| [`ADR-0007`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0007-public-cli-and-make-compatibility.md) | 已采纳 | 提供稳定的运维 CLI，保留现有 Make 入口，`make update` 只生成计划 |
| [`ADR-0008`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0008-installation-identity-serialization-and-resume.md) | 已采纳 | 将更新操作绑定到已注册的安装、目标主机上的操作保留记录以及已记录的源码和运行环境标识 |
| [`ADR-0009`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0009-versioned-operation-result.md) | 已采纳 | 操作结果包含格式版本，过滤隐私信息，区分操作结论、主机变更和观测结果 |
| [`ADR-0010`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0010-mini-and-agent-control.md) | 已采纳 | 可选入口节点、受限的代理权限和独立的恢复检查 |
| [`ADR-0011`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0011-existing-observer.md) | 已采纳 | 观察已有基础设施并保留原有管理边界 |

| ADR | 状态 | 提案 |
| --- | --- | --- |
| [`ADR-0012`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0012-application-hosts.md) | 已采纳 | 在一个团队中[注册应用主机](nodes.md)，入口由原负责人管理 |
| [`ADR-0013`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0013-dedicated-workers.md) | 已采纳 | 准备和停用专用的部署节点，不改变入口 |
| [`ADR-0014`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0014-portable-services.md) | 已采纳 | 在单一写入权限下迁移应用、文件和 PostgreSQL |
| [`ADR-0015`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0015-maintenance.md) | 已采纳 | 逐项批准更新，保留安装结果并复核运行中的服务。 |
| [`ADR-0016`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0016-rebuild.md) | 已采纳 | 在隔离状态下从指定的备份恢复一台主机。 |
| [`ADR-0017`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0017-delegated-security.md) | 已采纳 | 所有者签署一次 Ubuntu 或 Debian 软件包更新，智能体在授权范围内执行。 |
| [`ADR-0018`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0018-placement.md) | 已采纳 | 按实测余量、响应时间和所有者提供的价格比较部署位置。 |
| [`ADR-0019`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0019-receipts.md) | 已采纳 | 在不读取注册信息或恢复作业的情况下解释一份结果。 |
| [`ADR-0020`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0020-orientation.md) | 已采纳 | 在接触凭据前确定负责人、定位本机指南并选择第一项检查。 |
| [`ADR-0021`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0021-chart-history.md) | 已采纳 | 在面板主机保存 CPU 和内存历史，配对无需 Docker 的传感器并单独验证图表恢复。 |

## 2.2 分支

| ADR | 状态 | 提案 |
| --- | --- | --- |
| [`ADR-0022`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0022-host-systems.md) | 已采纳 | 执行操作前核对系统，并兼容原有的 Ubuntu 记录。 |
| [`ADR-0023`](https://github.com/smisla-net/solo-vps/blob/main/docs/adr/0023-owner-mcp.md) | 已采纳 | 分离智能体访问、所有者授权和传输。 |

## 信任边界和网络暴露范围

**公网流量。** Web 流量经 80 和 443 端口到达代理。基础配置将 Coolify 管理端口 `8000/6001/6002` 绑定到回环地址。除了 UFW 规则，还要单独检查 [Docker 端口发布](firewall.md)。修改 SSH 时，请保留服务商提供的恢复通道。

**Sentinel。** Coolify 的代理程序可以查看主机进程并写入 Docker 套接字。其 API 应仅供内部访问，不要发布对应的主机端口。

**历史日志。** Alloy 通过 `/run/solo-vps-docker-api/docker-api.sock` 上的 Unix 套接字访问受限的 Docker API 代理。只有该代理能直接访问 Docker 守护进程的套接字。独立进程 `solo-vps-metrics` 采集选定的 Linux 指标，无需访问 Docker，HTTP 服务仅监听回环地址。

## 当前验证范围

已在 amd64 私有虚拟机上测试 Ubuntu 24.04、Ubuntu 26.04 和 Debian 13，包括使用相同操作系统版本的替代主机。在受控冷迁移中验证了 Stable 4.7.11 的管理恢复流程。跨独立服务商的恢复和公网 DNS 切换仍待验证。其余待测内容见 `ROADMAP.md`。

## 如何变更架构

涉及组件职责、安全、存储、受支持平台或迁移流程的变更，应写入 ADR，并同步更新实现和指南。维护者可参阅 `.agents/skills/solo-vps-project-engineer/SKILL.md`。
