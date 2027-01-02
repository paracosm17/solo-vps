# 更新 Solo VPS、Coolify 和 Traefik

此处独立命令用于 **single**。[Mini](../mini.md) 请使用 `bin/solo-vps mini status --profile "$profile"`。不要在成员上执行单机写入。

新版本发布时，先确认安装使用的更新渠道。常规更新请使用 **Reviewed** 并查阅对应的 Solo VPS 发布说明。如果在向导搭建的临时 VPS 上测试 **Stable**，请在该 VPS 上生成计划。实际更改运行环境前，两种渠道都需要准备备份。

## 选择更新渠道

**Reviewed** 默认安装 Coolify 4.7.10。v2.4.0 可以主动选择实验性的 **Stable** 渠道，用于检查同一小版本分支内兼容的补丁。升级 Solo VPS 命令行工具本身不会更新 Coolify。

### Reviewed 更新步骤

在现有 Solo VPS 控制端的 Bash 或 WSL 中运行下文命令，并保留配置、清单和密钥。如果控制端在 VPS 上，以管理员身份进入 `~/solo-vps`。如果旧版向导安装的 Ansible 文件允许同组用户写入，导致注册被拒绝，请从新的受信任源码目录运行 `make runtime-tools`。它会移除默认私有目录结构中当前用户拥有的特定路径的组写入权限。自定义路径和共享目录请单独核对。

## 更新涉及哪些组件

在 Coolify 中按当前显示名称选择现有的本地服务器。新安装使用 `server.hostname`，已自定义的名称会保留。预检时仍可能显示旧的默认名称，升级时会设置新名称。

| 组件 | 更新内容 | 更新方式 |
| --- | --- | --- |
| Solo VPS | 自动化源码和已审核的组件版本 | 从已发布的标签检出新副本 |
| Coolify | 面板、实例数据库和平台容器 | 从新源码目录先运行 `coolify-upgrade-preflight`，再运行 `coolify-upgrade` |
| Traefik | 反向代理镜像 | 先运行 `proxy-upgrade-preflight`，再运行 `proxy-upgrade` |

只更新源码不会更改运行中的容器。如果同时更新 Coolify 和 Traefik，请按 **Solo VPS → Coolify → Traefik → 验证** 的顺序操作。仅执行选定 Solo VPS 版本的发布说明要求的更新。

## 1. 查找经过审核的更新

<a id="v200"></a>

<a id="v210"></a>
<a id="v211"></a>
<a id="v220"></a>
<a id="v230"></a>

### 使用 v2.4.0 命令行工具比较版本

在 Linux 或 WSL 上从已核验的 v2.4.0 源码目录选择以下一条命令。此时保留原来注册的源码。

| 要解决的问题 | 命令 | 读取范围 |
| --- | --- | --- |
| 正在运行什么版本？Solo VPS 审核了哪些版本？Coolify 发布了什么？ | `bin/solo-vps versions` | [注册信息](../command-reference.md)、一次主机观测及 GitHub 发布信息 |
| 如果我是从较老的版本开始呢？ | `bin/solo-vps versions --from-tag v0.2.7` | 仅查阅 GitHub 发布信息，无需注册或访问 VPS |
| 此控制端登记了什么？ | `bin/solo-vps versions --offline` | 仅查看本地注册记录、日志及已检出的版本 |

报告只比较版本。`Observed` 显示运行中的 Coolify、Traefik 和 Sentinel 容器版本。`Registered` 表示控制端注册的源码。`Reviewed` 显示最新已通过审核的 Solo VPS 目标及其验证等级。`Upstream` 单独显示 Coolify 官方的发布消息。如果上游版本更高，请保留已审核的版本，直到 Solo VPS 发布兼容版本。Ubuntu 有重启要求时会单独报告。

**以 v0.2.9 为示例目标。** 从 v0.2.7 出发，已经发布的清单给出 Coolify 4.7.3 → 4.7.8（v0.2.8）→ 4.7.10（v0.2.9）的路径。Coolify 发布 4.7.11 后，路径不会自动添加一步。从 v0.2.6 出发，路径会在 v0.2.7 之前中断，因为它要求 4.6.0，而更早的发行版提供 4.5.3。请保留可用的安装，先调查缺失的升级路径。不要用上游安装脚本跳过这一步。

联机报告返回 `ROUTE_FOUND` 时，**只预览第一步**。对上面的示例，运行 `bin/solo-vps update --plan --tag v0.2.8`。阅读对应的发布说明并完成下文的恢复准备。实际修改仍按对应版本的手动流程执行。每次更新后核对应用、HTTPS、面板和 Sentinel，再确认实际版本。手动更新可能导致命令行的注册记录落后于实际状态。发现不一致时停止，并保留注册和日志。版本规划保留原有注册。对于兼容的普通注册，请使用[独立的源码选择流程](../maintenance.md#select-source)。

主机不可用、观测结果过期、有尚未完成的操作、标签未经核验、代理镜像不同或缺少 Sentinel 记录时，请停止。Traefik 变更需单独审核。容器检查使用经过核验的 x86_64 镜像标识。在 ARM64 上，报告会显示观察到的版本，但不会生成针对该主机的预览。主机就绪须按镜像身份和运行状态共同验证。 [代理指南中的 JSON 和适用范围](../agents.md)

**遇到 GitHub 限流时。** 如果出现 `GITHUB_RATE_LIMIT`，有 UTC 重试时间时请按提示重新检查。仍可用本地 `versions --offline` 检查注册。选择第一步更新之前，请完成联网比较。如果只有 Coolify 的发布信息无法获取，仍能看到 Reviewed 的 Solo VPS 结果。

### 通过当前发布版的 Make 命令检查

在当前项目目录中运行以下命令。

```bash
make updates-check
make updates-plan
```

第一条命令查看 **Solo VPS 和 Coolify** 在 GitHub 上的发布版本，第二条命令离线显示本地计划。Traefik 的已审核版本可以从 Solo VPS 的发布说明和 `config/coolify-release.yml` 查到。

Coolify 的通知只表明官方发布了新版本。通过 **Reviewed** 更新需要有对应的 Solo VPS 发布版，且已验证这次版本过渡。如果尚无此版本，请先保留目前可用的版本。实验性 Stable 渠道另行判断补丁兼容性。

即使上游发布了新版本，已安装的源码仍会使用它审核过的版本。选择一个已发布的 Solo VPS 版本，并查看其说明是否支持从当前安装版本升级。仅更新 Traefik 的兼容性版本可能继续使用原 Coolify 版本。

## 2. 选择发布版本并准备恢复

打开 [Solo VPS GitHub Releases](https://github.com/smisla-net/solo-vps/releases)。查看支持的升级起点、变更的组件及所需操作。当前版本不在支持列表中时，请按文档列出的中间版本逐步更新。

更改运行环境之前，完成以下准备。

- 备份并验证最新的 Coolify 数据库和配置、代理文件和镜像、以及应用数据，并在 VPS 之外保存加密副本。
- 确认管理员 SSH 和服务商的控制台或救援功能可用。
- 等待部署完成。更新期间暂停新的部署及设置更改。
- 检查应用当前的 `/healthz`，保留旧源码目录。

更新时自动生成的本地检查点仅作补充，VPS 丢失时仍需使用在独立位置保存的副本。 [异地备份](offsite-backups.md) · [PostgreSQL 备份](postgresql-backups.md) · [恢复范围](../upgrades.md#rollback-and-recovery)

使用一条命令即可将 Coolify 数据库、配置和代理文件加密后导出到工作电脑。应用数据请另外备份。 [加密导出 Coolify](coolify-backups.md)

## 3. 准备新的 Solo VPS 源码

**早于 v2.1.1 的版本**可能拒绝新的 GitHub 组织地址。请保存 `make paths` 输出，并用原版本完成未结束的操作。跳过下方的 `make source-update-prepare` 命令块，按 [GitHub 所有者变更步骤](../command-reference.md#github-owner)核验完整提交 SHA。保持原目录、`origin` 和注册记录不变。切换前单独检查新目录。

在**旧项目目录**中保存 `make paths` 的输出，然后输入从发布页面取得的准确标签。

```bash
make paths
printf '%s' 'Solo VPS tag from GitHub Releases (v2.4.0): '; read -r RELEASE_VERSION
make source-update-prepare RELEASE_VERSION="$RELEASE_VERSION" && cd "../solo-vps-$RELEASE_VERSION"
```

准备成功后，在新目录中执行以下检查。

```bash
make setup
make paths
make validate
make doctor
make updates-plan
```

所有命令均成功后再继续。新旧目录的配置和清单路径应一致。准备过程会保留旧源码目录，也不会更新 VPS。旧目录中如有本地改动，或目标目录已经存在，请先另行检查。

在原路径保留两份源码。仅准备新目录不会改变启动器或控制端注册。要更新客户端，请使用 [`install --fetch`](../command-reference.md#refresh-launcher)。要切换兼容注册的源码或回退，请按 [`maintenance plan solo` 和 `maintenance apply solo`](../maintenance.md#select-source) 操作。现有观察模式使用[单独的读取器流程](../existing.md)。

## 4. 如果所选版本有要求，更新 Coolify

将面板显示的版本与 `make updates-plan` 及**新源码目录**的发布说明对照。已匹配时，继续检查下一项需要更新的组件。

如果需要执行受支持的更新，请从 **Servers → `server.hostname` → Sentinel → Configuration → Coolify URL** 复制准确的 HTTPS 地址。原有地址以 `/` 结尾时也一并保留。确认 Sentinel 显示 **In Sync**。

```bash
printf '%s' 'Exact Coolify URL from Sentinel settings: '; read -r COOLIFY_SENTINEL_URL
export COOLIFY_SENTINEL_URL
make coolify-upgrade-preflight
```

预检通过且备份已验证后，执行升级。

```bash
COOLIFY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_COOLIFY_UPGRADE_PLAN make coolify-upgrade
make verify-coolify
```

命令会保留本地检查点，并执行经过审核的版本更新。发生错误时停止。 [继续中断的升级](../upgrades.md#interrupted-upgrade)

批准前查看目标 Solo VPS 发布说明中有关数据迁移的内容。即使是 Coolify 的小补丁，也可能删除重复的环境变量项或改写地址格式。回滚源码或镜像无法撤销这些变更。请保留升级前的数据库备份，并在验证结束前暂停修改设置及环境变量。

从 Coolify 4.6.0 开始，版本由镜像标签决定。Solo VPS 会从 `.env` 移除不再受支持的版本覆盖项 `COOLIFY_VERSION`。请将原始 `APP_KEY` 与数据库备份一起保管。现有的 `read`、`write`、`deploy` 令牌在资源授权恰当时仍可执行普通部署；**删除需要新增的 `delete` 权限或 `root`**。不要仅为升级而扩大部署令牌的权限。自定义清理任务应单独核对令牌的范围。主机安全更新由 Solo VPS 负责，因此保留 Coolify 可选的主机补丁功能为关闭状态。


对于 **4.7.8 → 4.7.10**，直接升级到 4.7.10，无需单独安装 4.7.9。对比上游标签，**没有新增数据库迁移文件**。Solo VPS 管理的三个文件（`docker-compose.yml`、`docker-compose.prod.yml`、`.env.production`）与 4.7.8 字节完全相同，已核验的 SHA-256 也没有变化。Coolify 的应用镜像仍会替换为 4.7.10。

请核对以下兼容性和行为变化。

- 4.7.9 更改了服务网络的生成方式。各 Compose 服务只加入其显式声明的网络及所在堆栈的网络。如果还需要通过其他网络通信，请在服务配置中明确声明。对于依赖原有广泛网络接入的应用，下次部署前应检查 Compose 文件。此次平台升级不会强制重新部署运行中的应用容器。
- 4.7.9 将**新建**代理配置的默认 Traefik 镜像改为 3.8.0。现有代理保留自己的镜像。虽然上游已经提供 Traefik 3.8.0 和 3.7.20，此 Solo VPS 版本仍保留现有 **3.7.16**。Coolify 可能另行提示更新代理。Traefik 变更需要单独经过审核的 Solo VPS 版本和独立更新流程。
- 4.7.10 将 PR 预览部署能使用的 Git 凭据限制在应用自身的仓库。如果预览需要其他仓库的私有依赖，请在应用的仓库中显式配置访问权限。
- 新 Pi-hole 模板默认将 DNS 绑定到 `127.0.0.1`，避免成为开放解析器。若要为局域网或 VPN 提供服务，把 `PIHOLE_DNS_BIND_ADDRESS` 设为相应接口的地址。在公网 VPS 上避免绑定到 `0.0.0.0`，因为 Docker 发布的端口可能绕过 UFW。这一默认值适用于新建或更新的服务定义。已有 Pi-hole 资源不会被迁移。
- 4.7.9 修复了将空的 Compose `ports` 和 `volumes` 列表错误序列化为 `{}` 的问题。4.7.10 修复了包含多个变量及默认值表达式时的镜像识别、Caddy 动态配置生成、克隆服务时文件存储的类型、所有者及权限保留，以及代理重启后的服务网络重建。
- 部署 API 现在会返回已排队或正在运行的部署 UUID。部署队列满时，启动或重启端点会返回 HTTP 429。自定义 API 客户端应把返回的已有 UUID 作为正在处理的部署，并将 429 作为队列暂时无法接收新任务的信号。在认定新的应用部署流程已验证之前，请在实际安装的 4.7.10 上核对 Solo VPS 的参考 API 流程。
- 安全更新包括 Laravel 12.74.0、serversideup/php 5.2.2、nginx 1.31.10 和 cloudflared 2026.11.2。PR 预览使用的 Git 凭据范围也收窄了。
- 上游的 `upstream.json` 现按主版本渠道分组列出辅助组件和 Sentinel 版本。辅助组件仍是 1.0.19，Sentinel 仍为 **1.1.5**，用于主机的 Sentinel 镜像摘要没有变化。上游不再将这两个版本同步到 CDN，各组件以自己的发行版为准。Solo VPS 显式固定 Sentinel 版本，这个文件不属于其管理的三个安装文件。

这次从 4.7.8 开始的升级只涉及 Coolify，无需更换 Sentinel、代理、端口或 Compose 文件，也没有数据库迁移。保留现有的事务记录、检查点和继续升级流程。恢复应用部署前，验证 Coolify、PostgreSQL、Redis、Sentinel 和代理状态。

受管理的生产主机记录对 4.7.8 → 4.7.10 的平台更新提供了范围有限的 V5 证据。它不涵盖全新安装的 V4 检查、特定应用的 API 或部署基本验证，也不涵盖独立恢复。 [4.7.10 源码审核](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-29-coolify-4710-source.md) · [上游 4.7.9](https://github.com/coollabsio/coolify/releases/tag/v4.7.9) · [上游 4.7.10](https://github.com/coollabsio/coolify/releases/tag/v4.7.10) · [生产主机验证记录](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-29-coolify-4710-production.md)

对于 **4.7.3 → 4.7.8**，直接升级到 4.7.8，无需先安装 4.7.7。4.7.6 和 4.7.7 更新了 PHP、nginx 和 Node.js 的安全依赖，并限制 PHP-FPM 只能通过容器内的回环地址访问。更新后的生产 Compose 配置为 Redis 启用身份验证，并为 PostgreSQL 明确定义健康检查。Solo VPS 会在升级完成前验证这两个控制平面容器。Sentinel 保持 **1.1.5**（两个已审核的 x86_64 镜像标识），Traefik 保持 **3.7.16**，无需另行升级代理。

恢复部署前，请核对以下上游兼容性变更。

- 4.7.7 的迁移会删除资源和预览中的重复环境变量，保留最后更新的非空值；如果全部为空，则保留最新的一条空记录。资源已保存的 `ws://` 和 `wss://` 域名会改写为 HTTP 或 HTTPS。此前自定义的健康检查响应文本会清空，必要时请重新填写。验证相关设置、HTTPS 和 WebSocket 路由时避免输出秘密值。
- 4.7.8 修复了 4.7.7 引入的、Compose 绑定挂载短写法在路径含变量时出错的问题。只要对应的 **Persistent Storage** 条目仍在，原有卷映射就会继续使用。删除该条目或修改挂载再部署前，请确认卷和原有数据的位置。
- 公开 PR 预览不再收到解析为生产值的变量。请为预览设置独立值。Compose 也更改了从仓库处理 `env_file` 和 `include` 的方式。下次部署时验证 Compose 应用。该 include 功能需要 Compose 2.25 或更高版本，Solo VPS 自己的控制平面不依赖它。
- 确认自定义 API 客户端适配更严格的秘密访问限制及新的 Compose 校验（422），并核对受邀账户的单点登录关联和各数据库独立的备份保留策略。已有的一键部署服务继续使用原有镜像。

生产主机记录对观察到的 4.7.3 → 4.7.8 更新提供了范围有限的 V5 证据，另需验证全新安装、特定应用部署及恢复。 [源码审核](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-26-coolify-478-source.md) · [上游 4.7.8 发布版](https://github.com/coollabsio/coolify/releases/tag/v4.7.8) · [生产主机验证记录](https://github.com/smisla-net/solo-vps/blob/main/reviews/2026-11-26-coolify-478-production.md)

对于旧版 **4.6.0 → 4.7.3**，从 Coolify 4.7.0 开始，新的推送会自动取消队列中已过时的 **Webhook 部署**。Solo VPS 已有的 GitHub Actions API 部署和镜像回滚不会自动取消；`/api/v1/deploy` 的默认值是 `cancel_previous=none`。如果需要保留每个排队构建，在**升级后、恢复 Webhook 推送前**，到对应应用的 `Advanced → Deployment` 中禁用队列任务自动取消功能。API 字段是 `is_auto_cancel_queued_deployments_enabled`。在了解影响之前，不要启用取消正在构建的部署。

Coolify 4.7.x 还收紧了团队、服务器和资源授权。只有部署权限的 API 令牌需要对应资源的写入授权，才能创建预览或更换镜像。只有团队所有者或管理员可通过 API 管理云服务商令牌。部分团队凭据和 S3 操作需要团队级写入权限。遇到意外的 `403` 时，先核对资源授权，避免扩大 CI 令牌权限。SSH 和 Git 主机密钥在首次连接时固定，收到异常密钥变化告警时请核对来源。Resend API 客户端需使用 `resend_from_address` 和 `resend_from_name`，原有值会迁移。旧数据库保留原镜像，新数据库的默认镜像会变化。连续失败的定时任务在超过 24 小时且失败至少 10 次后可能被停用；数据库备份计划不受该规则影响。

对于这次历史更新，Sentinel 目标版本为 **1.1.5**，已审核的起点为 **1.1.3**。Coolify 4.7.3 会根据 Sentinel 心跳发现旧版本并派发内置更新，因此预检允许正常运行的 1.1.3 或已更新的 1.1.5。升级后，Solo VPS 核对 1.1.5 的准确镜像和 API 版本。同步延迟或失败时，**保留事务记录和检查点，查看 Sentinel 和 Coolify 的日志**。不要删除标记、降级数据库或直接重跑升级。Traefik 保持 3.7.16。

请使用 Solo VPS 的升级命令。Coolify 的 **Update** 按钮会绕过其检查点、已核验产物和事务继续检查，属于尚未为此安装验证的路径。

## 5. 如果所选版本有要求，更新 Traefik

新源码目录中的 `config/coolify-release.yml` 指定了目标镜像。预检会核对已审核的来源镜像、代理健康状态、网络和发布的端口。

```bash
make proxy-upgrade-preflight
```

预检通过后，执行更新。

```bash
PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN make proxy-upgrade
```

命令会保存检查点，并通过 Coolify 的内置操作只更换镜像。分析设置、证书和路由配置都会保留。重新创建代理时，入口请求会短暂中断。这是单独确认的更新操作。日常端口配置不会更换代理版本。

如果正在运行的源镜像不在已审核列表中，请停止。遇到中断或需要回滚时，请按 [Traefik 单独操作流程](../upgrades.md#traefik-reverse-proxy)处理。

## 6. 验证更新结果

```bash
make verify
make audit
```

打开 Coolify 面板和实际应用，分别检查 `/healthz`、Sentinel **In Sync**，以及已启用的分析数据是否送达。将新生成的检查点导出到主机之外。至少保留旧源码和备份到结果确认且预定保留期结束。

当组件版本与所选发布版一致、检查通过、应用正常时，更新完成。返回旧源码目录无法撤销 Coolify 数据库迁移。Docker、Ubuntu 及升级失败的恢复步骤见[升级参考](../upgrades.md)。

如果验证未通过，继续暂停部署。记录已变更的组件，保留备份，按相应流程处理后再尝试更新。 [升级后的恢复](../upgrades.md#rollback-and-recovery)

## 实验性的 Stable 更新

在一台通过向导配置、未运行应用的 Ubuntu 24.04 amd64 主机上，4.7.10 → 4.7.11 执行了四项数据库迁移。另一台私有虚拟机在切换后停止了更新进程。Solo VPS 拒绝取消已切换的操作，随后按同一计划继续执行。示例应用的 HTTPS 文件和 PostgreSQL 数据均与更新前一致。虚拟机使用私有地址适配及测试 CA。还在安装对应 Coolify 版本的不同虚拟机上恢复了升级前的备份和迁移后的备份。4.7.11 演练直接调用恢复工具。该补丁仍需验证公网路由切换和服务商环境下的完整恢复。

v2.4.0 的 Stable 支持由向导配置的 Ubuntu 24.04、Ubuntu 26.04 和 Debian 13 amd64 主机。执行器[核对安装记录与实际系统](../setup.md#systems-22)。若不匹配请停止并检查主机。使用原版本完成未结束的操作。

如果计划返回 `DEPLOYMENTS_ACTIVE`，等待已排队和运行中的任务结束，再暂停新部署并重新生成计划。在 Ubuntu 24.04 私有环境中测试时，Stable 发现 Coolify 正在部署便停止。部署结束后，Nginx 容器在补丁更新、重启及重新执行平台配置期间保持相同的 ID、镜像和 HTTP 响应。

### 在 VPS 上试用 Stable {#try-stable-on-the-vps}

在**由向导配置的 amd64 VPS 上**打开可信且独立核验过的 v2.4.0 源码。保留原来的向导目录，以该主机管理员身份运行。Stable 直接读取主机上受保护的安装历史，无需在工作电脑注册。向导须已成功安装集成版 Coolify 4.7.10，并达到 **Dashboard ready**。

```bash
sudo bin/solo-vps update --channel stable --plan
```

只读计划显示已安装版本、目标版本、新增数据库迁移数量、镜像摘要和计划 ID。代理可添加 `--json` 或运行 `sudo bin/solo-vps versions --channel stable --json`。`CURRENT` 表示当前没有可用更新。`STABLE_PATCH` 表示上游提供尚未随 Solo VPS 发行版验证的补丁。退出码 2 表示拒绝执行，不能据此批准更新。

[Coolify 的 Updates 页面](https://coolify.io/docs/core/instance-management/update)与命令读取同一个 Stable 信息源。请保持自动更新关闭，并在受管理 VPS 上使用 Solo VPS 的更新命令。**Upgrade now** 调用的[上游脚本](https://github.com/coollabsio/coolify/blob/v4.7.10/scripts/upgrade.sh)可能替换 Compose 文件，漏掉 Solo VPS 的本地回环端口覆盖配置。Solo VPS 会保留三个已核验的文件，检查 GitHub 历史和 Docker Hub 镜像内容，仅重新创建 Coolify 服务。现有且能识别的健康 Traefik 和 Sentinel 镜像继续使用。遇到新的次版本、安装文件变化、未知镜像或迁移改变时，需要另行审核集成。

**写入流程仍是实验性的。** 仅在临时安装上运行。整个维护窗口中暂停部署、CI 触发器及其他维护操作。创建并验证独立保存的[加密备份](coolify-backups.md)，并确认恢复所需凭据可用。记录应用健康状态。本地检查点包括面板数据库、配置和 SSH 材料；代理状态、应用数据和上传文件请另外备份。

```bash
sudo bin/solo-vps update --channel stable
```

查阅发布链接并输入屏幕上显示的目标版本，以批准这份准确的计划。已获得授权的代理可以传入 `--approve-plan PLAN_ID`。执行进程会重复检查，按摘要拉取镜像、核对镜像修订、检查数据库转储，并记录受保护的操作状态。面板可能短时不可用。成功需要验证新镜像、迁移、私有端口、HTTPS 和新的 Sentinel 报告。另行访问应用 URL，并在**支持 Stable 的源码目录**中，以管理员身份和现有清单运行 `make verify-coolify`。原有 v0.3.0 验证工具仍使用旧的固定版本。

更新后重新生成计划，核对已安装版本。如果没有其他兼容补丁，预期为 `CURRENT` 且新增迁移数为零。如果发现更高版本的补丁，将其作为另一次更新单独审核。`--json` 只用于查询，批准或继续计划时请省略。

中断后先重新生成计划。看到 `TRANSACTION_PENDING` 时，检查报告的阶段，保留 `/var/lib/solo-vps/checkpoints` 中的检查点，并继续使用原源码。确认执行进程已停止并了解当前状态后，运行 `sudo bin/solo-vps update --channel stable --resume PLAN_ID` 继续完成升级。如果中断时未使用的镜像被删，工具可以按原摘要重新获取并验证其身份。如果容器已经重新创建，工具将直接进入验证。遇到 `RECONCILE_CONTAINER`、未知所有权或检查点损坏时，应停止并人工排查。保留检查点和标记。更改版本字符串不会撤销数据库迁移。 [恢复范围和限制](../upgrades.md#rollback-and-recovery)

**在切换前取消。** 拉取失败且决定放弃计划时，先通过 `--plan` 查明计划 ID 和当前阶段，再从原源码目录使用该确切 ID。

```bash
sudo bin/solo-vps update --channel stable --cancel-plan PLAN_ID
```

仅能在 `reserved`、`pulled` 或 `checkpoint` 阶段且切换标记尚不存在时取消。执行进程必须已经退出，原容器、环境及记录的版本也必须仍然一致。取消保留检查点。看到 `PLAN_CANCELLED` 后，再请求新计划。如果拒绝取消，请保留日志并检查原因。一旦开始切换，应继续完成升级。不要通过删除锁或容器来解除阻塞。

**Stable 更新后的日常操作。** 继续用此源码目录生成 Stable 计划及验证。存在有效的 Stable 更新回执时，`make platform` 会验证 Coolify，并跳过权限及代理修复。出现偏差请人工核对。原向导仅用于首次安装，它的 `setup --check` 仍按原固定版本检查，可能返回 `STATE_CHANGED`。保留向导的历史。标准[恢复命令](../disaster-recovery.md)使用 Reviewed 版本。恢复 4.7.11 的导出归档需要相同版本的新实例。保留验证过的升级前副本，记录准确的当前版本。Stable 安装请按其版本恢复方案操作，避免使用 Reviewed 的升级、继续和恢复命令。

## 查看 Stable 更新后的状态

如果冷迁移后面板还能使用，但 Stable 返回 `RECOVERY_REQUIRED`，请按[恢复管理记录的指南](../move.md#recover-management)操作。恢复并验证后的安装仍用原有计划和执行命令。在通过向导配置的 amd64 主机上，Stable 状态检查以及另行批准的补丁更新可以接受匹配的 Docker Hub Traefik 3.8.3 镜像。代理更新和首次安装的固定版本仍由各自流程决定。

对于 v2.4.0，在已注册控制端运行 [`solo-vps status --json`](status-and-logs.md)，如果主机正常且补丁已验证，会返回 `"channel":"stable"`。例如，Coolify 4.7.11 可与已识别的 Traefik 3.8.2 和 Sentinel 1.1.10 一起运行。默认的 `versions` 命令会将主机与 Reviewed 比较，仍可能返回 `VERSION_DRIFT`。如需检查其他补丁，请在 VPS 上运行 `sudo bin/solo-vps update --channel stable --plan`，并保留原注册记录和向导目录。

## 新主机上的 Traefik 3.8.2 或 3.8.3

即使经过审核的升级清单指定 3.7.16，Coolify 4.7.10 也可能启动 Traefik 3.8.2 或 3.8.3。amd64 主机运行正常、其他观测一致且镜像摘要已识别时，`versions --json` 会包含 `proxy_compatibility`。退出码 2 及 `VERSION_DRIFT`、`REVIEW_PROXY` 表示该代理没有经过验证的更新路径，请保留它。不要为使检查通过而降级、拉取浮动标签或编辑清单。遇到其他镜像标识或验证错误时，另行排查。

### Coolify 4.7.10 上的 Sentinel

通过辅助安装流程以 Sentinel 1.1.5 完成初次验证后，新主机曾出现运行正常的 Sentinel 1.1.10。Ubuntu 软件包更新是在此之后才开始的。在 amd64 上，`make verify-coolify` 和 `make verify` 只有在 Docker Hub 镜像标识、Sentinel 代理的 API 版本和配置的 HTTPS 端点均匹配时，才接受这个较新的镜像。保持调试关闭。Reviewed 渠道升级要求使用 1.1.5。使用 1.1.10 时，`versions` 可能在 `sentinel_compatibility` 字段中返回 `VERIFY_ONLY`。Stable 会单独核验固定的 1.1.10 镜像和 HTTPS 端点。在保留向导注册记录的主机上运行 `sudo bin/solo-vps update --channel stable --plan`，再检查其他条件。请在 Coolify 中检查连接地址和 **In sync** 状态。仅凭相同版本号无法核验镜像。

## 监控依赖版本并准备已审核的发布版

在工作电脑上每次轮询运行一次 `bin/solo-vps versions --watch --json`，无需注册。它比较最新发布的 Solo VPS 清单中已验证的版本与 Coolify、Traefik 和 Sentinel 的已发布版本。`MAJOR`、`MINOR` 和 `PATCH` 只表示版本号哪一部分发生变化。等待兼容性审核期间，保留现有固定版本。上游信息不完整或更旧时，命令返回 2。命令不会安装定时器。

v2.4.0 命令行工具可以在所有者审核后准备**一个源码副本**。从能访问 VPS 的已注册控制端运行 `bin/solo-vps versions`。只有报告给出更新步骤时，才将 `TAG` 设为第一步建议的标签。遇到警告时停止并检查恢复路径。分开运行下列命令。

```bash
read -r -p 'First tag from the reviewed route: ' TAG
bin/solo-vps update --plan --tag "$TAG"
```

审核并批准计划后，输入完整 ID。

```bash
read -r -p 'Full approved plan ID: ' PLAN_ID
bin/solo-vps update --prepare "$PLAN_ID" --tag "$TAG"
```

单独检查准备好的候选源码。

```bash
bin/solo-vps update --progress --tag "$TAG" --json
```

仅在批准后，才把预览的完整 ID 设为 `PLAN_ID`。准备过程会在控制端锁内重新检查安装、当前主机、受支持的版本过渡和目标提交，并在当前源码旁创建独立副本和私有标记。它不会激活新目录或更改主机。JSON 进度查询读取本地状态，已完整准备的候选目录可通过 GitHub 核验，无需 SSH。

`NOT_STAGED` 表示本地没有候选源码。`SOURCE_STAGED` 表示源码已验证。在同一控制端，从已注册源码的根目录执行 `cd "../solo-vps-$TAG"`。已有候选目录可跳过 `make source-update-prepare`，在实际修改前按该发布版执行各项检查，并保留已注册的源码。遇到 `STAGING_INCOMPLETE`、`CANDIDATE_CONFLICT` 或不确定上次是否成功时，请保留两个目录和标记，先与所有者核实。准备流程可以复用已经完整验证的副本，不会覆盖不完整的目录。
