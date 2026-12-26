# 文件与安装状态

克隆仓库只能取得项目文件。管理已有的 VPS 还需要它的配置、主机清单和操作记录。应用数据保存在 VPS 上。

## 查找文件

在 Linux 控制端上，以安装时使用的账户进入项目目录。首次安装时，VPS 本身也可以作为控制端。在切换目录或用户之前，运行以下命令。

```bash
make paths
```

检查 `source`、`data`、`config`、`inventory` 和 `state`。每个用户都有自己的主目录。如果路径不对，先核对当前账户和环境变量，再运行 `make init` 或注册服务器。

## Linux 默认目录结构

以下示例假定项目位于 `~/solo-vps`，且未通过环境变量修改路径。数据根目录默认为 `$XDG_DATA_HOME/solo-vps` 或 `~/.local/share/solo-vps`，可用 `SOLO_VPS_DATA_DIR` 指定其他位置。部分目录仅在启用对应功能后出现。

```text
~/.local/share/solo-vps/
├── config/
│   ├── config.yml
│   └── hosts.yml
├── toolchain/
├── sops/
├── secrets/
│   ├── backup.enc.yaml
│   ├── metrics.enc.yaml
│   └── observability.enc.yaml
├── evidence/
│   └── disposable-clean-target/
└── state/
    ├── cli/
    └── database-backups/
```

- `config/` 保存安装配置和 Ansible 主机清单。两者都应放在 Git 仓库之外。
- `toolchain/` 存放本地工具，`sops/` 记录策略和接收者公钥，`secrets/` 存放加密的凭据文件。请单独保管 [age 私钥](secrets-sops-age.md)。
- `evidence/disposable-clean-target/` 供维护者在可选的测试环境中使用。
- `state/database-backups/` 记录哪些 Coolify 备份计划由 Solo VPS 管理。此处不存放数据库或 S3 凭据。

## CLI 状态

`$SOLO_VPS_STATE_DIR/cli/` 目录中的 `installation.json` 标识已注册的版本，并指向源码、配置、主机清单和 Ansible 环境。`~/.local/lib/solo-vps-cli/` 中的启动器版本可能更新。详见[注册说明](command-reference.md)。

CLI 目录权限为 `0700`，文件权限为 `0600`。`reports/latest` 指向最近一份已完成的报告。`reports/.metadata/` 保存对应的结构化结果和完整性信息。如果生成首份报告时中断，用相同的注册参数重试即可在本地完成发布。

如果存在 `operation-journal.json`，请保留它。若日志格式比当前 CLI 支持的版本更新，CLI 会阻止创建计划。再次修改前，先[查看上次操作](operations/status-and-logs.md)。

## VPS 上的文件

| 路径 | 用途 |
| --- | --- |
| `/data/coolify/` | 面板及相关服务使用的文件 |
| `/etc/solo-vps/backup/` | 仅 root 可读取的备份设置和凭据 |
| `/run/solo-vps-docker-api/` | 可选日志采集器使用的套接字 |
| `/etc/tmpfiles.d/solo-vps-observability.conf` | 启动时重新创建套接字目录的规则 |

## 安全切换源码目录

1. 保留原有源码并备份控制端状态。保存向导的原始文件和所有未完成操作的记录。
2. 按[升级指南](upgrades.md)在独立目录准备已验证的版本。用同一账户分别在两个目录中运行 `make paths`，比较输出。
3. 修改主机之前，先检查控制端并运行 `make doctor`。如果路径或版本与预期不符，先停止操作并查明原因。

切回旧源码不会改变正在运行的容器或数据库。如果原 VPS 已丢失，请参阅[恢复指南](disaster-recovery.md)。
