# 防火墙和公开端口

Solo VPS 将 UFW 配置为默认拒绝入站流量、允许出站流量。支持的公开入口是 TCP `22` 上的 SSH，以及 TCP `80` 和 `443` 上的 Coolify Web 代理。

## 配置 Web 端口

在 `make paths` 显示的当前配置中，编辑现有的 `firewall.public_ports` 列表。常规的 Coolify 安装使用两个 Web 端口：

```yaml
firewall:
  public_ports:
    - 80
    - 443
```

列表只允许填写 `80` 和 `443`，每个值最多出现一次。TCP `22` 由单独的规则处理。首次启用防火墙时，请保留可用的 SSH 会话，并确认可以使用服务商控制台。

`make apply` 会应用主机防火墙策略。对于已经受管的服务器，可在当前控制端的代码目录中运行 `make verify-firewall` 和 `make audit`，检查当前策略和实际发布的端口。验证会检查 UFW 当前和开机时的启用状态、放行规则，以及意外监听所有地址的端口。

## 检查 Docker 和服务商侧的端口

Docker 发布端口时使用单独的数据包处理路径。Coolify 的原生代理配置发布 TCP `80/443`。Solo VPS 还会针对上游代理中不受支持的 TCP `8080` 和 UDP `443`，为 IPv4 和 IPv6 安装入站防护规则。这些规则会在 Docker 启动前恢复，重新加载 UFW 后也会保留。应用容器可以在内部使用 `8080`，对外请通过 HTTP/HTTPS 代理提供访问。Coolify 管理端口 `8000/6001/6002` 仅绑定在回环地址上。

请在服务商控制面板中核对独立的防火墙或安全组，确认它们与预期公开端口一致。如果服务器使用 IPv6 对外提供服务，也请核对 IPv6 规则。从工作站新开一个 SSH 会话，并在 VPS 外部检查应用的 HTTPS 健康地址。

如果 SSH 无法访问，请通过服务商控制台检查已保存的主机规则、当前服务状态和服务商防火墙。找出是哪条规则阻断了预期连接，再调整策略。

另见 [SSH 加固](ssh-hardening.md)、[安全审计](security-audit.md)和 [Coolify 安装](coolify-installation.md)。
