<h1 align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/solo-vps-banner.zh-CN.svg" width="100%" alt="Solo VPS · Debian、Ubuntu 与 Coolify"></a>
</h1>

<p align="center">
  <a href="https://smisla.net/"><img src="docs/assets/brand/smisla-mark.svg" width="22" height="22" align="top" alt="">&nbsp;<strong>smisla.net</strong></a><br>
  <a href="README.md">Русский</a> &nbsp;·&nbsp; <a href="README.en.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong>
</p>

<p align="center"><strong>从全新 VPS 开始，通过 HTTPS 访问 Coolify，部署应用、规划更新并演练恢复。</strong></p>

<p align="center">
  <a href="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml"><img src="https://github.com/smisla-net/solo-vps/actions/workflows/repository-ci.yml/badge.svg?branch=main" alt="仓库持续集成"></a>
  <a href="https://docs.solo-vps.smisla.net/zh/"><img src="https://img.shields.io/badge/docs-RU%20%2F%20EN%20%2F%20ZH-3273dc" alt="英文、俄文和简体中文文档"></a>
  <a href="config/coolify-release.yml"><img src="https://img.shields.io/badge/Coolify-4.7.10-6366f1?logo=docker&amp;logoColor=white" alt="Coolify 4.7.10"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-455a64" alt="Apache-2.0 许可证"></a>
</p>

<p align="center">
  <a href="https://docs.solo-vps.smisla.net/zh/quick-start/"><strong>🚀&nbsp;快速入门</strong></a><br>
  <a href="https://docs.solo-vps.smisla.net/zh/">📚&nbsp;文档</a> ·
  <a href="https://github.com/smisla-net/solo-vps/issues">🐞&nbsp;报告问题</a>
</p>

Solo VPS 在你的服务器上配置 SSH、防火墙、Docker 和 Coolify。你可以通过 GitHub Actions 或现成镜像部署应用。操作中断时，智能体可以离线读取已保存的结果，解释原因并建议下一步。

**[Solo VPS 适合你吗？](docs/fit.zh.md)** · [智能体可读数据](docs/solo-vps.json) · [Apache-2.0 许可证](LICENSE)

**[Solo VPS v2.4.1](releases/v2.4.1.md)** · [迁移 GitHub 仓库时更新客户端](docs/command-reference.zh.md#github-owner) · [CPU 和内存图表](docs/charts.zh.md) · [让智能体了解各台服务器的职责](docs/orientation.zh.md)

**[一个 Coolify 控制面板、独立入口与多台应用服务器](docs/regional.zh.md)** · 区域部署目前为实验功能。调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。 [验证范围与限制](reviews/v2.4-acceptance.zh.md).

**“帮我启动机器人。”** [Solo MCP](docs/mcp.zh.md) 帮助智能体核查 Coolify、选择一个项目并展示镜像和部署位置。所有者签署计划后，智能体启动应用并核实任务和容器。轮询机器人无需公网域名和入站端口。[跨 NAT 连接](docs/nat-link.zh.md) · [测试范围](reviews/v2.3-acceptance.zh.md)

新面板每 10 秒采样一次，保留 7 天历史。[Debian 实测](reviews/v2.2-provider.zh.md)中较早的数据已按分钟记录。对于不运行 Docker 的节点，可在 Coolify 中置顶带有受保护页面和 Logs 图表的服务。请接入自己的 S3 存储并测试[恢复](docs/charts.zh.md#restore)。

### 🧪 无需服务器即可试用

在 Linux 上打开项目目录。请使用系统自带的 Python 3.12 或更高版本，并安装 `python3-yaml`。示例使用模拟数据，无需密钥或 VPS。

```bash
bin/solo-vps mcp start --goal poll
bin/solo-vps agent --task worker
bin/solo-vps nodes demo | bin/solo-vps agent --result -
```

**示例结果**

示例涵盖两个分组，其中有一个控制器、一个工作节点、一个入口节点和一台计划中的主机。代理会标出模拟数据，实际可用性仍然未知。

<p align="center">
  <img src="docs/assets/brand/fleet-zh.svg" width="100%" alt="Coolify 中显示 primary、apps 和 future。入口 front 只在 Solo VPS 的清单中。">
</p>

接入第二个工作节点后，Coolify 中会显示三台服务器。入口仍然只负责流量转发。

### 📊 实测结果

在[全新 Debian 13 VPS](reviews/v2.2-provider.zh.md) 上使用 2 个虚拟 CPU 和 4 GiB 内存，**20 分 58 秒**后通过公网 HTTPS 访问了面板。时间不包括准备 DNS 和修复供应商镜像中的主机密钥生成服务。重启后再次登录，重复执行 `make platform`，六个容器均未重启。测试通过 SSH 传输了提交 `2966ce9`，计时不包括从 GitHub 下载发布包。

另一次对比共验证了 **5,400 次 HTTPS 响应**。每个系统各用一台虚拟机，配有 4 个虚拟 CPU、3 GiB 内存，八个容器使用相同镜像。下表为三个两分钟窗口的中位数，每秒发出五个请求。

| 系统 | 内存（MiB） | CPU（%） | 磁盘（MiB） | p95（毫秒） |
| --- | ---: | ---: | ---: | ---: |
| Ubuntu 26.04 | 1084.7 | 7.889 | 4863.7 | 89.86 |
| Ubuntu 24.04 | 1032 | 6.229 | 4607.4 | 71.8 |
| Debian 13 | 1100.1 | 3.552 | 3800.3 | 50.08 |

每次请求都新建 TLS 连接，验证 32 字节的响应，不查询数据库。内存和磁盘覆盖整台虚拟机。物理主机的负载会变化。[方法、数据与复算命令](reviews/v2.2-acceptance.zh.md)。

### 🧭 接下来做什么

| 下一步 | 从这里开始 |
| --- | --- |
| 了解现有环境 | 下载[运维技能](https://github.com/smisla-net/solo-vps/releases/download/v2.4.1/solo-vps-operator.zip)，[核对内容](docs/orientation.zh.md)。代理只需一份获准查看的结果，无需 SSH 或 Docker 访问权限。 |
| 增加容量 | 查看[节点清单](docs/nodes.zh.md)、[准备工作节点](docs/workers.zh.md)并[比较主机](docs/advisor.zh.md)。 |
| 迁移应用 | 核对[服务要求](docs/portable.zh.md)、数据库、文件和唯一写入者，预留停机时间。 |
| 授权维护 | [规划单项变更](docs/maintenance.zh.md)。若由代理安装安全更新，请为[具体事务签名](docs/delegation.zh.md)。 |
| 准备应对故障 | 选择适用的[恢复流程](docs/disaster-recovery.zh.md)。[隔离重建](docs/rebuild.zh.md)结束后，新主机仍处于隔离状态。 |

## 主要功能

- **配置服务器。** 创建管理员账户，验证密钥登录后再收紧 SSH 访问。Ansible 负责配置防火墙、安全更新和 Docker。
- **发布应用。** 在 VPS 之外执行测试并构建镜像。在 Coolify 中管理域名、环境变量、数据库和实时日志。
- **核对变更。** 查看主机状态、比较版本、阅读上一次操作的报告，再决定下一步。
- **演练恢复。** 将 PostgreSQL 备份恢复到空的测试数据库，核对上传文件，并在原 VPS 可用时演练迁移。

## 工作原理

<p align="center">
  <img src="docs/assets/brand/delivery-flow.zh-CN.svg" width="100%" alt="GitHub Actions 构建镜像，GHCR 存储镜像，Coolify 负责部署">
</p>

先从**一台应用服务器**开始。Solo VPS 配置主机，Coolify 运行应用。需要第二台部署主机时，可按[工作节点指南](docs/workers.zh.md)将其接入同一面板。启用自动交付后，将代码推送到应用仓库的 `main` 分支即可启动上图所示的工作流。备份和监控按需启用。在写入重要数据前，请单独保存恢复所需的凭据并验证备份。

## 快速入门

| 准备项目 | 要求 |
| --- | --- |
| VPS | 全新安装 **Ubuntu 26.04 LTS**（推荐）、**Ubuntu 24.04 LTS** 或 **Debian 13**，amd64 架构，公网 IPv4。至少 **2 个虚拟 CPU、2 GiB 内存、30 GiB 可用磁盘空间**。请为应用预留额外资源 |
| 访问权限 | 初始 root SSH 登录权限、服务商的恢复控制台，以及入站 TCP 端口 22、80 和 443 |
| 工作站 | 支持 SSH 和 SCP 的 Windows PowerShell 或 Linux/WSL |
| 域名 | 可修改 DNS 记录 |

请只选择**一种**安装方式。[v2.4.1](releases/v2.4.1.md) 在以上三个系统上都支持这三种方式。

- **[手动配置 VPS 和 Coolify](https://docs.solo-vps.smisla.net/zh/quick-start/)**。逐条执行命令，按步骤完成配置并验证管理员登录。
- **[使用安装向导](docs/setup.zh.md)**。按提示在两个 SSH 会话中操作。保持服务商控制台可用，在浏览器中注册首个所有者账户。
- **[使用智能体安装](docs/agents.zh.md)**。在 Linux 或 WSL 工作站上验证 [v2.4.1 技能 ZIP](https://github.com/smisla-net/solo-vps/releases/download/v2.4.1/solo-vps-setup.zip)，准备私有配置文件，只向智能体提供路径。

若计划让智能体更新软件包或使用 `rebuild` 恢复服务器，请选择安装向导或安装技能。两者都会保存这些操作所需的向导记录。手动执行 Make 命令不会生成此记录。

手动安装时，Make 和 Ansible 在 VPS 上按下列顺序运行。请按指南在各阶段之间切换账户并完成检查。

```text
make setup → make apply → make secure → make platform → make verify
```

**能通过 HTTPS 登录 Coolify 面板且验证通过后，基础安装即告完成。** 你可以直接添加服务，或使用 GitHub Actions 和 GHCR [部署应用并启用 CI/CD](https://docs.solo-vps.smisla.net/zh/operations/first-app/)。回滚部署只会切换镜像，无法撤销数据库迁移或数据变更。

### 维护与实验性功能

在已注册的 Linux 控制端上，进入已验证的 v2.4.1 源码目录，运行 `bin/solo-vps next` 查看当前状态和上次报告。若操作中断，请保留操作日志，先[检查原因](docs/agents.zh.md)再重试。

默认 **Reviewed** 通道安装 [Coolify 4.7.10](config/coolify-release.yml)。实验性的**智能体安装技能和 Coolify Stable 通道适用于三种 amd64 系统**。Stable 仅用于可随时重建的测试主机。[私有虚拟机测试](reviews/v2.2-acceptance.zh.md)覆盖了 4.7.10 → 4.7.11 → 4.7.13 两次升级及中间的恢复流程。

已有服务器请核对[适用条件](docs/setup.zh.md#systems-22)。未完成的操作应使用原版本继续。迁移已运行的面板后，请核对[恢复管理能力的前提条件](https://docs.solo-vps.smisla.net/zh/move/#recover-management)。

可以先用示例数据运行[离线演示](experiments/topology/README.md)。操作实际部署前，请先核对 [Mini 的要求](https://docs.solo-vps.smisla.net/zh/mini/)。

## 文档

| 任务 | 指南 |
| --- | --- |
| 管理部署、环境变量和实时日志 | [日常操作](https://docs.solo-vps.smisla.net/zh/operations/operator-ui/) |
| 规划后续配置 | [首次安装之后](https://docs.solo-vps.smisla.net/zh/operations/after-basic-setup/) |
| 备份数据库或服务器 | [PostgreSQL](https://docs.solo-vps.smisla.net/zh/operations/postgresql-backups/) · [异地备份](https://docs.solo-vps.smisla.net/zh/operations/offsite-backups/) |
| 确认迁移后能保留哪些数据 | [离线迁移清单](docs/move.zh.md)（预览） |
| 检查现有基础设施 | [观察现有主机](docs/existing.zh.md) |
| 比较当前版本、已审核版本和上游版本 | [跨版本更新](docs/operations/updates.zh.md)（v2.4.1 CLI） |
| 设置告警、历史日志或主机指标 | [可用性](https://docs.solo-vps.smisla.net/zh/operations/external-uptime/) · [日志](https://docs.solo-vps.smisla.net/zh/operations/observability/) · [指标](https://docs.solo-vps.smisla.net/zh/operations/metrics/) |
| 更新或恢复已有安装 | [更新步骤](https://docs.solo-vps.smisla.net/zh/operations/updates/) · [原主机丢失后的恢复](https://docs.solo-vps.smisla.net/zh/disaster-recovery/) |
| 查找命令 | [命令参考](https://docs.solo-vps.smisla.net/zh/command-reference/) |

各组件的检查步骤和恢复限制见[组件升级指南](https://docs.solo-vps.smisla.net/zh/upgrades/)。

## 项目目录

[`bin/solo-vps`](bin/solo-vps) 是命令行入口。`scripts/` 实现各项操作，`ansible/` 用于配置主机，`config/` 提供示例和锁定的版本。用户指南在 `docs/`，自动化测试在 `tests/`，各版本的验证记录在 `reviews/`。

在装有 Make 和 Python 的干净工作副本中运行 `make validate-readme-contract` 检查 README。其他代码检查见[贡献指南](CONTRIBUTING.md)。

## 贡献和支持

欢迎提交错误报告、文档修正和具体改进。请先阅读 [`CONTRIBUTING.md`](CONTRIBUTING.md)。如发现安全问题，请按 [`SECURITY.md`](SECURITY.md) 中的流程私下报告。

[在本地构建文档](docs/documentation-site.zh.md)。

<details>
<summary>🛠️ 项目设计与开发</summary>

- [系统架构](docs/architecture.zh.md)和[产品边界](PROJECT_PASSPORT.md)
- [路线图与验证记录](ROADMAP.md)
- [变更日志](CHANGELOG.md)和[发布流程](docs/release-process.md)
- [文档编写指南](.github/DOCUMENTATION.md)

</details>

## 许可证

可将 Solo VPS 用于自己的项目或为客户部署，可以收取安装费用，也可以将自己的修改保密。再分发时请附上 [Apache-2.0](LICENSE)，保留适用的声明，并在修改过的文件中标明改动。第三方组件仍适用各自条款。

自 2027 年 1 月 1 日起，[补充授权](LICENSES/Solo-VPS-grant.md)涵盖作者在 `v1.7.0` 至 `v2.1.1` 之间的原创修改（含首尾版本）。[许可说明](docs/license-choice.zh.md) · [许可证副本](LICENSES/Apache-2.0.txt)
