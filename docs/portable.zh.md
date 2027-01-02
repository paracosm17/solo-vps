# 迁移单个服务

将可迁移的 Coolify 应用及其 PostgreSQL 数据库和上传文件一起迁到另一台服务器。**请预留停机时间。** 到达 `STAGED` 后仍可返回原实例。进入 `RELEASED` 后只能在目标端继续。公网流量由所有者单独切换。

## 检查兼容性

此实验流程适用于使用[服务模板](https://github.com/smisla-net/solo-vps/blob/v2.4.0/templates/portable/compose.yaml)的应用。现有应用如采用不同布局，请先[清点部署内容](move.md)。现有部署的初次导入、环境变量、路由和后台任务需要单独处理。

- 适用于通过向导安装并更新到 Stable Coolify 4.7.13 的 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13 主机（amd64），以及该面板中[已注册](nodes.md)的[工作节点](workers.md)。不适用于 Mini、入口服务器或其他主机配置。分别检查工作节点和面板，先完成所有主机操作。
- 只允许一个受信任的前台 Web 进程，UID 和 GID 均为 `10001`。镜像须有 Python 3、`/usr/bin/psql`、只读根文件系统和模板中的两个挂载。`GET http://127.0.0.1:8080/health` 须返回 HTTP 200，正文恰为 `ready`。迁移期间禁止其他写入、公网端口、后台任务、自动迁移及表结构变更。
- 使用模板中的 PostgreSQL 16、一个非空数据库 `portable`、应用角色 `solo_app`，以及 `public` 中的普通持久表、序列和索引。数据库不超过 96 MiB。自定义格式转储加上传文件、纯文本转储各自不超过 64 MiB。用实际模式演练。附加模式、函数、显式表授权、`plpgsql` 以外的扩展、复制和大对象可能阻止迁移。
- 上传文件存放在 `/solo/files/data`，设置 `umask 077`。最多 4096 个条目、16 层。只允许 `10001:10001` 所有的普通文件和目录，禁止链接、特殊文件及组或其他用户写入。每台主机最多检查 256 个容器，包括已停止的容器。存储路径不得重叠。

**迁移时确保两个服务均不可从公网访问。** 不要为目标服务配置 Coolify 域名、代理路由或隧道。请从独立网络检查，并排除服务网络内的其他客户端。`PRIVATE_READY` 仅确认容器内的本地检查。`public_handoff: false` 表示本工具未改变路由。其他系统是否已公开服务需由所有者核实。

## 准备两个服务

各主机均使用已验证的 v2.4.0 完整源码。精简启动器返回 `FULL_SOURCE`。**首次部署**前在源主机上从 root 控制的源码目录执行以下命令。另一台主机的两条命令都改用 `target`。每份计划都有 `plan_id`，审阅后将它赋给相应操作的 `PLAN`。请勿重新初始化已有目录。

```bash
sudo bin/solo-vps migrate init-plan --slot blog --mode source
sudo bin/solo-vps migrate init --slot blog --mode source --approve-plan "${PLAN:?}"
```

使用相同模板、应用镜像和命令在两台服务器上分别创建 Coolify Service。路径中的 `blog` 请保留或全部替换。保留模板中的进程管理器、每个服务独立的密码、网络和 PostgreSQL 入口。应用通过 `PG*` 环境变量连接 `database`。两个数据库都应处于健康状态。只有源应用启动，目标应用等待许可。

在安装 Python 3、OpenSSH 和 `age` 的受信任 Linux 控制端，在 Git 和现有状态目录之外新建私有目录。验证完成前保留该目录。

```bash
umask 077
m="$HOME/private-transfer/solo-migration"
mkdir -p "$(dirname "$m")" && mkdir "$m" &&
  install -m 600 templates/portable/profile.json.example "$m/profile.json"
```

在 `profile.json` 填入已核实的 IPv4 地址、SSH 端口、从控制台核对的 Ed25519 主机公钥（两列）、Coolify **服务** UUID、目录名和 `age` 公共接收方。解密密钥单独保存。若两端镜像存储方式相同，请填写两台主机上相同的运行中 Docker 容器 `.Image` ID。登录用的 Ed25519 私钥仅在可信控制端保存为 `$m/source`、`$m/target`，权限 `0600`。要求 `ops` 免交互登录和 `sudo -n`。

示例 `solo-vps.portable.v1` 仅适用于两端都是 Ubuntu 24.04 的情况。新配置请将 `schema` 设为 `solo-vps.portable.v2`，在 `source` 和 `target` 中分别加入 `system`。取值为 `ubuntu-24.04-amd64`、`ubuntu-26.04-amd64` 或 `debian-13-amd64`。冻结写入前核对两台主机的系统。

Debian 13 的实测使用了两台相同系统的主机。若两端发行版不同，请先用测试数据演练，在移交写权限前验证返回流程。

若一端使用传统 Docker 镜像存储，另一端使用 containerd，请将传统存储的两个 ID 填入顶层 `image` 和 `postgres`，再添加下列同级字段。`side` 指定使用 containerd 的一端（`source` 或 `target`），并填入该端的两个完整 ID。Solo VPS 使用 `ctr` 从本地清单核对镜像配置。仅标签相同无法通过检查。请将已验证的配置与受保护的副本一起保存。仅凭归档无法恢复两个存储中的所有 ID。

<div class="language-json highlight"><pre><code>{
  "containerd": {
    "side": "source",
    "image": "sha256:REPLACE_WITH_RUNNING_WEB_IMAGE_ID",
    "postgres": "sha256:REPLACE_WITH_RUNNING_DATABASE_IMAGE_ID"
  }
}</code></pre></div>

## 停机期间准备副本

从控制端执行以下只读命令。它们通过 SSH 检查两端服务、主机绑定和操作记录。请独立核实实际运行的 Coolify 版本与工作节点配置。

```bash
bin/solo-vps migrate status --state "$m"
bin/solo-vps migrate stage-plan --state "$m"
```

先暂停流量、后台写入、部署、更新、备份作业和并发管理操作。独立恢复近期受保护的副本，核实记录、文件、配置和密钥。副本保存在两台主机之外。命令行标志表示**您已确认**这些前提。主机上的锁仅覆盖单次请求。重新审阅计划，后续操作均使用各自的 `plan_id`。

```bash
bin/solo-vps migrate stage --state "$m" --approve-plan "${STAGE_PLAN:?}" \
  --exclusive --restore-tested
bin/solo-vps migrate status --state "$m"
```

`stage` 预留空目标、停止前台进程、禁用 `solo_app` 登录、关闭其会话并封存上传文件。Solo VPS 通过固定主机密钥的 SSH 传输数据，在控制端保留 `transfer-<operation>/data.age` 和 `receipt.json`，再比对逻辑转储和文件集合。再次转储的归档字节可能不同。到 `STAGED` 时两端应用均停止。核对 `archive_sha256` 并保留独立备份。

## 选择一个方向

**启用目标端。** `activate` 先永久撤销源端的写入资格，再向目标端授予数据库和文件权限。实际应用账号必须先成功连接指定数据库，应用才能启动。

```bash
bin/solo-vps migrate activate-plan --state "$m"
bin/solo-vps migrate activate --state "$m" --approve-plan "${ACTIVATE_PLAN:?}" --exclusive
bin/solo-vps migrate status --state "$m"
```

等待 `PRIVATE_READY`。通过私有路径检查一条已有记录及其文件，写入一条测试记录并在新会话中读取。确认原服务不能写入。之后所有者可以切换流量、验证 HTTPS，并只在一端启用作业。`public_handoff` 保持 `false`。如需迁回，请从当前写入端迁到原服务器上的全新空服务。

**释放前返回。** 在决定权仍归源端时可放弃激活并返回。在 `RESERVED` 阶段源端可能仍在服务。到达 `RETURNED` 后检查源服务，让已取消的目标保持关闭。下次尝试使用新的空服务和新的控制端目录。

```bash
bin/solo-vps migrate return-plan --state "$m"
bin/solo-vps migrate return --state "$m" --approve-plan "${RETURN_PLAN:?}" --exclusive
```

## 中断后

保留两端服务、确切源码版本、配置、SSH 主机密钥、登录密钥和磁盘。禁止手动修改记录或回滚运行中的磁盘。读取 `migrate status`。即使返回也需先恢复两端连接和数据库名称解析。重新获取对应计划。阶段、权限或启动标识改变后，旧确认可能失效。已完成的操作重新规划会返回 `NO_OP`。

- `CLOSING` 或 `COPYING` 时保持独占，检查 Docker 管理进程重启情况和数据库，再规划 `stage` 或 `return`。遇到 `GATE_NOT_DURABLE` 先修复存储。
- `OPENING` 或 `RETURNING` 时处理进程可能在允许数据库登录或转移文件所有权之后退出。查看 `interrupted_access`，保持应用启动门关闭。再次批准后，流程会在测试连接之前重新封锁两项资源。`UNVERIFIED` 表示权限为 `UNKNOWN`。查明前应将两端都视为可能写入。
- 从 `RELEASED` 开始方向为 `FORWARD_ONLY`。修复目标端健康或凭证问题，再次规划 `activate`。遇到 `ARCHIVE_REQUIRED`，如已封存的源数据仍通过校验，可执行 `migrate archive-plan --state "$m"`，然后 `migrate archive --state "$m" --approve-plan "$ARCHIVE_PLAN" --exclusive`。发生不一致、主机身份不确定或证据缺失时停止调查。单独的传输文件不足以恢复主机。

恢复文件时若进程中断，目标目录下可能留下含明文的私有 `.incoming-*` 目录。应限制访问。只有所有者在排除活动操作、核实持久副本及启动状态后才可清除已确认的单个残留目录。切勿用通配符删除。
