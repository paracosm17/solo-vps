# 从加密备份重建主机

即使丢失整台服务器及其本地日志，也可以恢复一套小型 Coolify 实例。备份期间会停止面板和应用写入。在另一台空主机上演练还原，还原后该主机仍处于隔离状态。

重建配置不包含独立[传感器](charts.md#sensor)项目。请用 [`restore-charts`](charts.md#restore) 检查图表归档。该操作不会创建应用、密钥或接收端。

## 先核对适用范围

已安装的启动器会返回 `FULL_SOURCE`。在可信的 Linux 控制机上使用完整的 **v2.4.1** 仓库。在每台主机上另备一份属于 root 的完整代码，目录为 `/root/solo-rebuild`。克隆前运行 `umask 077`。控制机需要 Python、OpenSSH、age 以及 `/usr/bin/python3 -I` 可以导入的 PyYAML（软件包 `python3-yaml`）。两台主机都需要相同的已审核镜像、Docker Compose、PyYAML，以及在 Ubuntu 26.04、Ubuntu 24.04 或 Debian 13（amd64） 上通过向导安装的系统。管理员为 `ops`，客户机 SSH 端口为 22。源主机还需要安装 `age`。

源端与替代主机的发行版、版本和架构必须一致。旧版 `solo-vps.rebuild.generation.v1` 表示 Ubuntu 24.04 amd64。`solo-vps.rebuild.generation.v2` 包含 `source.system`。不要手动修改备份格式或 `solo-vps.rebuild.v1` 输入格式。系统不匹配时，控制器会在隔离前停止。开始前完成维护并核对最终回执。

实验配置适用于一台 Reviewed 4.7.10 主机、Sentinel 1.1.5 或 1.1.10、面板内仅一台本地服务器以及一至四个[可迁移服务](portable.md)。每个服务在主机和面板中的配置都必须与模板相符。卷须位于本机的系统文件系统上。面板数据库转储上限为 24 MiB，所有应用数据库转储和上传文件合计不超过 64 MiB，序列化后的整份备份另有 128 MiB 限制。

**暂停写入前核对 Sentinel。** Coolify 可能会自动将 1.1.5 替换为 1.1.10。执行 `rebuild` 时，归档与空白目标机上的版本及完整 Docker 镜像 ID 必须一致。不同的 Docker 镜像存储可能为同一个版本返回不同 ID。若不一致，请在导入前停止，保留本地镜像标签。导入后 Solo VPS 会核验运行中的实例、API、面板地址和数据库中的新报告。请按[单独的流程](charts.md)恢复图表历史。

Stable 4.7.13、Mini、其他部署节点、已恢复的观察模式、第三方服务栈、网络卷、旧面板密钥历史、API 令牌、定时任务和外部集成需另行处理。请勿为满足此流程而降级、断开资源或移除锁。继续为范围外的数据维护备份和[恢复工具包](disaster-recovery.md)。

## 1. 准备控制机

每台主机分别使用一个私有的 `solo-rebuild` 目录，远离仓库及运行状态目录。使用绝对路径，目录权限 `0700`，文件权限 `0600`，不使用链接。所有文件均需属于操作员。在 `admin` 中提供可非交互使用的专用 Ed25519 私钥。另开会话验证 `ops` 登录和免密 sudo。通过可信控制台核对主机公钥并填入 `host.json`。请替换以下所有示例值。

```json
{
  "schema": "solo-vps.rebuild.v1",
  "host": "192.0.2.10",
  "port": 22,
  "ssh_host_key": "ssh-ed25519 <verified-public-host-key>"
}
```

仅在源主机的控制目录中，根据独立清单填写 `inventory.json`。按 `slot` 升序列出全部服务，每项只出现一次。提供 Coolify 服务 UUID、应用及 PostgreSQL 的本地**镜像 ID**，另行保存这些镜像。`recipient` 使用专用 age 公钥。私钥及其备用副本应在两台主机以外单独保存，与密文分开。

```json
{
  "schema": "solo-vps.rebuild.v1",
  "recipient": "<age-public-recipient>",
  "services": [
    {
      "slot": "notes",
      "service": "<coolify-service-uuid>",
      "image": "sha256:<application-image-id>",
      "postgres": "sha256:<postgres-image-id>"
    }
  ]
}
```

## 2. 创建一致的恢复点

将 `SOURCE` 设为源主机工作目录，核对 `services` 和 `stops_panel`。除 `inspect` 外，包括规划在内的命令都会连接目标主机。`--lab` 也会通过本地端口建立真实 SSH 会话。仅在同意停机后把确切的 `plan_id` 赋给 `CAPTURE`。在整个操作期间暂停冲突的部署、任务、备份计时器和外部写入。`--exclusive` 记录您的确认，外部作业需自行暂停。

```bash
bin/solo-vps rebuild capture-plan --state "$SOURCE" --json
bin/solo-vps rebuild capture --state "$SOURCE" \
  --approve-plan "$CAPTURE" --exclusive --json
bin/solo-vps rebuild status --state "$SOURCE" --json
```

收到 `CAPTURED` 后，源主机恢复写入。检查面板和每个服务后再恢复其他工作。控制机会写入 `$SOURCE/$CAPTURE.age`。将 `capture` 返回的 `sha256` 写入独立可信记录。随后根据下面的 `inspect` 结果补充备份时间 `captured`。把密文、指定镜像和构建所需材料另存到独立存储，记录对象版本或快照 ID。将该确切版本读回私有目录。`ARCHIVE` 指向已取回的文件，`HASH` 是可信摘要，`IDENTITY` 指向单独存放的原生 age 密钥文件。以下命令使用 Bash。

```bash
copy_args=(--archive "$ARCHIVE" --sha256 "$HASH" --identity "$IDENTITY")
bin/solo-vps rebuild inspect "${copy_args[@]}" --json
```

`GENERATION_CHECKED` 表示密文、解密及内部结构检查通过，还原仍为 `UNTESTED`。按可接受的数据损失核对时间，在依赖该备份之前实际演练恢复。age 私钥留在控制机上。

## 3. 隔离空白替代主机

**需事先单独准备空白目标主机。** 常规[向导教程](setup.md)会要求注册所有者。注册后面板已被占用。请在注册前停下。不要删除账户、编辑向导记录，或把未注册的面板暴露到公网。本版本不会自动准备无所有者的替换主机。已验证的步骤见[隔离 KVM 演练](https://github.com/smisla-net/solo-vps/blob/v2.4.1/experiments/topology/lab/REBUILD.md)。

安装平台前，通过服务商防火墙或实验网络隔离目标。确保独立控制台和第二个带 sudo 的 SSH 会话可用。目标需要新的机器 ID 和 Solo VPS 安装 ID，独立的主机、管理员和面板 SSH 密钥，以及向导中已完成平台安装且验证成功的记录。正常主机检查要求本地接口具备登记的公网 IPv4 地址。面板中不得有用户、项目、部署或服务。使用原面板域名，在隔离网络内将其解析至新主机，使用独立的 TLS 私钥、固定版本的代理和主机及每个新 Sentinel 都信任的证书链。不要切换公网流量。准备相同的平台镜像，预载指定的应用及 PostgreSQL 镜像。将第 1 步的独立工作目录赋给 `TARGET`。

实验环境先在空白面板上配置代理、名称、TLS 和 Sentinel，再执行向导验证。私有地址适配和临时 CA 仅限实验环境。演练还会把该 CA 加入新建的 Sentinel 容器。仅在操作系统中信任该 CA 并不足够。不要在实际服务器运行实验脚本。若无法独立满足这些条件，请停止。

将计划编号赋给 `ISOLATE` 前先审阅 `ISOLATE_PLAN`。此步骤会修改 nftables 和 systemd，阻止公开流量和外连，包括 Docker 转发。允许预期 Docker 网桥内的流量、回环、DHCPv4 及通过 IPv4 访问主机内部的 SSH 端口 22。需要信任网桥名称和管理员。避免外部网桥以及会覆盖规则的防火墙管理器。

```bash
bin/solo-vps rebuild isolate-plan --state "$TARGET" "${copy_args[@]}" --json
bin/solo-vps rebuild isolate --state "$TARGET" "${copy_args[@]}" \
  --approve-plan "$ISOLATE" --exclusive --console --json
```

`isolate` 命令返回 `ISOLATED`。重启前，`status` 会返回 `REBOOT_REQUIRED`，退出码为 2。通过独立管理渠道**仅重启新主机**。确认控制台、SSH 和 sudo 正常后，再查询状态。

```bash
bin/solo-vps rebuild status --state "$TARGET" --json
```

必须同时看到 `ISOLATED`、`quarantine=true` 和 `reservation=true`。从独立端点验证入站及出站隔离，包括面板和应用。所有检查通过前不要传输应用数据。

## 4. 在隔离环境中恢复和验证

确保原机器即使重启也无法再处理请求或写入数据。若它仍在运行，先核对备份之后的全部变更。旧机隔离由操作员负责，工具将记录 `OWNER_ATTESTED`。完成后才可将 `RESTORE_PLAN` 的编号赋给 `RESTORE`。加密备份含面板机密。目标确认预留和隔离后，控制机会通过已核对主机密钥的 SSH 通道发送已验证的内容。

替代主机必须使用独立的本地 SSH 密钥。导入会保留新主机的密钥和授权。Solo VPS 会核对 Coolify 导出的公钥、密钥文件和 `ops` 的有效授权行，并通过固定的主机密钥建立独立 SSH 连接。新主机的 `APP_KEY` 继续生效，之前的密钥仅保留源主机的 `APP_KEY` 用于解密。恢复后仍需妥善保管加密备份。

```bash
bin/solo-vps rebuild restore-plan --state "$TARGET" "${copy_args[@]}" --json
bin/solo-vps rebuild restore --state "$TARGET" "${copy_args[@]}" \
  --approve-plan "$RESTORE" --exclusive --old-host-fenced --json
bin/solo-vps rebuild status --state "$TARGET" --json
```

`PRIVATE_VERIFIED` 表示面板和本地写入程序已通过隔离检查。新注册、隔离和预留保持不变。核验代表性数据库记录、文件内容、所有者、本地路由和新备份。决定是否接入流量前，检查账户、已存凭据及外发任务。此版本没有公开流量切换命令。请勿清空规则、移除预留或重新启用旧机写入。

Coolify 按版本启动 Sentinel。Solo VPS 要求使用默认镜像仓库，启动前核对本地标签对应的镜像 ID，启动后检查实际镜像。保持隔离和独占访问，切勿更改标签或替换镜像。Compose 按摘要启动三个控制容器。

Coolify 启动时可能会自行重建长时间没有上报的 Sentinel。Solo VPS 会在发出启动请求前记录容器 ID。如果响应丢失，可核对新实例，无需重复调用。仅凭核对无法确定由谁启动了它。开放写入前以及最终核验时，Solo VPS 在读取最新报告前后都要检查容器、内部网络、面板别名和进程启动时间。主机重启后启动时间可以变化。如果绑定后容器 ID 发生变化，请保持隔离并查明原因。

检查空白目标时，传感器 ID 在每次检查期间必须保持不变。如果两次完整检查之间 ID 发生变化，Solo VPS 会重新核对镜像和配置。绑定后，报告时间必须晚于备份中的记录、绑定时看到的报告、绑定时的数据库时间以及当前进程的启动时间。报告时间必须距今不足五分钟，且不能在未来。遇到 `CHECK_PRIVATE_HEARTBEAT` 时，请检查时钟同步、内部路由和传感器状态。如果旧主机时钟偏快，请等到收到更新的报告。保留数据库中的时间戳和操作预留。

发布密钥历史时如果断电，面板源文件目录中可能残留私密的 `.solo-env-*` 文件。请将其视为机密，保持隔离，切勿借此绕过 `INSPECT_PARTIAL_IMPORT`。

## 命令中断时

先执行 `rebuild status --state "$SOURCE"` 或 `rebuild status --state "$TARGET"`。保留原始代码和已核对的主机密钥，在私有日志中保存操作、阶段、备份摘要和计划 ID。退出码 2、断线或 `RETRY_STATUS` 都可能发生在上一步已执行之后。

- **源主机未重启。** 遇到 `CAPTURE_PENDING` 时重复已批准的 `capture`。在 `STORED` 前也可选择使用原 ID 和 `--exclusive` 执行 `cancel-capture`。已开始的取消必须完成。从 `STORED` 起应完成备份。如果最后的响应丢失，在日志仍指向该操作时，重复同一 `capture` 可以取回已有密文。

- **源主机已重启或密文文件丢失。** 核实原主机状态、唯一写入权及外部任务暂停情况。请求新的 `return-source-plan` 并查看 `next_action`。`ABANDON_GENERATION` 表示该备份不可用。只有在原主机仍是唯一权威写入方、替代主机未启用且您同意对备份的处理时，才批准 `return-source`。放弃该备份后请检查服务并重新备份。如果未收到响应，请重新获取 `return-source-plan` 并核对操作 ID。新写入的保留记录或进入 `ABORTING` 阶段都会改变计划。收到 `PLAN_CHANGED` 后请重新核实状态并单独批准新计划。重启后不能继续原冻结操作。

```bash
bin/solo-vps rebuild return-source-plan --state "$SOURCE" --json
bin/solo-vps rebuild return-source --state "$SOURCE" \
  --approve-plan "$RETURN_PLAN" --exclusive --json
```

- **目标主机。** 遇到 `RESTORE_PENDING` 时，在继续同一操作前核对原回执、预留、隔离、阶段及 `restore-plan`。在 `STAGED` 或 `OPENING` 按清单顺序查看 `writer_access`。拥有数据库登录权、文件权限、`ACTIVE` 或 `UNKNOWN` 均应视为可能已发生写入。切勿重新启用旧写入方或用备份覆盖新数据。

- **在 `STAGED` 或 `OPENING` 期间重启。** 确认原主机仍然离线，检查私有面板、双向隔离、每个服务和写入权限。再次执行 `restore-plan`。`REAUTHORIZE_OPENING` 将新计划绑定到本次启动、上次授权和实际观测的服务。仅对同一次操作和同一份备份重新授权。带新 ID 的 `restore` 只会继续启动服务，不会重新导入数据库。先查清任何 `UNKNOWN` 的原因。

- **等待目标就绪。** 在传输前，控制器为持锁检查预留 180 秒，每个服务再加 240 秒。超时后操作可能仍在进行。保留日志，先查询 `status`。

- **之前验证成功，本次检查失败。** `phase=PRIVATE_VERIFIED` 记录最近完成的阶段。若 `status` 现在返回 `CHECK_REPLACEMENT`，请保持隔离，查看 `failed_check` 和 `writer_access`。`SERVICE_READ_TIMEOUT` 表示读取 Coolify 已保存的服务配置超过 120 秒。检查主机负载和面板后，仅重试 `status`。先前的回执无法证明当前状态。

- **结果不明。** 如果出现 `INSPECT_PARTIAL_IMPORT`、`REVIEW_REBOOT`、服务启动结果不明或 `CHECK_REPLACEMENT`，请保持隔离，保留两个日志并与操作员调查原因。当能证明不会丢失新数据时，准备另一台空主机并使用新计划。命令无法证明公开可用性或合并已分叉的数据库。
