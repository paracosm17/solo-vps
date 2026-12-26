# 配置 Ubuntu 基础环境

`make apply` 的基础阶段会设置 Linux 主机名和时区，在缓存超过一小时后刷新 APT 软件包索引，并安装 Solo VPS 所需的主机工具。应用运行环境应随应用镜像提供。升级 Ubuntu 发行版需要另行安排维护。

## 设置主机名和时区

在控制端的代码目录中运行 `make paths`，找到当前配置文件。编辑已有的 `server` 段，保留其余字段：

```yaml
server:
  host: YOUR_SERVER_IP
  hostname: solo-vps-01
  timezone: UTC
```

将 `YOUR_SERVER_IP` 替换为 SSH 连接使用的 VPS 地址。`server.hostname` 是 Linux 主机名，也用于为 Coolify 中的本机服务器命名。`server.timezone` 是系统中存在的时区名称，例如 `UTC`。

## 应用并检查

在当前控制端的代码目录中运行：

```bash
make apply
```

这个阶段会验证主机名、时区文件，以及 `ca-certificates`、`curl`、`git`、`jq`、`lsof`、`rsync`、`sudo`、`tzdata` 和 `unzip` 是否已安装。之后可通过 `make verify` 再次检查基础环境。

如果主机名检查失败，请将 VPS 上 `hostnamectl --static` 的输出与当前配置中的 `server.hostname` 对比。时区不符时，请比对 `/etc/timezone`、`/etc/localtime` 指向的文件和配置中的时区。通过控制端应用预期值，确保之后的检查与服务器的实际状态一致。
