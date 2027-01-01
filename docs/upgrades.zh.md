# 组件升级指南

要更新正在运行的 Solo VPS，请先阅读[平台更新步骤](operations/updates.md)。本页介绍各组件的升级条件、验证方法，以及操作中断时的处理方式。

进入维护窗口前，先记录这次要修改的组件。切换 Solo VPS 源码、更新 Coolify、更换 Traefik 镜像和更新 Docker 软件包各有独立的流程。

## 升级前后的安全检查

1. 记录已安装的确切版本，确认目标版本支持从当前版本升级。
2. 确认能用管理员账户通过 SSH 登录，也能进入服务商控制台。验证近期的异地备份，并在隔离环境中演练恢复。
3. 执行组件的只读预检。若发现意外的版本、正在执行的任务或未完成的事务，停止并查明原因。
4. 每次只改一个组件，验证成功后再继续。
5. 运行 `make verify` 和 `make audit`。打开面板和实际应用地址，确认行为符合预期。

如果没有明确的恢复方案，请暂缓在生产环境中执行。切回旧版项目源码无法撤销已完成的运行环境变更。软件包、数据库迁移和外部状态必须按各自的恢复流程处理。

## 检查更新

在工作站的项目目录中运行以下命令。

```bash
make updates-check
make updates-check UPDATE_COMPONENT=coolify
make updates-plan
```

`updates-check` 从 GitHub 读取 Solo VPS 和 Coolify 的公开版本。输出包括确切的源码提交、已审核的 Coolify 目标版本、验证记录和上游发行说明。该命令不会安装发现的版本。`updates-plan` 可离线运行。如果当前提交没有版本标签，程序会报告确切的提交 ID，并将 Solo VPS 的版本比较结果标记为未知。网络失败或 API 限流会终止查询，系统保持原状。

Solo VPS 源码和 Coolify 分别更新。小范围兼容性修复可以随 Solo VPS 补丁版发布。新的 Coolify 补丁无需等待 Solo VPS 的下一个次版本。当前源码和评估命令都使用 `config/coolify-release.yml`。将上游版本用于生产之前，请先阅读发行说明、核对文件校验和、检查源码，并在测试 VPS 上完成升级验证。

## 更新 Solo VPS 源码

**早于 v2.1.1 的版本**可能拒绝新的 GitHub 组织地址。请保存 `make paths` 输出，并用原版本完成未结束的操作。跳过下方的 `make source-update-prepare` 命令块，按 [GitHub 所有者变更步骤](command-reference.md#github-owner)核验完整提交 SHA。保持原目录、`origin` 和注册记录不变。切换前单独检查新目录。

为已审核的版本**新建独立源码目录**。不要在正在使用的目录中运行 `git pull`。每套安装的配置、主机清单和加密状态均位于源码目录之外，新旧版本使用相同的持久化状态。

本流程适用于两个正式发布的版本。从 [GitHub Releases](https://github.com/smisla-net/solo-vps/releases) 选择目标版本，在**旧源码目录**中执行以下命令，把示例标签替换为所选的正式标签。

```bash
read -r -p 'Published Solo VPS tag: ' RELEASE_VERSION
make source-update-prepare RELEASE_VERSION="$RELEASE_VERSION" &&
  cd "../solo-vps-$RELEASE_VERSION"
```

例如，选择 `v0.2.3` 时，命令为 `make source-update-prepare RELEASE_VERSION=v0.2.3`。

旧目录有未提交的变更或目标目录已存在时，命令会停止。检查通过后，命令将指定标签克隆到同级目录并核实标签，不会修改 VPS。在更改主机之前，先检查新源码。

```bash
make setup
make paths
make validate
make doctor
```

对比新旧目录的 `make paths` 输出。配置和主机清单路径必须一致。阅读目标版本的发行说明，仅执行其中明确要求的子系统迁移或生命周期命令。

如果已安装的 Coolify 是新源码支持的起始版本，先运行只读的 `make coolify-upgrade-preflight`，再明确执行升级。升级完成前，新源码的 `make verify` 会拒绝旧运行版本，这是预期行为。如果运行版本已经符合要求，直接运行 `make verify`。最后完成 `make verify` 和 `make audit`。单独切换源码无需执行 `make secure` 或升级 Docker、Coolify。

在新源码通过验证且确认应用健康之前，请保留旧目录。切回旧目录仅恢复自动化脚本，不会撤销已执行的子系统变更。

## 项目自动化和主机配置

每套安装的**控制端状态保存在源码目录之外**。切换版本之前，确认当前状态的位置。

```bash
make paths
```

对于已经审核的 Solo VPS 源码变更，请按以下顺序检查。

```bash
make validate
make doctor
# apply only the intended subsystem/lifecycle operation
make verify
make audit
```

配置结构发生变化时，将持久化配置与 `config/config.example.yml` 对照。保留可回退的源码副本，同时单独准备主机和数据的恢复方案。

### 修复源码后重新验证已有 VPS {#retest-an-existing-vps-after-a-source-fix}

保留现有配置和主机清单。在新目录中执行 `make setup` 和 `make doctor`，然后仅执行发行说明指定的操作。最后运行 `make verify`、`make audit` 并检查应用健康状态。

只要注册或任务仍引用 `~/solo-vps` 等固定路径，请保留原目录。更改自动化路径之前先核对全部引用。保留两份源码、原配置和主机清单。[启动器](command-reference.md#refresh-launcher)和[注册源码](maintenance.md#select-source)各有独立的切换和回退流程。

## Docker Engine 和 Compose

v2.3.0 支持在 Ubuntu 26.04、Ubuntu 24.04 或 Debian 13（amd64） 上使用 **Docker 29.x**。如果软件源仅提供尚未审核的 **Docker 30**，Ansible 角色必须在安装前停止。

Docker 角色将软件包状态设为 `present`。因此，即使出现更新的软件包，**`make docker` 也不会自动升级已安装的 Docker Engine**。

扩大 Docker 支持范围前，维护者应完成以下工作。

1. 阅读上游发行说明和安全公告。
2. 同步调整生命周期策略和角色默认值。
3. 运行 Docker 契约检查、单元测试和质量检查。
4. 在临时目标机上验证 Coolify、端口暴露、应用交付、备份和恢复、`make verify` 及 `make audit`。
5. 验证通过后再调整支持范围。

完成已审核的 Docker 软件包变更后，执行以下检查。

```bash
make verify-docker
make verify
make audit
```

切回旧源码不会降低 Docker 软件包版本。

## Coolify

请严格使用下方指定的起始版本和目标版本。即使三个安装文件完全相同，上游新版本也可能包含数据库迁移。先[比较版本](operations/updates.md)，发现不受支持的升级路径就停止。日常部署令牌仅授予部署权限。Coolify 从容器镜像读取版本。安装、升级或恢复升级时，Solo VPS 会移除已废弃的 `COOLIFY_VERSION` 字段。

**维护者检查。** 在开发目录中运行 `python3 -m scripts.review_coolify_source --help`。提供包含两个标签的官方 Coolify 仓库本地副本、分别核实过的提交 ID 和新标签。离线报告将清单中的当前目标与新标签进行比较，列出文件哈希、迁移变更和原生适配器差异。加上 `--json` 可以生成一份机器可读的结果。比较成功不代表允许安装。改变支持的版本组合之前，先在临时主机上检查数据变化、备份、HTTPS、API 交付和恢复。

**发布状态为 {{ solo_vps_coolify_qualification }}。** 本版审核了以下补丁升级路径。实时通信仍由容器内的 Reverb 提供。请查阅[当前验证记录](https://github.com/smisla-net/solo-vps/blob/main/{{ solo_vps_coolify_evidence }})和[上游发行说明](https://github.com/coollabsio/coolify/releases/tag/v{{ solo_vps_coolify_target }})。

使用下方的 Solo VPS 升级命令。Coolify 的 **Update** 按钮和自动更新会绕过检查点、已审核的文件哈希和事务续执行检查，因此不适用于本安装方式。

Solo VPS 通过已审核并锁定版本的集成管理 Coolify，主机和 Docker 的配置仍由 Solo VPS 负责。

当前源码支持以下起始版本和目标版本。

```text
previous supported Coolify: `{{ solo_vps_coolify_origin }}`
current supported Coolify: `{{ solo_vps_coolify_target }}`
transition:                 {{ solo_vps_coolify_origin }} -> {{ solo_vps_coolify_target }}
AUTOUPDATE=false
```

`make update` 和 `make platform-lifecycle-plan` 仅生成计划。

### 预检

在已有主机上准备好本版源码后，执行 `make firewall` 限制代理入站流量，再运行 `make verify-firewall`。保持管理员 SSH 会话和服务商恢复通道可用。必须先完成这项主机防护才能升级平台。主机重启后，该保护也会在 Docker 恢复容器之前执行。

在升级前，先在旧版 Coolify 的 **Servers → `server.hostname` → Sentinel → Configuration → Coolify URL** 填入当前可用的面板 HTTPS 地址。启用并同步 Sentinel，确认状态为 **Sentinel In Sync**。管理端口 `8000` 和 Sentinel 端口 `8888` 必须保持私有。随后运行以下命令。

```bash
COOLIFY_SENTINEL_URL=https://coolify.example.com make coolify-upgrade-preflight
```

预检会核对受管安装、确切的版本组合、Docker 支持范围、运行健康状态、管理端口是否仅绑定回环地址、Sentinel 的 HTTPS 端点和特权边界、`AUTOUPDATE=false`，以及是否存在未完成的安装或升级事务。Sentinel 检查程序只能确认本地健康状态和配置。还要在界面确认 **Sentinel In Sync**，才能证明数据送达。

### 执行升级

实际修改环境的步骤需要明确确认。

```bash
COOLIFY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_COOLIFY_UPGRADE_PLAN \
COOLIFY_SENTINEL_URL=https://coolify.example.com \
make coolify-upgrade
```

变更之前，程序会在 `/var/lib/solo-vps/checkpoints/coolify-*` 创建仅 root 可访问的本地检查点。它包括 Coolify 数据库的自定义格式转储、`source` 目录归档（包含 `.env`）、SSH 密钥、归属标记和 SHA-256 校验信息。`pg_restore --list` 检查转储失败时，程序会停止升级。无论升级成功与否，检查点都会保留，路径记录在 `.solo-vps-upgrading` 中。创建它无需 S3 或 restic。

检查点包含敏感信息，不含应用数据。VPS 丢失时，本地副本也会丢失。检查归档不能代替恢复演练。升级前请暂停部署、面板设置和环境变量变更。如果已启用异地备份，还要运行 `make backup-now`、`make backup-check` 和 `make backup-restore-test`，并确认已有最新的 Coolify 实例数据库备份。

若无法安全地继续升级，保留检查点，在另一台运行原版本的测试实例上评估恢复方案。目前无法自动恢复本地检查点。升级通过验证并达到自定的保留期限之后，才可手动清理旧检查点。

### 升级中断 {#interrupted-upgrade}

升级中断或失败后，Solo VPS **不会自动降级 Coolify**。此时**数据库迁移**可能已经执行，只恢复旧容器镜像可能导致应用与数据库结构不兼容。

先排查原因。如果确认可以沿同一条受支持的路径继续升级，请执行以下命令。

```bash
COOLIFY_UPGRADE_RESUME_CONFIRM=I_HAVE_REVIEWED_THE_INTERRUPTED_COOLIFY_UPGRADE \
make coolify-upgrade-resume
```

其他情况下，使用已验证的恢复材料进行灾难恢复。切勿为了绕过安全检查而删除事务标记。

## Traefik 反向代理 {#traefik-reverse-proxy}

先更新 Coolify。在控制端当前使用的项目目录中执行以下命令。

```bash
make proxy-upgrade-preflight
PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN make proxy-upgrade
make verify
make audit
```

已审核的镜像和源码标识保存在 `config/coolify-release.yml`。命令通过 Coolify 原生的 Save 和 Start 操作仅修改镜像字段。分析设置、动态配置和证书保持不变。代理必须已由项目管理、运行正常且仅使用 TCP 80 和 443。遇到未知内容、配置偏差或原生重启无法保留的网络时，命令会停止。现有的应用容器会保留，重建代理时入站请求将短暂中断。

在生产环境执行前，先在主机之外保存并验证最新的加密备份，覆盖 Coolify 数据库与配置、代理文件和镜像。升级程序在 Save 前会创建仅 root 可访问的 `/var/lib/solo-vps/checkpoints/proxy-*`，其中包含配置、代理文件、旧镜像归档和校验和。随后请导出该检查点。升级成功后，除了验证和审计，还要检查应用 HTTPS 地址与分析数据的接收情况。

若升级中断，请检查保留的检查点，再使用 `PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN make proxy-upgrade-resume`。要恢复原配置和镜像，请执行以下命令。

```bash
PROXY_UPGRADE_CONFIRM=I_HAVE_REVIEWED_THE_PROXY_UPGRADE_PLAN \
PROXY_UPGRADE_CHECKPOINT=/var/lib/solo-vps/checkpoints/proxy-EXAMPLE make proxy-upgrade-rollback
```

回滚通过 Coolify 恢复配置和镜像，并锁定记录中的旧镜像摘要。原生启动需要访问镜像仓库。拉取失败时，程序会在重建前停止。回滚保留现有证书，也不会解压代理文件归档。人工审核后可以使用该归档手动恢复。存在并发变更或其他未完成事务时，自动恢复会停止。常规代理端口校正不会更新 Traefik。

## 控制端和项目依赖版本

依赖变更属于源码维护。请在以下文件中查看指定版本。

| 组件 | 版本来源 |
| --- | --- |
| `community.general` | `ansible/requirements.yml` |
| Ansible 质量检查工具 | `tools/qa-requirements.txt` |
| SOPS 和 age | `tools/secrets-toolchain.json` |
| restic | `ansible/roles/backup/defaults/main.yml` |
| Python 示例镜像 | `examples/hello-app/Dockerfile` |
| 应用使用的 GitHub Actions | `templates/github-actions/hello-app-ci.yml` |
| Docker 生命周期 | `docs/contracts/platform-lifecycle-policy.yml` |
| Coolify 版本和组件 | `config/coolify-release.yml` |

每次只更新一类依赖。先查阅上游说明，修改对应文件中的版本，再运行该组件的检查和测试以及 `make validate`。如果变更会影响实际运行，还需要在集成环境验证。不要为了方便将固定版本替换为浮动的 `latest`。

## SOPS、age 和 restic

更新 SOPS 和 age 时，根据已审核的版本修改 `tools/secrets-toolchain.json`。在淘汰已验证的旧工具前，重新运行项目的加密和工具链检查。

restic 的版本和哈希在 `ansible/roles/backup/defaults/main.yml` 中维护。请勿用 `restic self-update` 管理 Solo VPS 的 restic 版本。

完成已审核的 restic 变更后，执行以下检查。

```bash
make validate-backup-tooling
make backup-tooling
make verify-backup-tooling
```

若已配置实际备份仓库，还要确认能正常读取仓库并恢复数据，才能认定运行验证通过。

## 可选模块

只有启用的模块才需要纳入维护计划。Tailscale、Grafana/Alloy、错误跟踪、pgAdmin 和终端自定义设置不应强制触发无关的核心组件升级。

为每项启用的模块单独记录版本来源、验证步骤、恢复方式和数据影响。

## 回滚和恢复 {#rollback-and-recovery}

项目没有通用的 `make rollback`。

| 变更 | 恢复方式和限制 |
| --- | --- |
| Solo VPS 源码 | 切回已审核的源码副本，运行环境可能仍需单独恢复 |
| SSH、防火墙、sudo | 使用服务商恢复通道和已验证的管理员账户 |
| Docker | 按软件包和运行环境的具体情况恢复 |
| Coolify | 明确确认后继续升级或执行灾难恢复，不自动降级 |
| SOPS 和 age | 在新版通过加密检查前保留经过验证的旧工具 |
| restic | 在验证仓库和恢复兼容性之前保留已知可用的客户端 |
| 应用镜像 | 仅回滚容器镜像 |
| 数据库、表结构和数据 | 用数据库备份恢复，切换镜像不会回滚数据 |

恢复路径还不明确时，请暂缓生产变更。

## 升级检查清单

升级前逐项确认。

```text
[ ] 确认当前版本和目标版本的完整版本号
[ ] 确认目标版本在已审核的支持范围内
[ ] 已阅读发行说明和安全公告
[ ] 已验证备份和恢复所需的条件
[ ] make validate 通过
[ ] make doctor 通过
[ ] 子系统只读预检通过
[ ] 对影响运行环境或数据的变更，已安排临时环境验证
```

升级后逐项确认。

```text
[ ] 子系统验证通过
[ ] make verify 通过
[ ] make audit 没有原因不明的新问题
[ ] 已检查应用的公网访问和实际行为
[ ] 已保留恢复所需的材料
[ ] 已记录源码和版本信息
```

## 当前限制

- 源码更新使用已发布的标签和独立目录，安装状态保留在外部数据目录。
- v2.3.0 在 Ubuntu 26.04、Ubuntu 24.04 或 Debian 13（amd64） 上支持 Docker 29.x，不自动升级主版本。
- 当前生命周期流程仅支持清单指定的 Coolify 版本组合。
- 各可选模块独立维护自己的升级和恢复流程。

任何可能影响数据或控制面板恢复的变更，都应先阅读[灾难恢复指南](disaster-recovery.md)。
