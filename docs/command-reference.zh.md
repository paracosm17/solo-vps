# 命令参考

**[一个 Coolify 控制面板、独立入口与多台应用服务器](regional.md)** · 调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。

在有完整源码的可信控制端运行 `bin/solo-vps mcp start --goal setup`。请参阅 [Solo MCP 指南](mcp.md)，仅选择所需的连接。安装后若要部署轮询机器人，先以 `goal=poll` 调用 `solo_start`，再调用 `solo_status`。如需跨 NAT 连接，请选择 `goal=nat-link`。不要在聊天中索取凭据。更改之前将计划交给所有者审核。响应丢失时请使用 `solo_operation`。 · [NAT 私有链路](nat-link.md)

先用 [`solo-vps agent`](orientation.md) 查看客户端版本和指南。`--here` 检查本机说明文件。`--result -` 从标准输入读取一份受支持的 JSON 结果。三种方式都无需 SSH。

用 [`diagnose --brief --result -`](receipts.md) 从标准输入读取一份受支持的结果。省略 `--result -` 会使用已注册的控制器，可能连接服务器。

[比较部署位置](advisor.md)需要完整源码。`advisor demo` 使用示例，`advisor prepare` 和 `advisor compare` 读取本地文件，`advisor sample` 在一台主机上采集本地指标。只有 `nodes status --advisor-round` 会访问 Coolify。

在完整源码中通过 `autopilot maintenance` [委托安全更新](delegation.md)。管理员准备请求、导入离线签名或撤销授权。智能体仅可调用 `status` 和 `run`。

在完整仓库中，`rebuild inspect` 可离线检查加密备份。[重建主机](rebuild.md)介绍如何通过 SSH 规划备份、恢复原主机、隔离和私有还原。

完整仓库中的 `maintenance` 提供 `status`、`plan`、`apply`、`resume` 和 `cancel`。详见[维护窗口](maintenance.md)，包括管理员和 root 的职责、软件包范围和中断后的处理。

在控制端的完整源码目录运行 `bin/solo-vps migrate status --state "$m"`，通过 SSH 检查两个[可迁移服务](portable.md)。完成内网验证前请勿恢复公共流量。

在可信控制端使用专用配置[管理部署节点](workers.md)。`bin/solo-vps worker status --state "$w"` 通过 SSH 检查该主机。使用 `nodes status` 单独检查面板记录。

在 Linux 上从 **v2.4.1 完整源码**运行 `bin/solo-vps nodes demo`，了解[服务器清单](nodes.md)。`nodes list` 读取所有者提供的清单。`nodes status` 通过本地 Docker 访问 Coolify。令牌、Docker 权限和审批权由受信任的操作员保管。`FULL_SOURCE` 表示安装版 CLI 未包含这项实验功能。

对于由外部团队管理的入口，请[先查看各方提供的快照](existing.md)，保留两份控制器注册记录。

此处独立命令用于 **single**。[Mini](mini.md) 请使用 `bin/solo-vps mini status --profile "$profile"`。不要在成员上执行单机写入。

设置新 VPS 时，请先阅读[快速开始](quick-start.md)。对于现有安装，以配置服务器的用户身份在 Linux 控制端打开项目。运行 `make paths` 查看当前使用的文件。使用 `make help` 查找安装命令，或使用 `make help-ops` 查找维护命令。

**[Mini](mini.md)** 在 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13（amd64） 上为一台应用服务器增加一个独立 HTTPS 入口。可信执行器可以运行已签署的计划。默认仍为单机安装。

```bash
bin/solo-vps inspect --json
bin/solo-vps autopilot --profile "$HOME/.config/solo-vps/mini.json"
```

在完整源码目录运行 `sudo bin/solo-vps charts local` 可检查面板内置图表。独立节点请使用 [`charts init`、`plan`、`apply`、`status`、`check` 和 `restore`](charts.md#sensor)。每次 `apply` 都需要独立计划和独占操作时段。

<a id="v200"></a>

<a id="v210"></a>
<a id="v211"></a>
<a id="v220"></a>
<a id="v230"></a>

## v2.4.1 的工作流程

请在经审核的 v2.4.1 源码目录中运行这些命令。

| 任务 | 首条命令 | 结果 |
| --- | --- | --- |
| [服务器状态](operations/status-and-logs.md) | `bin/solo-vps next` | 根据主机状态和最近的报告给出一项建议。需要注册。 |
| [异地备份](backups-restic.md) | `bin/solo-vps backup` | 交互式预览。只有使用 `--run` 并在终端确认，才会更改目标。 |
| [迁移](move.md) | `bin/solo-vps move --plan` | 给出需补齐的项目或按顺序编排的私有演练步骤。 |
| [诊断](agents.md) | `bin/solo-vps diagnose` | 查看证据和下一步。使用 `--brief` 获得供智能体读取的简短结论。 |
| [上游版本变更](operations/updates.md) | `bin/solo-vps versions --watch` | 执行一次提示性查询，不依赖主机。 |
| [暂存源码](operations/updates.md) | `bin/solo-vps update --progress --tag "$TAG"` | 检查中断后候选版本的状态。 |

### 更新启动器 {#refresh-launcher}

从完整可信的 v2.4.1 源码运行 `bin/solo-vps install --fetch`。命令会找到最新发布的稳定版，将其下载到临时存储。要限定发布版本，加入 `--tag "$CLI_TAG"`，也可指定 `--commit "$COMMIT"`。省略 `--fetch` 时，直接使用该标签对应的已验证源码安装。如果发行版不含兼容的 CLI 文件，会在切换启动器前停止。安装后运行 `~/.local/bin/solo-vps --help` 进行检查。注册信息和服务器版本独立于启动器。

<a id="github-owner"></a>

### GitHub 仓库所有者变更

官方仓库为 [smisla-net/solo-vps](https://github.com/smisla-net/solo-vps)，ID 为 `1385408074`。本分支的新下载仅接受 ID 为 `375163361` 的组织 `smisla-net`。旧注册记录和指南可以保留原名称。请保留这些记录和已安装工作副本的 `origin` 地址，用原版本完成未结束的操作。

v2.1.0 客户端可能会拒绝新地址。要切换至已发布的 v2.4.1 客户端，请将 `COMMIT` 设为通过可信发布记录核实的完整 40 位提交 SHA。附注标签有独立的 SHA。在装有 Git、Python 和 PyYAML 的 Linux 控制端，在 Git 之外的私有目录运行以下命令。新路径必须未被占用。出错时请停止。

```bash
(
  set -eu
  umask 077
  test ! -e solo-vps-2.4.1 && test ! -L solo-vps-2.4.1 || exit 1
  git -c http.followRedirects=false clone --branch v2.4.1 --depth 1 \
    "https://github.com/smisla-net/solo-vps.git" solo-vps-2.4.1
  cd solo-vps-2.4.1
  head=$(git rev-parse HEAD)
  test "$head" = "${COMMIT:?}"
  dirty=$(git status --porcelain --untracked-files=all)
  test -z "$dirty"
  bin/solo-vps install --tag v2.4.1 --commit "$COMMIT"
)
```

检查 `~/.local/bin/solo-vps agent` 返回的 `release`。在已注册的客户端上，`~/.local/bin/solo-vps versions --offline --json` 应返回 `LOCAL_ONLY` 和原注册版本。

**回退顺序。** 如果已经切换注册记录，请先从完整的 v2.4.1 工作副本选择保留原地址 `origin` 的 v2.1.0 同级目录。单独批准计划并检查 `maintenance status solo`、`status --json`、`next --json` 和 `diagnose --brief`。即使离线，v2.1.0 启动器也会拒绝新的 `origin`。迁移后请使用 v2.4.1 在线查询和下载版本。

如需恢复 v2.1.0 启动器，请在保留的 v2.4.1 工作副本中使用已核实的上一版 SHA 运行 `bin/solo-vps install --fetch --tag v2.1.0 --commit "${PREVIOUS:?}"`。

如果上一版是 **v2.1.1**，请在开始前保留它的目录和完整 SHA。回退时先[选择该目录](maintenance.md#select-source)，核对注册记录，再从完整的 v2.4.1 源码运行 `bin/solo-vps install --fetch --tag v2.1.1 --commit "${PREVIOUS:?}"` 恢复启动器。检查 `versions --offline`。回退客户端不会撤销服务器变更。

保留原工作副本的 `origin` 和注册记录。双向[切换已注册的源码](maintenance.md#select-source)都需要在完整的 v2.4.1 工作副本中单独制定计划。对于[观察模式](existing.md)，请保留旧配置并单独验证读取程序的选择。更新启动器不会更改服务器、备份或智能体权限。

## 运维 CLI

在 v2.4.1 源码目录中，可在 `setup`、`move`、`next`、`status`、`logs`、`versions` 或 `update --plan` 后添加 `--issue`，生成[本地 Markdown 草稿](agents.md)。该选项进入只读模式，并保留查询的网络要求和退出码。每次只能选择一种输出格式。不能将它与 `--json`、创建清单或批准更新结合使用。

在新 VPS 上，[安装向导](setup.md)从服务器上的完整 v2.4.1 源码运行。`bin/solo-vps setup` 是交互式命令。`setup --check` 和 `setup --json` 只检查本地依赖和交接状态，不会触发更改。`install` 只安装启动器。

对于现有服务器，从已注册的 Linux 控制端运行 `bin/solo-vps next` 开始。它根据当前状态和最后一份报告给出建议，不会修改服务器或联系 GitHub。使用 `status` 和 `logs` 查看详情。退出码为 2 时暂停，并与所有者一起复核原因。

机器可读查询见[供智能体使用的只读 JSON](agents.md)。

使用 [`bin/solo-vps versions`](operations/updates.md)将已注册安装与公开发布的 Solo VPS 和 Coolify 版本比较。用 `versions --from-tag v0.2.7` 在不连接主机的情况下检查已发布的迁移路径，或用 `versions --offline` 离线检查本地注册信息。这些查询都可追加 `--json`。查询不会批准或执行更改。

更换服务器前，在本地电脑上运行一次 [`bin/solo-vps move --init`](move.md) 创建私有清单。通过 `bin/solo-vps move` 或 `bin/solo-vps move --json` 读取。两种报告都可以离线读取，无需注册。用 `--inventory FILE` 选择其他清单，或用 `--kit FILE` 读取指定恢复包。

### 注册现有安装 {#register}

使用已有的 Linux 控制端及可用的配置和 Ansible 清单。以安装所有者身份打开**管理这台 VPS 的发行版**的干净源码副本。注册时会对照 GitHub 发布信息检查仓库、标签和提交。通过 ZIP 解压且没有 Git 元数据的副本无法注册。

本例假定安装使用的是官方仓库中已验证的 v2.4.1。确认 `make paths` 显示的是预期配置。如果已注册，请直接使用 `next`。

```bash
bin/solo-vps register --source "$PWD" --tag v2.4.1
```

看到 `Registered installation` 后，查询一项建议。

```bash
bin/solo-vps next
```

如果退出码为 2，请先检查原因。使用 `bin/solo-vps status` 查看实时检查，或使用 `bin/solo-vps logs` 查看历史。启动器可以比注册版本更新。例如，如果在由 v0.2.9 管理的服务器上单独安装了 v2.4.1 启动器，在从已安装的 CLI 调用 `solo-vps register` 时，仍要使用 **v0.2.9 的源码路径和标签**。

对于自定义安装，可在注册时传入 `--config`、`--inventory`、`--playbook`（ansible-playbook 可执行文件）和 `--collections`，或导出对应的 Make 覆盖参数。使用 `SOLO_VPS_STATE_DIR` 选择其他安装，后续调用需要保持相同设置。如果发生冲突，确认所需的源码和状态目录。详见[持久化文件目录结构](state-layout.md)。

CLI 接受静态 YAML 清单，且 `all.hosts` 下只能包含一个主机。`ansible_host` 和 `ansible_user` 必须与配置的主机和受管理的管理员匹配。可选设置包括 `ansible_connection: ssh`、`ansible_port` 和 `ansible_ssh_private_key_file` 的字面路径。CLI 将这些设置的一份隔离副本传给 Ansible。使用普通 SSH 主机验证时，由运维人员的 SSH 配置解析别名。即使 SSH 将清单中的别名解析到另一个可信主机，只读目标绑定仍使用清单中的别名。

`status` 和 `logs` 均可在不访问 GitHub 的情况下运行。Status 分别显示已注册的源码版本、受管理的安装标记和当前运行的容器版本。`UNKNOWN` 表示缺少实时证据，`STALE` 表示观测超过五分钟，`DRIFT` 表示版本相互矛盾。`logs` 显示最近完成的 Solo VPS 报告及日期。生成计划需要访问 GitHub。`update --plan --tag vX.Y.Z` 选择确切的已发布版本。未经审核的迁移路径、未完成的操作或代理不匹配都会阻止计划。规划 Coolify 版本变更前，请在私有配置中设置 `coolify.sentinel_url`。原有的 Make 计划命令行为不变。

[Stable 补丁检查](operations/status-and-logs.md)成功后，`status --json` 返回 `"channel":"stable"` 和退出码 0。`expected` 字段仍保留 Reviewed 固定版本。此时 Solo VPS 接受已知的 Traefik 3.8.2 和 3.8.3 镜像。Reviewed 计划仍要求使用发布清单固定的版本。

如果代理版本或摘要无法识别、无法获得必要的观测，或有待完成的操作，`status` 会返回 2。如果计划结果为 `NO_OP`，运行 `solo-vps update --approve-plan <PLAN_ID>` 确认，并使用与生成计划相同的标签。CLI 会重新检查当前状态，并将结果写入 `logs`。在终端中，`solo-vps update` 会提示输入显示的 ID。Reviewed 渠道不会激活源码或应用平台变更，也不支持 `solo-vps update --resume`。

### 固定 SSH 主机密钥

要将实时观测和计划批准绑定到指定主机密钥，请获取服务器的 OpenSSH Ed25519 主机公钥，并通过可信、独立的渠道核实它的 `SHA256:` 指纹，例如服务商的恢复控制台。在控制端，将 `ACTIVE_SOURCE` 设为当前使用的 v2.4.1 源码目录，将 `HOST_KEY_FILE` 设为公钥文件，将 `HOST_KEY_FINGERPRINT` 设为独立核验后的指纹。对于已有注册，请使用原有的源码和控制端参数。

```bash
bin/solo-vps register --source "$ACTIVE_SOURCE" --tag v2.4.1 \
  --host-public-key "$HOST_KEY_FILE" --confirm-host-key "$HOST_KEY_FINGERPRINT"
```

固定密钥时默认采用清单中的地址和端口。如果清单使用 SSH 别名，请用 `--connect-host ADDRESS` 指定真实 IP 或 DNS 名称。用 `--connect-port N` 指定不同的端口。使用固定主机密钥的 SSH 连接会直接连接主机，并跳过控制端的用户级和系统级 SSH 配置。OpenSSH 仍可以使用默认的客户端密钥、运维人员的 SSH agent，以及清单中的密钥路径。

运行 `bin/solo-vps status` 验证连接。固定后重新生成计划，因为批准范围现在包含密钥和连接地址。注册允许再次指定相同的密钥和地址，会拒绝冲突的密钥或地址。控制端操作尚未完成时，会阻止新的注册。更改已固定密钥的功能仍在规划中。

## 查找更新

`make updates-check` 只查询 GitHub 的公开版本，不执行安装。用 `UPDATE_COMPONENT=coolify` 或 `UPDATE_COMPONENT=solo-vps` 缩小查询范围。`make updates-plan` 在离线模式下报告源码身份和经审核的 Coolify 目标版本。按照[升级指南](upgrades.md)准备指定标签的源码副本，或单独升级平台。

### 实验性的 Stable 渠道

只在一次性测试服务器上应用补丁。

在 v2.4.1 中，可在通过向导安装的 [受支持的 amd64](setup.md#systems-22) VPS 上运行 `sudo bin/solo-vps update --channel stable --plan`。追加 `--json` 获取只读报告。应用更新需要确认。如果已有未完成的计划，可将 `--plan` 替换为 `--resume PLAN_ID` 以继续，或者用 `--cancel-plan PLAN_ID` 在切换前放弃尚未执行的计划。请先[检查所处阶段和恢复要求](operations/updates.md)。

**从 0.x 或 1.0.x 更新启动器。** 在控制端使用经验证的完整 v2.4.1 源码安装。旧版启动器可能仅下载部分文件。如果 status、inspect、fleet, Mini、Autopilot 或 Stable 返回 `INCOMPLETE_CONTROLLER`，使用同一标签和提交执行下列命令。安装器保留旧目录，并切换到完整的 v4 目录。保留原向导目录。

`fleet` 需要 v4。请从完整且已验证的源码运行 `custody collect` 和联网的 `reader` 操作（`FULL_SOURCE`）。使用原始代码完成待处理的 Stable 操作。回退时请用新安装器指定已验证的旧标签和提交。

```bash
bin/solo-vps install --fetch --tag v2.4.1 --commit "$COMMIT"
~/.local/bin/solo-vps fleet demo
~/.local/bin/solo-vps custody check --help
```

### 迁移后恢复管理

冷迁移后，从 root 用户的完整源码目录使用 [`recover-management`](move.md#recover-management)。先执行带 `--plan --json` 的只读预览。审核后才能使用 `--approve-plan PLAN_ID`。回滚使用独立的 `--rollback ROLLBACK_ID`。已安装的启动器不包含此恢复工具。

## 常规安装流程

按照[快速开始](quick-start.md)使用每一步指定的账号和目录。第一处失败时就应停止。用下表核对步骤；完整命令和确认操作以安装指南为准。

| 命令 | 更改位置 | 结果 |
| --- | --- | --- |
| `make setup` | 控制端 | 准备工具、本地状态和控制端密钥 |
| `make apply` | VPS 和控制端 | 应用或继续主机设置，验证结果，并在清单中选择管理员 |
| `make secure` | VPS，影响访问权限 | 确认管理员可从新会话登录、恢复控制台可用后，限制 SSH 访问 |
| `make platform` | VPS | 安装并验证所选 Coolify 版本 |
| `make verify` | 只读 | 检查主机并汇总平台状态 |

## 安装和访问辅助命令

| 命令 | 用途 |
| --- | --- |
| `make paths` | 查看正在使用的源码、配置、清单和状态目录 |
| `make controller-check` | 安装前核对本地依赖 |
| `make ssh-key` | 创建或复用控制端密钥。个人电脑的 SSH 密钥应单独保管 |
| `make init` | 在 Git 工作区之外创建缺少的配置和清单，保留现有文件 |
| `make human-admin-key-file` | 从指定的 `.pub` 文件导入管理员**公钥** |
| `make human-admin-key-stdin` | 从标准输入读取同一公钥 |
| `make use-bootstrap` / `make use-admin` | 选择初始账号或受管理的管理员进行诊断。常规安装会自动切换 |

当控制端在 VPS 上时，请按照[管理员密钥说明](admin-access.md)操作。私钥留在本地电脑。

## 诊断与验证

从当前使用的控制端运行以下检查。

| 问题 | 只读命令 |
| --- | --- |
| 为什么安装停止了？ | `make doctor` 执行本地诊断和远程预检 |
| 目标主机是否兼容？ | `make preflight` 检查系统和配置 |
| 安装是否通过？ | `make verify` 执行综合检查 |
| 哪些安全措施已启用？ | `make audit` 检查访问权限和端口暴露情况 |
| 哪些容器正在运行？ | `make ops-status` 显示容器名称和资源用量 |

查看近期日志时，从 `make ops-status` 复制容器名。在控制端的 Bash 中运行下面的命令，按提示粘贴容器名。`TAIL` 接受 1 至 1000 行。请私下检查可能包含敏感信息的输出。

```bash
read -r -p 'Container name: ' CONTAINER
make ops-logs CONTAINER="$CONTAINER" TAIL=100
```

## 主机组件

检查单个组件时，从右栏命令开始。左栏命令可能修改服务器，运行前请阅读对应指南。

| 应用更改 | 验证 |
| --- | --- |
| [`make firewall`](firewall.md) | `make verify-firewall` |
| [`make updates`](automatic-updates.md) | `make verify-updates` |
| [`make docker`](docker-host.md) | `make verify-docker` |
| [`make ssh-harden`](ssh-hardening.md) | `make verify-ssh` |
| [`make coolify`](coolify-installation.md) | `make verify-coolify` |

`make bootstrap` 只配置基础主机。SSH 加固和 Coolify 安装分别进行。首次安装使用 `make apply`。

## 备份命令

先按照 [restic 指南](backups-restic.md)配置存储和凭据。快照包含选定的文件。数据库需要单独转储。

| 命令 | 作用 |
| --- | --- |
| `make backup-readiness` | 检查本地策略，不连接存储 |
| `make backup-tooling` / `make verify-backup-tooling` | 安装或检查固定版本的 restic |
| `make backup-runtime` / `make verify-backup-runtime` | 安装或检查仅 root 可访问的文件和定时器单元。定时任务保持关闭 |
| `make backup-repository-init` | **写入存储。** 初始化新的加密仓库 |
| `make backup-repository-adopt` | 使用前检查现有仓库 |
| `make backup-status` / `make backup-check` | 显示快照距今的时间，或检查完整性和时效性 |
| `make backup-now` / `make backup` | 创建快照。第二条命令还会验证结果 |
| `make backup-restore-test` | 将最近一个匹配的快照恢复到临时目录 |
| `make backup-schedule-enable` | 检查通过后启用每日定时任务 |
| `make backup-retention-plan` | 预览哪些快照将被删除 |
| `make backup-retention-apply` | **删除远程数据。** 必须明确确认经审核的保留策略 |

## 数据库备份与恢复

[Coolify 负责管理备份计划](database-backups.md)。从该指南中获取数据库和存储的标识符。各命令的用途如下。

- `make database-backup-plan` 离线预览所需的计划。`make database-backup-adopt` 将匹配的现有计划记录在本地。
- `make database-backup-configure` 更改受管理的计划。`make database-backup-trigger` 启动一次新备份。`make database-backup-verify` 检查最近一次运行。
- `make database-restore-inspect` 检查下载的归档。**`make database-restore-exercise` 会写入一次性的空数据库。** 切勿选择生产数据库。

## 恢复

`make recover` 只打印说明。[在替换的 VPS 上恢复](disaster-recovery.md)需要备份文件、Coolify 实例数据库、各应用数据库及其密钥。

## 平台生命周期和升级

应用更改前，先[确认支持的迁移路径](upgrades.md)。

| 命令 | 作用 |
| --- | --- |
| `make update` | 显示源码和平台计划，不更新主机 |
| `make source-update-plan` | 说明如何为已审核标签准备单独的源码副本 |
| `make platform-lifecycle-plan` | 列出支持的 Docker 和 Coolify 版本 |
| `make coolify-upgrade-preflight` | 检查兼容性，不执行升级 |
| `make coolify-upgrade` | 在备份检查和明确批准后更新 Coolify |
| `make coolify-upgrade-resume` | 继续一个已知的中断升级，使其向目标版本推进 |

## 监控

- [可用性监控](operations/external-uptime.md)。用 `make uptime-plan UPTIME_HEALTH_URL=https://app.example.com/healthz` 预览监控配置。完成故障与恢复演练后，用 `make uptime-evidence` 记录测试结果。
- [日志历史](operations/observability.md)。用 `make observability-secrets-init` 准备凭据，用 `make observability-secrets-check` 检查凭据，用 `make observability-secrets-push` 传输凭据。先运行 `make verify-observability-credentials`，再运行 `make observability-runtime`，最后运行 `make verify-observability-runtime`。
- [主机指标](operations/metrics.md)。按相同步骤运行 `make metrics-secrets-init`、`make metrics-secrets-check`、`make metrics-secrets-push`、`make verify-metrics-credentials`、`make metrics-runtime` 和 `make verify-metrics-runtime`。单独验证告警。

## CI/CD 连接

通过只允许转发流量的专用 SSH 账号[将 GitHub Actions 连接到 Coolify](ci-ghcr.md)。`make plan-ci-deploy-transport` 预览策略。`make ci-deploy-transport` 在确认后安装策略。使用 `make verify-ci-deploy-transport` 验证结果。

## 文档

在装有 Node.js 24、npm 和 Python 的本地电脑上运行 `make docs` 启动本地预览。`make docs-build` 构建 COSS UI，并对各语言版本运行 `mkdocs build --strict`。详见[文档站开发](https://github.com/smisla-net/solo-vps/blob/main/docs/documentation-site.zh.md)。

## 项目验证

`make validate` 运行本地检查。使用固定版本的 QA 环境时，可运行 `make qa-check` 和 `make qa-static`。用 `make help-dev` 查看可用检查，或用 `make help-all` 列出全部目标。
