# 从丢失的 VPS 恢复

如果旧 VPS 仍可访问，请先[清点备份、镜像和卷](move.md)，趁还能访问时补齐缺失材料。如果旧服务器已丢失，请新建一台 VPS，使用与原主机相同的发行版和版本，并按备份记录选用经过核验的 Solo VPS 源码和完全相同的 Coolify 版本。

在私有虚拟机演练中，已分别在 Ubuntu 24.04、Ubuntu 26.04 和 Debian 13 上恢复面板、示例数据库和文件。每次演练的源端和恢复端使用相同系统和版本，并在私有网络上使用 HTTPS。公网流量切换与跨版本恢复需要另行演练。

在 [2.2 分支测试](setup.md#systems-22)中，两台虚拟机使用相同的系统版本和 Coolify 版本。此场景不包括跨发行版恢复，也不包括通过 `recover-management` 接管运行中的面板。

## 恢复顺序

```text
旧 VPS 丢失
↓
准备使用相同系统和版本的新主机
↓
恢复 Solo VPS 配置及操作所需资料
↓
配置主机并加固 SSH
↓
全新安装相同版本的 Coolify
↓
恢复 Coolify 实例数据库和密钥
↓
恢复应用的 PostgreSQL 数据
↓
使用固定摘要的镜像重新部署应用
↓
必要时切换 DNS
↓
运行验证和审计并从公网检查服务健康
```

## 必须独立于旧 VPS 保存的材料

请确保旧 VPS 丢失后仍能取得以下材料。

1. 经过核验的 Solo VPS 发布版本或准确的源码修订。
2. 保存在 VPS 之外的恢复包。
3. 工作电脑上的 age 私钥及其单独保存的备份。
4. 异地 restic 仓库和加密的备份凭据。
5. 保存在 VPS 之外的 **Coolify 实例数据库备份**。
6. 保存在 VPS 之外的应用 PostgreSQL 逻辑备份。
7. Git 仓库及按**不可变摘要**固定的 GHCR 镜像。
8. DNS 管理和 VPS 服务商账户的访问权限。

如果应用将重要数据存入其他持久卷，请按应用补充备份和恢复步骤。这些卷不在 Solo VPS 核心备份的自动保护范围内。

## 1. 事先导出并另存恢复包

在当前控制端，从已经核验的 Solo VPS 目录运行导出。选择私有的新路径，并将当前源码的准确提交记录到恢复包中。

```bash
KIT_PATH="$HOME/solo-vps-recovery-kit.tar.gz"
SOURCE_REVISION=$(git rev-parse HEAD) &&
  make recovery-kit-export RECOVERY_KIT_OUTPUT="$KIT_PATH" RECOVERY_SOURCE_REVISION="$SOURCE_REVISION"
```

将归档复制到工作电脑上的私有目录或独立存储。在工作电脑的 Solo VPS 目录中验证这个副本，输入其绝对路径。

```bash
read -r -p 'Path to the copied recovery kit: ' KIT_PATH
make recovery-kit-verify RECOVERY_KIT_OUTPUT="$KIT_PATH"
```

导出可能包含非敏感配置、公开的 SOPS 策略、加密文件和少量控制端状态。如果加密文件在另一台电脑上生成，请在对应电脑上确认文件可以独立找回。age 私钥和管理员 SSH 私钥应分别保存在受保护的位置。

## 2. 准备替代 VPS

按旧主机的版本安装 Ubuntu 26.04、Ubuntu 24.04 或 Debian 13。在恢复数据之前，先将新主机与公网流量及部署任务隔离。

在新 VPS 上准备工作目录，将已验证的恢复包解压到源码目录以外的数据目录中。命令会拒绝覆盖现有文件。如果使用自定义数据目录，请在解压和后续配置中使用相同的 `SOLO_VPS_DATA_DIR`。

```bash
read -r -p 'Path to the copied recovery kit: ' KIT_PATH
make recovery-kit-extract RECOVERY_KIT_OUTPUT="$KIT_PATH"
```

将 `server.host` 改为新 VPS 的地址，保留原有的 `server.hostname`，便于 restic 找到已有仓库和匹配快照。为新主机重建清单，并通过服务商控制台核对新的 SSH 主机指纹。按[快速入门](quick-start.md)完成新主机配置和管理员访问验证：运行 `make apply`，验证管理员能重新登录并使用 sudo，最后运行 `make secure`。

## 3. 全新安装 Coolify

安装**与旧主机完全相同、且受支持的 Coolify 版本**。

```bash
make platform
```

将旧 `/data/coolify` 的文件恢复到独立目录，避免覆盖正在运行的新实例。

## 4. 将 restic 快照恢复到暂存目录

在工作电脑上使用原有的 `backup.enc.yaml` 和 age 私钥[下发运行凭据](backups-restic.md)。在新 VPS 上安装备份服务，再用 `make backup-repository-adopt` 检查仓库访问权限。如果访问失败，核对端点、主机名和凭据。此步骤使用已有仓库。

以管理员身份进入新 VPS 的项目目录。每次尝试都使用新名称。Ansible 会先检查路径未被占用，再创建由 root 拥有、权限为 `0700` 的私有目录。命令失败时请停止，保留已还原的部分数据供检查。成功后请在同一终端继续第 5 步，以保留 `RECOVERY_STAGING_ROOT`。

```bash
unset RECOVERY_STAGING_ROOT && read -r RECOVERY_SUFFIX < /proc/sys/kernel/random/uuid &&
  RECOVERY_STAGING_ROOT="/var/tmp/solo-vps-disaster-recovery/recovery-${RECOVERY_SUFFIX:?}"
```

设置新名称成功后，在当前终端中开始还原。

```bash
make backup-restore-staging RECOVERY_STAGING_ROOT="${RECOVERY_STAGING_ROOT:?}" \
  RECOVERY_STAGING_CONFIRM=I_HAVE_VERIFIED_A_PRIVATE_DISASTER_RECOVERY_STAGING_DIRECTORY
```

命令会在此目录保留最新且符合时效要求的匹配快照。核对命令输出的快照 ID 和创建时间与 Coolify 备份记录是否一致。如果快照过期、不匹配或缺少关键文件，请停下来检查恢复材料。暂存目录应独立于 `/data/coolify`。

## 5. 检查 Coolify 实例备份与恢复计划

将 Coolify 实例数据库转储下载到新 VPS 的私有目录中。在与第 4 步相同的终端输入转储文件的绝对路径。只读计划需要以 root 身份运行，才能访问暂存目录中的文件。

```bash
read -r -p 'Path to the Coolify instance dump: ' COOLIFY_DUMP_PATH
sudo make coolify-instance-restore-inspect COOLIFY_INSTANCE_BACKUP_ARCHIVE="$COOLIFY_DUMP_PATH"
```

归档检查成功后，生成恢复计划。

```bash
sudo make coolify-instance-restore-plan \
  COOLIFY_INSTANCE_BACKUP_ARCHIVE="$COOLIFY_DUMP_PATH" \
  RECOVERY_STAGING_ROOT="$RECOVERY_STAGING_ROOT"
```

归档检查优先使用本机的 `pg_restore`，也可使用新 VPS 上运行中的 `coolify-db` 容器内的 `pg_restore`。实际恢复会覆盖实例数据库，只能在核验过的替代主机上按确认步骤执行。

**两端 Coolify 版本必须相同。** 生成和应用计划时，工具会检查新主机的安装标记、暂存文件中可能存在的受管理安装标记，以及新旧环境中的 `LATEST_IMAGE`。版本冲突、镜像写法错误或固定的 SHA-256 摘要不一致时，工具会在停止容器或更改数据库之前终止。请选用同一批次备份的转储和配置。可读取的 PostgreSQL 转储本身无法表明 Coolify 版本。老快照如果缺少版本信息，应通过其他独立记录核对。不要编辑标记或去掉镜像摘要来绕过验证。

停止服务前，恢复工具会比对当前运行的面板、本地镜像 ID 和生效的 Compose 配置。它连接本机 Docker 套接字，忽略从当前环境继承的 Docker 上下文或 Compose 镜像覆盖。Compose 所用镜像必须已保存在本机。恢复过程会复用镜像，不会重新拉取标签。仅凭标签无法确认原始镜像的内容。Make 目标使用当前源码中的 Reviewed 版本。来自更新的 Stable 版本的备份，需要另行验证过的同版本安装。

恢复将保留新平台所需的**新密钥和凭据**，还原旧 Coolify 实例数据库，通过 `APP_PREVIOUS_KEYS` 恢复原有的应用加密密钥，并还原 Coolify 所需的 SSH 密钥。只有恢复数据库中为本机指定的密钥才被授权在本机登录。

### 在已核验的新主机上执行恢复

通过服务商控制台确认当前连接的是新 VPS，再核对归档与快照是否匹配，并确认归档检查和恢复计划都已通过。只在满足这些条件时继续。恢复会替换 Coolify 实例数据库并暂时停止面板。暂停其他平台变更，保持服务商控制台可用。

在第 4、5 步所用的管理员终端为这次恢复选定唯一 ID。只在新 VPS 上创建这个标记。命令拒绝覆盖已有标记。

```bash
RECOVERY_TARGET_ID=$(basename "$RECOVERY_STAGING_ROOT")
printf '%s\n' "$RECOVERY_TARGET_ID" | sudo sh -c 'umask 077; set -C; cat > /root/.solo-vps-disaster-recovery-target'
```

创建标记后，从同一 Solo VPS 目录执行恢复。

```bash
make coolify-instance-restore-apply \
  COOLIFY_INSTANCE_BACKUP_ARCHIVE="$COOLIFY_DUMP_PATH" \
  RECOVERY_STAGING_ROOT="$RECOVERY_STAGING_ROOT" \
  RECOVERY_TARGET_ID="$RECOVERY_TARGET_ID" \
  RECOVERY_TARGET_CONFIRM=I_HAVE_VERIFIED_THE_REPLACEMENT_VPS_FOR_COOLIFY_RESTORE
```

预期看到 `PASS Coolify instance database + identity restore`。登录恢复后的面板，检查资源。如果失败，保留转储、暂存文件和标记，先排查错误再重试。

## 6. 恢复应用的 PostgreSQL 数据

将每个应用的逻辑归档还原到对应的新数据库，并通过与应用有关的只读查询核对数据。

按照 [PostgreSQL 备份和恢复](database-backups.md)操作。

Coolify 实例数据库恢复完成后，仍需单独恢复应用的 PostgreSQL 数据。

## 7. 重新部署应用

从已核验的 Git 提交及 GHCR 镜像重新部署。使用**不可变的镜像摘要**来定位备份所用版本。

容器镜像回滚与数据库或架构恢复是两个独立操作。

## 8. 切换 DNS 并验证

如果公网地址发生变化，在 DNS 或服务商控制台修改路由。随后运行以下检查。

```bash
make verify-coolify
make verify
make audit
```

最后，从 VPS 外部验证以下项目。

- 应用的公开健康检查端点。
- PostgreSQL 恢复后的预期应用数据。
- 外部可用性监控是否发出恢复通知。
- 已配置外部日志留存时，确认日志仍在送达。

## 确认应用已恢复

新 VPS 能启动后，还要核对以下结果。

- Coolify 的资源和设置可正常使用。
- 应用 PostgreSQL 包含预期数据。
- 应用已从已固定摘要的镜像成功部署。
- 公网路由正常。
- 主机验证和审计通过。
- 外部可正常访问服务。

## 独立保存恢复材料

restic 文件快照、Coolify 实例数据库、应用 PostgreSQL 备份、恢复包、Git 和 GHCR 产物以及服务商访问权限，各用于独立的恢复步骤。安排存放位置和权限时，确保丢失唯一一台 VPS 后仍能取得这些资源。
