# 智能体 CLI

在有完整源码的可信控制端运行 `bin/solo-vps mcp start --goal setup`。请参阅 [Solo MCP 指南](mcp.md)，仅选择所需的连接。安装后若要部署轮询机器人，先以 `goal=poll` 调用 `solo_start`，再调用 `solo_status`。如需跨 NAT 连接，请选择 `goal=nat-link`。不要在聊天中索取凭据。更改之前将计划交给所有者审核。响应丢失时请使用 `solo_operation`。 · [NAT 私有链路](nat-link.md)

在 Linux 上从 **v2.3.0 完整源码**运行 `bin/solo-vps nodes demo`，了解[服务器清单](nodes.md)。`nodes list` 读取所有者提供的清单。`nodes status` 通过本地 Docker 访问 Coolify。令牌、Docker 权限和审批权由受信任的操作员保管。`FULL_SOURCE` 表示安装版 CLI 未包含这项实验功能。

对于由外部团队管理的入口，请[先查看各方提供的快照](existing.md)，保留两份控制器注册记录。

根据主机当前状态选择流程。使用只读查询检查正在运行的安装。在空 VPS 上使用安装技能。迁移后的管理恢复是独立流程。密码、密钥和完整报告由所有者保管。

无需租用 VPS 即可试用[离线拓扑规划器](https://github.com/smisla-net/solo-vps/tree/v2.3.0/experiments/topology)。示例使用模拟数据。安装技能仍然只管理一台服务器。

**[Mini](mini.md)** 在 [支持的 amd64 系统](setup.md#systems-22) 上为一台应用服务器增加一个独立 HTTPS 入口。可信执行器可以运行已签署的计划。默认仍为单机安装。

在托管节点上先查看 `/etc/solo-vps/AGENTS.md` · `/etc/solo-vps/INFRA.md` · `bin/solo-vps inspect --json`.

检查 [CPU 和内存](charts.md)时，使用 `solo-vps agent --task charts`。仅分享获准的 `charts check` 响应，不提供配对文件。备份证据须另行从存储中读取验证。

## 检查已注册的服务器

在已注册的 Linux 控制端运行 `bin/solo-vps diagnose --brief`。单行的 `solo-vps.agent.v1` 决策使用与 `next` 相同的检查。如果需要证据，改用 `diagnose --json`（`solo-vps.diagnose.v1`）。它先读取日志，再最多读取一次观测结果和最近的报告。输出省略原始日志和目标标识符。这项检查不包含审计。

退出码为 2 时停止，并将 `reason_code` 和 `next_action` 告诉所有者。可选的 `read_argv` 字段会为**已安装的**启动器列出一条只读查询。从源码目录运行时，请使用经过审核的 `bin/solo-vps` 路径。切勿将响应交给 shell 执行。如果建议运行 `versions`，该查询还会读取 GitHub。检查成功并不代表获准更改状态。

冷迁移后，遇到 `RECOVERY_REQUIRED` 时应停止。使用验证过的完整源码，按照[恢复流程](move.md#recover-management)操作。只读命令 `recover-management --plan --json` 的响应使用 `solo-vps.recovery.v1`。请保护证据和 ID，不要对外分享。恢复操作的批准不适用于 Coolify 更新。请勿在迁移后的主机上使用安装技能。

## 从私有文件安装

通过 [solo-vps-setup 技能](https://github.com/smisla-net/solo-vps/releases/download/v2.3.0/solo-vps-setup.zip) 在**一台全新的 amd64 VPS** 上安装。支持 Debian 13、Ubuntu 26.04 LTS 和 Ubuntu 24.04 LTS。请保持服务商恢复控制台打开。

三个系统均需满足[系统要求](setup.md#systems-22)。旧版 v2.1.1 ZIP 仅支持 Ubuntu 24.04 amd64。

**何时停止。** 遇到 `HOST_KEY` 时，请通过服务商的控制台核验指纹。如果所有者账号已存在，请验证已有的登录方式，避免重复注册。

**验证记录。** [全新 Debian 13 VPS](https://github.com/smisla-net/solo-vps/blob/v2.3.0/reviews/v2.2-provider.zh.md) 已通过安装、公网 DNS、HTTPS 和 Chromium 登录 Coolify 4.7.10 的验证。测试使用发布前的完整候选提交 SHA，计时不包括从 GitHub 下载发布包。三个系统版本也都通过了使用测试 CA 的私网安装验证。

### 准备本地电脑

使用可信的 Linux 电脑，或者 WSL 中的 Linux 主目录。请确保其他用户无法访问注册隧道，并保证本地端口 18000、6001 和 6002 可用。

1. 将 ZIP 及其[校验文件](https://github.com/smisla-net/solo-vps/releases/download/v2.3.0/solo-vps-setup.zip.sha256)保存在同一个目录。在该目录中运行 `sha256sum -c solo-vps-setup.zip.sha256`。如果结果不是 `OK`，请停止。
2. 解压归档，阅读[技能说明](https://github.com/smisla-net/solo-vps/tree/v2.3.0/skills/solo-vps-setup)，然后将解压的技能接入智能体。
3. 将 `.env.example` 复制到 Git 和同步目录之外的 `~/.config/solo-vps/owner.env`。填写前，将权限设为 `0600`。每行只写一个普通的 `KEY=value`，不要添加引号、命令或行末注释。

### 填写私有文件

| 字段 | 来源和检查 |
| --- | --- |
| `VPS_IP`、`VPS_HOST_KEY_SHA256` | 使用服务商直接分配的公网 IPv4。在服务商的独立控制台中运行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`，复制第二个字段，包括 `SHA256:` |
| `VPS_USER`、`VPS_PASSWORD` 或 `VPS_KEY_FILE` | 使用 root，且只选择一种认证方式 |
| `ADMIN_USER`、`ADMIN_KEY_FILE` | 选择新的管理员用户名和本地专用的 Ed25519 密钥。使用绝对路径，限制为仅文件所有者可访问 |
| `RECOVERY_CONSOLE` | 只有在无需 SSH 即可打开恢复控制台后，才设为 `confirmed` |
| `DASHBOARD_DOMAIN` | 使用小写子域名，配置一条未代理的 A 记录，且没有 AAAA 记录。如果尚无记录，可查看[可选的限权 Cloudflare 凭据](https://github.com/smisla-net/solo-vps/blob/v2.3.0/skills/solo-vps-setup/references/inputs.md) |
| `COOLIFY_EMAIL`、`COOLIFY_PASSWORD` | 第一个所有者的电子邮件地址和唯一密码，保存在密码管理器中 |

### 只向智能体提供路径

可参考下面的请求。不要将文件内容放入对话记录。

> 请使用 solo-vps-setup 根据我的私有文件 ~/.config/solo-vps/owner.env 安装新 VPS。先用检查工具验证，准备就绪后继续。只告诉我缺少的字段名称和最终状态。

工具会验证本地输入，通过固定的主机密钥建立 SSH 会话，在禁用 root 和密码 SSH 登录前确认管理员能在新会话中登录，然后安装 Coolify、通过环回隧道注册第一个所有者、配置 HTTPS 和 Sentinel，并运行主机检查。如果需要重启代理，技能会先按摘要固定正在运行的 Traefik 3.8.2 或 3.8.3 镜像，再应用代理设置。遇到未知镜像或写入中断时需要人工确认。保持本地端口 18000、6001 和 6002 可用。

`--check` 成功只表示本地准备就绪。最终结果应为 `DASHBOARD_READY`，退出码为 0。请勿在对话、shell 历史或报告中分享该文件。验证后移除临时凭据。如果操作中断，请保留服务器状态。仅当同一空白安装已成功注册所有者时，才使用 `--finish`。该命令会登录已有账号，避免重复安装。如果无法确认访问权限或所有者身份，请停止并参阅[恢复说明](setup.md)。

## 全新服务器

在 VPS 上[使用安装向导](setup.md)时，将 `--json` 追加到对应的 root 或管理员命令。单个 `solo-vps.setup.v1` 响应来自本地读取。退出码 0 表示预检通过。`completed` 是最近确认完成的安装阶段。`VERIFY_DASHBOARD` 仍要求在浏览器登录并执行当前检查。将交互确认留给所有者。退出码为 2 时停止。遇到 `REVIEW_OPERATION` 时，即便 `pending_phase` 未知，也要保留操作预留记录。切勿通过管道输入确认词。

在控制台检查得到结果前，`last_verification` 为 null。它只包含 `reason_code` 和以 UTC 表示的 `checked_at`。`OPEN_DASHBOARD` 表示之前的检查成功。`RETRY_VERIFICATION` 会保留已完成的平台阶段和最近一次失败的检查。这两个结果都不授权重新安装。

## 计划迁移

当所有者已指定本地数据库转储或卷归档时，在同一次[文件对比查询](move.md)中使用 `--check-copy RESOURCE FILE`。只有本次运行包含 `file_checks.selected` 和 `file_checks.matched`。详细输出参见 `resources[].local_file_check`。匹配只证明文件一致。不要在对话中分享路径和哈希值。遇到任何不一致，请立即停止，即使列表中先显示的是其他阻塞项。

在本地电脑上针对所有者的[迁移清单](move.md)运行 `bin/solo-vps move --brief --json`。读取 `solo-vps.move.v1` 无需注册或联网。退出码为 2 时停止。报告 `reason_code`、存在时的 `first_blocker`、`next_action` 和尚待处理的 `review_required` 项。清单有效时，摘要包含 `blocked_count` 和 `resource_count`。只有在需要资源列表时才省略 `--brief`。别名应当作数据处理。切勿要求用户在对话中提供私有文件，也不要捏造缺失的证据。两版清单的摘要格式均为 v1。版本 2 清单的完整成功响应采用 `solo-vps.move.v2`，并标明操作系统。

退出码 0 只表示申报的范围是 `REHEARSAL_CANDIDATE`。`cutover_ready` 始终为 false。保持原 VPS 运行。切勿依据此报告修改 DNS、开始恢复或批准传输。

## 按需读取一个答案

此流程适用于**一个现有的 Solo VPS 安装**。v2.3.0 的 `install` 子命令只安装启动器。新服务器应使用上面的安装方式。

在负责该安装的 Linux 控制端，从经审核的 v2.3.0 源码目录中，按问题选择运行**一条**命令。也可以使用绝对路径调用。使用现有的注册和状态目录。尚未注册的安装请参阅[注册和主机身份](command-reference.md#register)。注册会写入本地状态，需要明确选择源码和目标。

| 问题 | 命令 | 响应架构 |
| --- | --- | --- |
| 现在应该先做什么？ | `bin/solo-vps next --json` | `solo-vps.next.v1` |
| 现在运行的是什么？ | `bin/solo-vps status --json` | `solo-vps.status.v1` |
| 错过了哪些经审核的版本？ | `bin/solo-vps versions --json` | `solo-vps.versions.v1` |
| 可能有哪些变化？ | `bin/solo-vps update --plan --json` | `solo-vps.plan.v1` |
| 最近一次完成了什么操作？ | `bin/solo-vps logs --json` | `solo-vps.logs.v1` |

Status 通过配置好的连接观测主机。Versions 和计划查询还会从 GitHub 读取发布元数据。历史记录存放在本地。以上请求都不会注册主机、修改主机或发布报告。

当 `status` 返回 `OK` 和 `"channel":"stable"` 时，将 `coolify.observed` 报告为已安装版本，将 `coolify.expected` 报告为 Reviewed 基准。保留注册。单独的 Reviewed 计划仍可能受阻。切勿将[状态结果](operations/status-and-logs.md)视为更新或降级的许可。

### 选择一个下一步

在已注册的 Linux 控制端使用 `next`。命令先读取本地日志。控制端有未完成的工作时，查询会在连接 SSH 前停止。否则，在不访问 GitHub 的情况下，最多使用一次实时观测和最近一份本地报告。将 `reason_code` 和 `next_action` 告诉所有者。不要执行动作字符串本身。响应始终为 `executable: false`。

如果输出包含 `current` 和 `previous`，应分别读取。`current.registered` 是已注册发行版的 Coolify 版本，`current.coolify` 是观察到的版本。当前状态健康时会跳过审计。单凭没有预留记录，无法判断中断操作的结果。退出码 0 表示本次有限检查未发现立即阻止操作的问题。`previous.kind: NO_REPORT` 表示没有可供比较的历史记录。

退出码为 2 时停止，等待所有者复核。保留日志和所有操作预留记录。即使容器都是健康的，也可能得到不同的结果。

| 原因 | 所有者的下一步 |
| --- | --- |
| `OPERATION_UNRESOLVED` | 将最后一个已确认阶段与主机和执行器的实际状态对照。切勿仅根据阶段名称继续。 |
| `REPORT_UNCLEAR`、`REPORT_INVALID`、`MARKDOWN_ONLY` | 在控制端私下查看报告。不要根据摘要推断更改成功，也不要凭此重试。 |
| `AUDIT_FAILED` | 报告显示更改已应用，且当前版本与报告一致。与所有者一起，仅重做验证。由于激活发生在审计之后，已注册的版本可能仍然较旧。 |
| `PREVIOUS_BLOCKED` | 在请求新预览前检查先前计划和阻塞项。 |

例如，仅凭 `current.reason_code: OK`、`previous.host: APPLIED` 和 `previous.stopped_at: audit` 无法决定是否重试。应以顶层原因为准。其他检查失败时可能产生 `REPORT_UNCLEAR`。使用 `next --issue` 生成私有草稿。

### 解读版本比较

先查看 `mode`。只有 `LIVE` 会观测主机。`--from-tag v0.2.7` 选择 `TAG`，无需注册即可与 GitHub 上的版本比较。`--offline` 选择 `OFFLINE`，用于检查本地注册信息。这两种情况下 `installed` 都为 null。不要用 `start` 或 `reviewed` 替代观测结果。

- 比较 `installed`、`start`、`reviewed` 和 `upstream_coolify`。上游服务故障时，`upstream_state` 保持 `UNKNOWN`。Solo VPS 已验证的升级路径独立于该状态。单独报告 `installed.reboot_required`，null 表示未知。
- 成功返回 `ROUTE_FOUND` 时，只能对 `steps[0].tag` 进行只读预览。每次更改后都需要重新观测。`UPSTREAM_NEWER` 表示等待项目审核。`CURRENT` 适用于 Solo VPS 经审核的集成版本。本报告始终为 `executable: false`，不包含批准 ID。
- 退出码为 2 时，报告首个阻塞项，包括可用的 `blocked_at.required_from`。`steps` 中的部分路径可用于解释缺口。即使包含部分路径，也应停止。发现流程最多读取三页，每页 30 个版本，最多检查八个步骤。历史记录截断或存在歧义时，比较会停止。

所有者的操作流程见[如何追赶版本](operations/updates.md)。分别处理标签比较、批准和恢复决策。

### GitHub 要求等待时

遇到 `GITHUB_RATE_LIMIT` 时停止版本发现或计划预览。单独报告已经观测到的主机数据。如果提供了 UTC 时间 `github_retry_at`，请等到该时间之后再试。如果值为 null，请等服务恢复。切勿循环轮询。已注册的控制端仍可以通过 `bin/solo-vps versions --offline` 查看本地注册版本。此命令无法确定当前实际安装的版本。

如果只有 `upstream_reason_code` 为 `GITHUB_RATE_LIMIT`，说明 Solo VPS 比较已完成。保留结果，将 Coolify 的最新发布状态标为未知，并推迟进一步的 GitHub 请求。优先处理待完成的操作或主机故障。

## 生成本地问题草稿

遇到可复现的 Solo VPS 问题时，在同一控制端上使用 `--issue` 代替 `--json`。例如，`bin/solo-vps logs --issue` 读取本地历史。`bin/solo-vps versions --from-tag v0.2.6 --issue` 查询 GitHub，可以说明缺失的版本迁移路径。预期内的停止本身属于正常情况。

命令只运行一次只读查询并输出 Markdown，从而保留查询的退出码。一次成功的历史记录读取可以包含过往的故障。草稿省略私有参数、标识符、路径、资源、原始输出和确认 ID，不会自动创建问题。请勿为了获得报告而重做更改。

与所有者一起审阅草稿。补充公开的发行版或提交、通用环境信息、预期行为、影响和安全的复现步骤。查找[现有问题](https://github.com/smisla-net/solo-vps/issues)，避免重复提交。发出前应取得明确授权。敏感问题使用[私下报告渠道](https://github.com/smisla-net/solo-vps/security/policy)。

## 判断何时停止

参数有效时，从标准输出读取一份 JSON 文档。核对 `schema` 和进程退出码。退出码 0 表示请求成功。退出码 2 表示应停止并检查 `reason_code` 和 `next_action`。没有输出、架构未知或退出码不符合预期时也应停止。帮助和命令行语法错误使用普通终端输出。

未注册控制端的示例：

```json
{"schema":"solo-vps.status.v1","request_ok":false,"exit_code":2,"reason_code":"NOT_REGISTERED","next_action":"REVIEW_REGISTRATION"}
```

- **Status** 检查已注册源码和有限的主机信息。查看 `freshness`、`drift`、`pending_phase`、`pending_host`、`reservation`、`checks` 和 `warnings`。未知的待处理列表为 `null`。超过五分钟或时间戳在未来的观测都视为过期。跳过的审计仍然未验证。
- **Reviewed** 计划可以成功返回 `executable: false`。此渠道只能确认 `NO_OP`。`SOURCE_ONLY` 和 `COOLIFY_UPGRADE` 均为预览。计划 ID 标识其输入，不代表授权。JSON 模式支持 `--plan` 或 `--progress`，不会批准更新。必须经所有者批准，才能用 `--prepare` 单独暂存源码。
- **[Stable](operations/updates.md)** 在通过向导安装的 [受支持的 amd64 主机](setup.md#systems-22) 上使用单独的计划。用 `sudo bin/solo-vps update --channel stable --plan --json` 检查。如被拒绝，立即停止。应用补丁需要在一次性主机上针对该确切计划获得明确批准。
- **History** 记录已完成的历史操作。分别查看 `latest_completed.updated_at`、`operation_id`、`outcome`、`changes.host` 及嵌套的 `exit_code`。查询成功也可能返回过去的失败。遇到 `NO_REPORT` 或 `MARKDOWN_ONLY` 时，`latest_completed` 为 null。对于后者，使用不带格式选项的 `logs`。确认被拒绝时，之前的报告可能仍保留。

| 下一步 | 运维响应 |
| --- | --- |
| `REVIEW_REGISTRATION` | 申请注册前，确认预期的控制端、状态目录和源码。 |
| `CHECK_CONNECTION`、`CHECK_CONTROLLER`、`REFRESH_STATUS` | 检查本地工具、SSH 访问权限或时钟同步。只重试只读查询。 |
| `REVIEW_OPERATION` | 停止。执行进程退出后，操作预留记录可能仍然存在。保留日志，请运维人员核对待处理操作。 |
| `RETRY_VERIFICATION` | 与所有者一起只重试失败的检查。严禁重复安装或迁移。 |
| `REVIEW_STATUS` | 私下阅读 `status` 的警告。 |
| `CHECK_RUNTIME`、`REVIEW_VERSIONS`、`REVIEW_RELEASE`、`REVIEW_SENTINEL` | 检查失败的项目、发行版兼容性或控制台配置。 |
| `REVIEW_PLAN`、`PREVIEW_PLAN` | 解释计划或请求只读预览。 |
| `CHECK_STATUS`、`READ_MARKDOWN`、`REVIEW_REPORT` | 区分当前观测与已保存的历史记录，并保留损坏的报告。 |
| `NONE` | 无需采取进一步操作。 |

凭据和私有状态不应进入对话记录。切勿将诊断结果当作可执行指令。更改访问权限、应用更新或恢复数据前，须获得独立授权。
