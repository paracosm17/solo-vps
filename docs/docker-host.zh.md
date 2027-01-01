# 受管 VPS 上的 Docker

Solo VPS 管理主机上的 Docker 软件包、服务和守护进程配置。Coolify 使用 Docker 启动应用并管理容器网络。支持 amd64 和 arm64 架构的 Ubuntu 26.04 LTS 或 Ubuntu 24.04 LTS，以及 amd64 架构的 Debian 13。当前集成要求 Docker Engine 29.x 和 2.24.4 或更高版本的 Docker Compose 插件。

## 基础环境安装了什么

`make apply` 从 适用于 Ubuntu 或 Debian 的 Docker 仓库安装 `docker-ce`、`docker-ce-cli`、`containerd.io`、`docker-buildx-plugin` 和 `docker-compose-plugin`。初次安装检查会拒绝冲突的软件包，如 `docker.io`、`podman-docker`，以及单独管理的 `containerd` 或 `runc`。如果现有主机已经运行了容器，请保留原有运行环境和容器，再规划迁移到干净的主机。

受管的守护进程配置位于 `/etc/docker/daemon.json`：

```json
{
  "live-restore": true,
  "log-driver": "local",
  "log-opts": {
    "max-size": "20m",
    "max-file": "5"
  }
}
```

使用守护进程默认日志配置的新容器，其本地日志大小会受到限制。需要查阅超出主机日志保留范围的记录时，请使用[应用日志留存](operations/observability.md)。Docker 用户组权限相当于 root，因此只授予已经拥有相应权限的受管管理员。

## 检查正在运行的主机

在当前控制端的代码目录中运行：

```bash
make verify-docker
make audit
```

第一条命令检查 Docker 基础环境，包括 Engine 和 Compose 的版本及守护进程配置。审计会检查实际发布的容器端口。应用的常规端口应保留在 Docker 网络内部，由 Coolify 代理提供 HTTP/HTTPS 访问。参见[防火墙和公开端口](firewall.md)。

如果检查拒绝当前 Docker 主版本，请先对照[升级指南](upgrades.md)再调整软件包。如果守护进程设置有出入，请检查正在使用的 `daemon.json` 和 Solo VPS 管理的服务配置，然后再修复主机上的配置。
