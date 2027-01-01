# 准备迁移 VPS

退还原 VPS 之前，确认每个应用数据库、上传文件和挂载目录都能在其他主机上恢复。保留原主机运行，清点备份，再使用同一 操作系统版本、同一 Coolify 版本和同一 Solo VPS 修订进行隔离演练。

v2.3.0 的迁移规划命令会检查本地清单和恢复包。先在清单中列全所需资源，再根据报告准备演练。如果原 VPS 已丢失，请按 [VPS 丢失后的恢复指南](disaster-recovery.md)操作。

## 1. 登记应用和资源

在 **Linux 或 WSL 工作电脑**上，以日常使用的账户打开经过核验的 v2.3.0 项目副本。需要系统 Python 3.11 或更高版本以及 PyYAML。无需注册或连接 VPS。

```bash
bin/solo-vps move --init
bin/solo-vps move
```

输入源端版本、恢复包使用的准确标签或全小写的完整 Git 提交哈希，以及可接受的最大备份时长（单位为小时，范围 1–8760，默认 24）。逐个列出应用的 PostgreSQL 数据库、持久卷和绑定挂载。用逗号分隔多个条目，没有时输入 `-`。共享资源应使用同一别名。示例依次输入 `blog`、`db`、`uploads`，按 Enter 结束。应用、去重后的数据库及卷合计最多 100 项。

Debian 请输入 `13`。向导在 TOML 清单中写入 `version = 2` 及 `system = "debian-13-amd64"`。版本 2 还支持 `ubuntu-24.04-amd64` 和 `ubuntu-26.04-amd64`。版本 1 只使用 `ubuntu` 字段。请勿同时填写两个字段。

选用适合显示在报告中的别名。别名以小写拉丁字母开头，最多 32 个字符，允许小写字母、数字、下划线和连字符。请将凭据、私有名称、存储桶路径和 URL 保存在清单和操作记录之外。

只有 `--init` 会写入文件。它会在控制端配置旁创建 `move.toml`，默认位置为 `~/.local/share/solo-vps/config/move.toml`，不会覆盖现有文件。首次查看时，报告会提示缺失的核验记录。如果使用其他位置，为两条命令都添加 `--inventory /absolute/path/move.toml`。将文件保存在源码目录之外的 Linux 私有目录中。清单和恢复包应使用所有者专用的普通文件（权限 `0600`），避免使用符号链接或共享目录。

## 2. 记录核验结果

在工作电脑上编辑生成的文件。未知的信息保留为空。核验项目最初都为 `false`。检查旁边所述的事项后，才能改成 `true`。

- 按清单指定的源码修订[导出并验证恢复包](disaster-recovery.md)。在工作电脑上验证独立保存的副本，然后将其 SHA-256 记录为 `kit_sha256`。可以对副本运行 `sha256sum "$HOME/solo-vps-recovery-kit.tar.gz"`。若使用其他归档，在生成报告的命令中加上 `--kit /absolute/path/kit.tar.gz`。
- 命令行工具核对本地归档、清单、文件校验和、源码修订、归档摘要和预期的 SOPS 结构。恢复包压缩前后分别不能超过 32 MiB，最多包含 1024 个条目。另行确认能解密凭据文件并访问 restic。检查 age 私钥备份、原 Coolify 密钥、工作电脑访问权限、服务商账户和 DNS。私钥单独保管。
- 分别记录 [restic 文件](backups-restic.md)、[Coolify 实例数据库](operations/coolify-backups.md)、[应用 PostgreSQL 转储](database-backups.md)和卷备份。逐一检查挂载点、外部依赖、后台任务和写入数据的进程。每个卷都要按应用准备备份和恢复步骤。在 `method` 中选择 `archive`、`snapshot` 或 `file_copy`。
- 将每个应用的 `image` 设为包含 `sha256:` 前缀的不可变摘要。完成独立拉取后，填写实测的 `pulled_image` 和 `pulled_at`。可变标签无法唯一标识镜像。

| 副本字段 | 填写内容 |
| --- | --- |
| `location` | `object_storage`、`workstation` 或其他独立的 `external` 位置。`vps` 表示唯一的副本在原服务器上。 |
| `backup_at` | 快照或转储的原始创建时间。今天传输的旧归档仍按它的原始时间计算。使用包含时区的时间戳，如 `"2026-01-01T12:00:00Z"`。 |
| `copy_id` | 归档的 SHA-256、完整的 restic 快照 ID，或不可变副本标识或文件清单的 SHA-256。使用 64 位小写十六进制字符。 |
| `restored_id`、`restored_at` | 在隔离环境中实际恢复的副本 ID 和内容核验时间。两个字段一起填写。检查数据库中的一条记录，或读回一个已知文件。 |

## 3. 阅读报告

```bash
bin/solo-vps move
bin/solo-vps move --brief --json
```

两条命令都只读取本地文件。默认情况下，工具直接核验恢复包，其他资源按操作者提供的清单核对。时效限制适用于备份。镜像拉取和恢复包创建时间单独显示。

`--brief` 显示计数、第一个问题及下一步。检查仍覆盖全量清单。去掉 `--brief` 后，可以在终端或 `--json` 输出中查看各资源的详细结果。

即使 `[app.blog]` 写了 `volumes = ["uploads"]` 但完全漏掉了 `[volume.uploads]`，报告也会指出缺项。

```text
volume/uploads           MISSING_COPY
```

- **退出码 2** 表示应停止。查看第一个阻塞项及其他结果。`LOCAL_ONLY` 表示需要外部副本；`STALE_COPY` 表示超过时效；`NO_RESTORE` 表示没有成功恢复的记录；`OTHER_COPY_TESTED` 表示实际测试的是其他副本。新建的副本也需要自己的恢复验证。
- **退出码 0** 且显示 `REHEARSAL_CANDIDATE`，表示已登记的材料足够规划一次隔离的端到端演练。[代理报告](agents.md)仍会返回 `cutover_ready: false`。在另行决定是否切流量之前，一并检查应用、数据库记录、上传文件和 HTTPS。演练时保留 DNS 和原主机。

尽可能在原主机上补齐缺失信息。对于卷，检查运行中应用的持久存储配置，找到写入数据的路径，完成备份后在隔离目标上读回已知文件。对于 PostgreSQL 转储，对恢复后的数据库运行查询，并记录转储哈希及验证时间。 [PostgreSQL 恢复步骤](database-backups.md)

## 4. 核对将用于恢复的文件

如果有两个文件名相近的转储，或多个版本的上传文件归档，请在演练前于工作电脑上根据清单核对选定文件。对于前文的示例，在 Solo VPS 目录中执行以下命令。

```bash
bin/solo-vps move --brief \
  --check-copy postgres/db "$HOME/rehearsal/db.dump" \
  --check-copy volume/uploads "$HOME/rehearsal/uploads.tar"
```

使用完整报告中的资源名称，每项最多选一次。支持 Coolify 数据库转储（`coolify_db`）、应用转储（`postgres/<alias>`）和已归档的卷（`volume/<alias>`，`method = "archive"`）。所选资源的 `copy_id` 必须是此前记录的该文件的实际 SHA-256。若文件经过压缩或加密，请对压缩或加密后的文件计算。restic 快照 ID 与清单指纹不能用来核对归档中的实际字节。

使用自己拥有的非空私有普通文件，避免链接。路径加引号，并保持在清单和共享操作记录之外。工具会读取每个文件一次，无需解包。核对结果仅适用于本次运行。哈希匹配后，仍需确认独立备份、时效要求和恢复验证。

| 结果 | 下一步 |
| --- | --- |
| `COPY_HASH_MISMATCH` | 停止并查找预期的副本。在确认差异来源之前，保留原核验记录。 |
| `COPY_FILE_UNAVAILABLE` | 检查私有文件路径和权限，等待文件传输完成。 |
| `COPY_SELECTION_INVALID` | 对每个文件仅使用一次报告里受支持的资源名称。 |

去掉 `--brief` 后，可以同时查看文件校验和恢复验证。一个资源可能两项检查都未通过。

## 按顺序演练迁移

在工作电脑上运行 `bin/solo-vps move --plan`。可以使用同样的 `--inventory`、`--kit` 和多个 `--check-copy` 参数。使用 `--json` 查看按顺序列出的 `steps`。报告含资源别名，请私下保管。

如果清单可读取，退出码 2 只列出需修正的项目。退出码为 0 时，将替代主机与生产环境隔离，包括 SSH、邮件、回调和后台任务。使用报告指定的源码修订、操作系统 和 Coolify 版本。分别暂存文件，先恢复面板，再将每个共享数据库和卷各恢复一次。逐个验证应用及其依赖，检查已知记录、文件和 HTTPS 端点。计划不会传输数据或批准 DNS 变更。保留原主机和文件。

## 冷迁移后恢复管理 {#recover-management}

**v2.3.0 实验功能，适用于 Ubuntu 26.04、Ubuntu 24.04 或 Debian 13（amd64）。** 仅当新 VPS 上 Coolify Stable 4.7.11 正常、缺少 `/var/lib/solo-vps` 且旧 VPS 已离线时使用。源端曾由向导安装 4.7.10，后来通过 Stable 更新。保留相同的面板域名和管理员。如果替代 VPS 还未安装，请使用[灾难恢复流程](disaster-recovery.md)。

`recover-management` 仅恢复管理记录。Docker、工作负载、网络、密钥、DNS 和 Cloudflare Tunnel 保留当前设置。不要重复运行安装向导。暂停部署和其他写入操作。验证独立控制台访问权限、近期快照和主机外的应用备份。记录当前应用及数据状态，操作后再重复检查。

### 1. 收集核验材料

- 首先验证备份来源和完整性。检查归档中 `/var/lib/solo-vps/operation-guard` 下的**全部条目**，包括隐藏文件。应有 `setup.json` 和 `stable.json`，此外只允许出现 `setup.log` 和 `.reservation.json.lock`。发现其他条目时应停止。不要筛掉冲突记录来让检查通过。仅有这两个记录不足以确认备份的真实性。
- 条目无误后，通过可信的私有连接**仅传输原始 `setup.json` 和 `stable.json`**。将文件保存在活动操作目录之外的 `/root/solo-vps-evidence`。目录和文件均由 root 所有，权限分别为 `0700` 和 `0600`。旧日志和锁文件留在备份中。记录含主机的私有信息，请远离聊天记录和代码仓库。
- 保留管理员在 `~/.local/share/solo-vps/state/cli` 中的原注册记录。检查同一数据根目录下现有的 `config/config.yml`、`config/hosts.yml` 和 Ansible 工具。两个文件都应指向新主机和管理员。测试 `127.0.0.1:22` 的密钥登录及 `sudo -n true`。请勿在新主机上复用旧主机的机器标识、安装 ID、主机私钥或已固定的 SSH 主机密钥指纹。
- 在服务商控制台运行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`。将包括 `SHA256:` 前缀的已核对指纹设为 Bash 变量 `FINGERPRINT`。将 `COMMIT` 设为[发布版本的完整提交哈希](https://github.com/smisla-net/solo-vps/releases/tag/v2.3.0)，并将 `NEW_IP` 设为新 VPS 本机已配置的公网 IPv4。

### 2. 注册新控制端

比较新旧 SSH 指纹。如果旧控制端已固定主机密钥，则恢复工具会拒绝复用旧密钥。如果旧注册记录没有固定密钥，请另行确认新主机使用新生成的主机密钥。

在新 VPS 上以管理员身份打开一个 Bash 会话。为两个经过核验的源码副本选用未占用的目录。任何命令出错时均应停止。注册会写入独立的控制端状态并保留旧报告。以后打开新会话时，重新设置 `SOLO_VPS_STATE_DIR`。

克隆前设置 `umask 077`。恢复工具拒绝允许同组用户写入的文件和目录，包括 Git 元数据。该设置适用于当前会话新建的文件。

```bash
umask 077
export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/state-recovered"
src="$HOME/solo-vps-controller-2.3.0"
root_src=/root/solo-vps-management-2.3.0
repo=https://github.com/smisla-net/solo-vps.git
git clone --depth 1 --branch v2.3.0 "$repo" "$src"
sudo git clone --depth 1 --branch v2.3.0 "$repo" "$root_src"
test "$(git -C "$src" rev-parse HEAD)" = "$COMMIT" &&
  test "$(sudo git -C "$root_src" rev-parse HEAD)" = "$COMMIT" &&
  "$src/bin/solo-vps" register --source "$src" --tag v2.3.0 --commit "$COMMIT" \
    --host-public-key /etc/ssh/ssh_host_ed25519_key.pub \
    --confirm-host-key "$FINGERPRINT" --connect-host 127.0.0.1 --connect-port 22
```

### 3. 检查恢复计划

如果直接使用 DNS，面板域名应唯一解析到替代主机的地址。

如果使用 Cloudflare Tunnel，将 `CONNECTOR` 设为本机 cloudflared 容器的名称。该容器须使用宿主机网络，镜像须按摘要固定。在 Cloudflare 中确认该域名通过此隧道指向 `https://127.0.0.1:443`，并使用面板域名验证 TLS。命令会分别检查使用 SNI 的本地 HTTPS 和携带 CF-Ray 的公网 HTTPS。两次 `/api/health` 请求都必须通过证书校验，且直接返回 200。单凭这些检查无法识别 Cloudflare 背后的源站。若出现 `route_confirmation=OPERATOR_REQUIRED`，请先核对实际路由再批准。如果 Cloudflare Access 拦截检查，请停止并保留访问保护。

```bash
tool="$root_src/bin/solo-vps"
args=(--evidence /root/solo-vps-evidence --host "$NEW_IP")
```

**仅在使用 Cloudflare Tunnel 时**，在同一终端追加隧道参数。

```bash
read -r -p 'Local cloudflared container name: ' CONNECTOR
args+=(--edge cloudflare-tunnel --connector "$CONNECTOR")
```

两种路由方式使用相同命令生成计划。

```bash
sudo "$tool" recover-management "${args[@]}" --plan --json
```

计划保留现有注册。它会检查归档、新机器标识和 SSH 密钥、控制端访问、操作冲突、镜像、Compose 及覆盖配置、标记、回环端口、迁移、部署队列、代理和 Sentinel。主机尚未登记时，`status` 可能返回 `VERSION_DRIFT`。得到 `RECOVERY_PLAN` 后，检查版本和入口类型，并将 `plan_id` 记入 `PLAN_ID`。

### 4. 仅应用已批准的计划

```bash
sudo "$tool" recover-management "${args[@]}" --approve-plan "$PLAN_ID"
"$src/bin/solo-vps" status --json
sudo "$tool" update --channel stable --plan --json
```

预期看到 `RECOVERED` 以及单独的 `Rollback` 标识符。将其保存为 `ROLLBACK_ID`。没有变更时重复执行会返回同一份注册的 `REGISTERED`。状态应为 `OK`，且有 `channel=stable` 和空的 `drift` 列表。Stable 应返回 `CURRENT` 或 `STABLE_PATCH`。再次检查应用。Coolify 更新需要[另行审核和批准](operations/updates.md)。

**发生错误时**保留所有文件。`PLAN_CHANGED` 要求重新审核。遇到 `CONTROLLER_UNAVAILABLE` 时，检查管理员的 `status --json`、工具路径和 SSH 访问。发现操作冲突、运行中的任务、镜像变化、证据不完整或未知记录时应停止。不要编辑 JSON 或移除锁文件。

**回滚管理记录**要求注册和环境未变化，且没有后续任务或检查点。使用相同的源码目录和参数。

```bash
sudo "$tool" recover-management "${args[@]}" --rollback "$ROLLBACK_ID"
```

`ROLLED_BACK` 只会删除本次新增的 `recovered.json`。目录、共享锁和两份控制端注册仍会保留以供排查。不要重新连接旧主机。开始更新后应按 Stable 指南操作。管理记录回滚不会恢复应用数据或撤销迁移。
