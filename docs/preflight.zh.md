# 变更前检查控制端和 VPS

在控制端的 Solo VPS 代码目录中运行 `make doctor`。如果控制端就在 VPS 上，请使用[快速入门](quick-start.md)中为当前阶段准备的会话和代码目录。

```bash
make doctor
```

命令会检查本地工具、密钥、配置和仅包含一台目标服务器的清单，然后通过 SSH 连接、收集系统信息，并检查当前用户是 root，还是能够通过 `sudo -n` 获得 root 权限。检查通过会报告目标地址、系统 版本、系统架构、Python 版本和当前登录用户。对于计划使用的可选功能，请查看报告中的对应项目。

## 准备初次运行

使用全新安装的 Ubuntu 26.04 LTS（推荐）或 Ubuntu 24.04 LTS（amd64 或 arm64），也可使用 Debian 13（仅限 amd64）。使用智能体安装时请选择 amd64。Linux 控制端需要 GNU Make 和 Git 来获取并准备源代码。按照快速入门安装依赖，运行 `make setup`，填写持久配置，并导入工作站公钥。控制端使用 Python 3.12 或更高版本。目标服务器也需要能正常运行的 OpenSSH 服务端和 Python，供 Ansible 收集系统信息。

初次运行时，Ansible 清单应选用服务商提供的账户。如果控制端位于 VPS 上，快速入门会说明如何在 `make apply` 前运行 `make use-bootstrap` 和 `make prepare-access`。`make apply` 成功后，清单会切换到配置中的管理员。启用 SSH 加固前，从工作站新开会话验证管理员登录。

## 检查未通过时

| 首个错误 | 排查位置 |
| --- | --- |
| 缺少配置、清单或公钥 | 在当前代码目录中运行 `make paths`。核对报告中状态目录里的文件以及当前配置的字段。 |
| SSH 超时或拒绝访问 | 对照安装阶段检查清单中的登录名和地址，并核实控制端的 SSH 路由、主机密钥信任和用户密钥。如果无法连接服务器，请使用服务商控制台。 |
| 无法获取系统信息或权限不足 | 确认目标服务器安装了 Python。对于非 root 账户，请使用清单中的用户登录后运行 `sudo -n id -u`，预期输出为 `0`。 |
| 系统 版本或架构不受支持 | 使用支持的 VPS 系统镜像。 |
| Coolify 容量或运行环境不符合要求 | 完成主机配置和 SSH 加固并以管理员重新连接后，运行 `make coolify-readiness` 检查 CPU、内存、磁盘、Docker、Compose 和端口。首次运行 `make platform` 时也会执行这些检查。 |

参见[持久状态目录](state-layout.md)了解文件位置，或在[命令参考](command-reference.md)中查找当前阶段的命令。
