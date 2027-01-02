# 逐项维护

先运行 `maintenance status`，选择一项变更，验证应用后再决定下一步。即便启用了 Docker live restore，也要预留中断时间。

使用已验证的完整仓库。已安装的启动器会返回 `FULL_SOURCE`。在完成向导安装的 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13（amd64） 上，以 root 从单独的 root 自有仓库执行主机命令。保留原仓库直至未完成的任务结束。软件包模式不适用于 Mini、工作节点、恢复的主机或外部管理的主机。

维护后检查[图表历史](charts.md)、HTTPS 访问和下一份备份。对于独立传感器，核验两端的 `charts status` 和 `charts check`。过渡版本 4.7.11 不支持通过 `charts plan` 安装或验证卡片。请先完成当前操作。

## 检查主机

```bash
bin/solo-vps maintenance status --json
bin/solo-vps maintenance plan docker --json
```

`HOST_INSPECTED` 表示已检查面板、运行中的引擎、SSH 配置、22 端口监听和最多 256 个运行中的容器。有健康检查的容器必须为 `healthy`。仍须单独验证每个应用的实际读写。`NO_OP` 只涵盖选定组件及当前本地索引。

软件包流程读取系统本地 APT 索引并检查来源。请在计划前自行刷新索引。`index_freshness` 保持 `UNKNOWN`。需要系统 Python、`python3-apt` 和支持的系统和 Docker Deb822 软件源。检查 `blocked`、`ubuntu_security_outside_profile` 或 `debian_security_outside_profile`、目标版本及 `reboot_pending`。

成功安装 Debian 13 并不保证主机符合 `maintenance` 软件包更新条件。Deb822 配置仅使用 `debian.sources` 和 `docker.sources`。`debian.sources` 应包含两段，第一段为 `trixie trixie-updates trixie-backports`，第二段为 `trixie-security`。每段按 `Types`、`URIs`、`Suites`、`Components`、`Signed-By` 排列字段，使用 `main` 组件、官方镜像和 Debian 归档密钥环。可直接指定镜像地址或使用经过核验的 `mirror+file` 列表。遇到 `APT_SOURCES` 时请对照[检查条件](https://github.com/smisla-net/solo-vps/blob/v2.4.1/scripts/maintenance_packages.py)。如配置不同，请保留现有软件源并单独维护软件包。

Debian 13 也支持部分云镜像中特定的 `default.list`、`updates.list`、`security.list`、`docker.sources` 组合。对于 `stable`、`stable-updates`、`stable-security` 别名，Solo VPS 校验 `InRelease` 签名、对应的 `trixie` 代号、`main/amd64` 索引的大小和校验和，并与 APT 缓存核对。若 `stable` 切换到下一发行版，计划将停止。请保留这些来源检查。此 `.list` 布局需要 `/usr/bin/gpgv` 和 Debian 官方归档密钥环。使用 `debian.sources` 的精简镜像可能只有 `sqv`，此时采用单独的 Deb822 检查。

- `docker` 涵盖已安装的 Docker CE 29、CLI、rootless extras、containerd 2、Compose 2 或 5、Buildx 0，且保持相同主版本。引擎重启可能影响所有应用。
- `ubuntu` 或 `debian` 仅处理[指定工具和库](https://github.com/smisla-net/solo-vps/blob/v2.4.1/scripts/maintenance_packages.py)中含 `noble-security`（24.04）、`resolute-security`（26.04）或 `trixie-security`（13） 候选项的更新。新增依赖、移除、锁定或版本冲突需要单独审核。另行安排内核更新和重启。
- `coolify` 使用 [Stable](upgrades.md)。检查迁移和兼容性。用原仓库完成已开始的 Stable 任务。

**批准 Docker 更新前请核对 `reconnect_if_stale`。** 引擎更换套接字后，运行中的代理与 Sentinel 可能仍连接旧套接字。授权包括按精确 ID 对每个过期客户端最多尝试一次重启，先处理代理。HTTPS 可能中断。最终检查核对活动套接字、通过 TLS 检查面板并等待新的 Sentinel 报告。请另行测试应用路由。其他直接使用套接字的客户端、不受支持的挂载或工作负载变化均需人工审核。

检查仅覆盖运行中容器内直接绑定挂载的 Docker 套接字。请另行审核远程客户端、卷驱动程序及其他间接访问。系统更新也会核对这两处挂载。挂载失效会保留预留状态并要求人工核查。系统更新授权不允许 Solo VPS 重启容器。

主机已有可迁移服务槽位时，Stable 只允许以 4.7.13 为目标。Solo VPS 检查本机状态。请在两台主机上确认整个迁移流程已结束并暂停写入。

审核现有的 APT 钩子。其配置和标准 dpkg 调用均与计划绑定。维护期间须保证主机及被调用程序可信。

## 仅批准当前计划

先独立验证备份恢复和控制台访问，暂停部署、迁移、定时变更及其他写入。妥善保管计划 ID。以下两个标志表示你已完成这些准备。备份和停止外部任务须另行执行。

```bash
bin/solo-vps maintenance apply docker --approve-plan "${DOCKER_PLAN:?}" \
  --exclusive --restore-tested --json
bin/solo-vps maintenance status --json
```

新建独立 SSH 会话，确认 `sudo`，核实服务、数据和外部路由后再解除暂停。其他组件请从 `maintenance plan ubuntu`、`maintenance plan debian` 或 `maintenance plan coolify` 重新开始，并使用相应组件和计划 ID。发生偏差后不得复用之前的授权。

## 响应丢失后

对于软件包，请重查 `maintenance status`。对于 Coolify，请重查 `maintenance plan coolify` 并遵循 Stable 记录。等待运行中的任务结束。即便退出码非零，变更也可能已生效。重试前先检查阶段及版本。

如果 Stable 返回 `RATE_LIMIT`，请等到提供方恢复配额。重新运行 `maintenance plan coolify`，检查是否有未完成的任务，再决定是否批准。更新前会重新核对版本，因此生成计划成功后，下一次请求仍可能达到限额。

| 软件包记录 | 使用原计划的操作 |
| --- | --- |
| `ARMED` + `BEFORE` | 普通任务在预留完整时可审核后选择 `resume` 或 `cancel`。对于[委托任务](delegation.md)，管理员应核对两份记录，检查后使用 `cancel`。`resume` 会返回 `OWNER_CANCEL_REQUIRED`。`INCOMPLETE_CLAIM` 也只允许检查后取消。 |
| `INSTALLING` + `BEFORE`、部分完成或未知 | `CHECK_PACKAGE_STATE`。保留预留，人工检查 APT、dpkg、服务单元及实际版本。禁止重试和取消。 |
| `INSTALLING` 或 `VERIFIED` + `AFTER` 且保留预留 | `resume` 会复查主机，无需重装。 |
| `MAINTENANCE_PENDING` + `CANCELLED` | 使用原计划执行 `resume` 以解除预留，无需调用安装程序。重复 `cancel` 将返回 `VERIFY_REQUIRED`。 |
| `CHECK_GUARD_DIRECTORY` + `CANCELLED` | 取消已记录。先检查残留的临时预留文件，再决定新操作。 |

出现 `RECONCILE_DOCKER` 时，`resume` 仍可执行已授权的重新连接。`restart_intents` 列出已记录的尝试，可能包括尚未确认的结果。收到 `RECONNECT_UNCERTAIN` 后须保留预留并检查引擎、原始 ID、启动时间、套接字及路由。同一计划不会再次提交该重启。首次决定重新连接后，若主机重启或引擎再次更换，必须人工审核。

```bash
bin/solo-vps maintenance resume docker --approve-plan "${DOCKER_PLAN:?}" \
  --exclusive --restore-tested --json
```

即使在记录 `INSTALLING` 后、调用 dpkg 前崩溃，也可能显示 `BEFORE`。请勿手动解除锁。`VERIFIED_AFTER_INTERRUPTION` 保留未知的安装结果。`VERIFIED_AFTER_INSTALLER_ERROR` 即使版本匹配仍保留失败结果并返回非零退出码。继续之前保存最新记录并检查日志。该流程不提供软件包降级。

<a id="select-source"></a>

## 由管理员选择 Solo VPS 源码

使用原管理员账号和已固定 SSH 主机密钥的普通 `state/cli` 注册。配置、清单及 Ansible 依赖须放在两个源码目录之外。将目标正式标签准备在同一父目录下的干净仓库中。选择器检查 GitHub、已注册主机及双方清单。两次观察均由当前维护工具执行。完整审计需单独进行。

请从已验证的 v2.4.1 完整源码目录运行下列命令。选择器必须同时支持当前和目标标签。旧版可能返回 `SELECT_RELEASE` 并拒绝新标签。要回到原版本，也请使用同一选择器生成计划。

```bash
bin/solo-vps maintenance status solo
bin/solo-vps maintenance plan solo --checkout "${STAGED:?}" --tag v2.4.1
bin/solo-vps maintenance apply solo --checkout "$STAGED" --tag v2.4.1 \
  --approve-plan "${SOLO_PLAN:?}" --exclusive --restore-tested
"$STAGED/bin/solo-vps" status --json
```

`SOURCE_SELECTED` 只更改注册中的源码路径和版本。已安装的启动器、root 仓库、SSH 身份和主机服务保持原样。若响应丢失或返回 `SELECTED_RECHECK`，运行 `maintenance status solo`。要返回，请为旧版同级目录重新制定计划并批准。此版本接受匹配的 v1.2.0–v1.9.0 (.0), v2.0.0, v2.1.0, v2.1.1, v2.4.1 注册和清单。切换前须完成所有任务。[现有观察模式](existing.md)仍采用独立的读取程序选择流程。

每次切换后，包括返回旧版时，都要从完整的 v2.4.1 源码运行 `status --json`、`next --json` 和 `diagnose --brief`。后两条命令会结合实时主机观测和私有历史记录。首次注册的成功报告可能仍指向原提交。v2.4.1 会核对原始操作 ID、时间和报告的完整内容，并单独验证当前源码。这些字段用于检查本地记录的一致性。仅凭报告无法独立证明旧提交的真实性或确定谁执行了切换。早期工具可能返回 `REPORT_UNCLEAR`。如果 v2.4.1 也停止，请保留报告，私下查看 `logs --json` 并消除差异后再做更改。
