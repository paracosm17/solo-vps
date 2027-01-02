# 跨服务商建立 NAT 私有链路

**[一个 Coolify 控制面板、独立入口与多台应用服务器](regional.md)** · 调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。

假设 NAT 后的应用节点已在 `127.0.0.1:12443` 提供 TLS 服务。可达的 SSH 入口需在 `127.0.0.1:12444` 使用该服务。连接由应用节点发起。只有入口需要可达地址，应用节点无需独享公网 IPv4。

`bin/solo-vps mcp start --goal nat-link` 显示前提条件。链路不授予面板访问权，不注册[工作节点](workers.md)，也不修改 DNS 或入口规则。工作节点需要独立的私有网络，[安装向导](setup.md) 仍要求公网地址。应用认证与对外发布由运维人员负责。

## 准备两端

两端均使用已核验的完整源码、无 sudo 权限的独立账户及私有目录 `D`。使用无空格、无符号链接且其他人不可写的绝对路径。按实际名称和空闲端口修改 `link.json`。勿使用管理密钥。

```json
{
  "gateway": "entry.example.com",
  "login": "solo-link-demo",
  "ssh_port": 22,
  "listen": 12444,
  "target": 12443,
  "tls_name": "app.example.com"
}
```

在应用端新建的空目录中生成无人值守密钥。`identity` 只保留在应用端，权限 0600。仅将 `client.pub` 送到入口。两端都需 `service.pem`（只含服务叶证书）及单行 `known_hosts`，格式为 `solo-entry ssh-ed25519 BASE64`。通过独立可信渠道核实入口的真实主机密钥，勿信任未经认证的首次响应。

```bash
umask 077
ssh-keygen -q -t ed25519 -N "" -f "$D/identity"
cp "$D/identity.pub" "$D/client.pub"
```

在两端以各自目录所有者身份执行 `plan`。通过独立渠道核对设置、密钥、证书、端口和相同的 `plan` 值。将审核值赋给 `PIN`。任何变更（包括续签证书）都需重新核对。

```bash
bin/solo-vps nat-link plan "$D"
```

## 限制入口并验证链路

在入口核查两条命令的输出。管理员为专用用户安装规则，并在指定 `AuthorizedKeysFile` 中写入唯一的密钥行。保留控制台访问。生效前用 `sshd -t` 检查配置，用 `sshd -T -C` 核对实际连接的规则。排除该账户的其他认证路径，包括受信 SSH 证书机构。复查现有 `AllowUsers`、`Match` 和文件权限。

```bash
bin/solo-vps nat-link policy "$D" --expect "$PIN"
bin/solo-vps nat-link key "$D" --expect "$PIN"
```

使用 `sshd -T -C` 确认 `AuthorizedKeysCommand none`、`TrustedUserCAKeys none` 和 `PubkeyAcceptedAlgorithms ssh-ed25519`。

必须有 `PermitListen 127.0.0.1:12444`、`GatewayPorts no`、`MaxSessions 0` 和 `AllowTcpForwarding remote`。`PermitListen` 仅限制监听端口。持有被盗密钥的客户端可以更改目标，因此每个消费者每次连接都必须验证服务名称和固定证书。其他本地进程也能访问回环端口。请在应用层认证请求。

在应用节点前台执行 `run`。用另一个终端在入口执行 `check`。

```bash
bin/solo-vps nat-link run "$D" --expect "$PIN"
```

```bash
bin/solo-vps nat-link check "$D" --expect "$PIN"
```

`TLS_VERIFIED` 确认检查时的 TLS 1.3、名称和证书。用 `ss -lnt` 核对监听端口，再用新的一次性请求验证服务。遇到 `CHECK_LINK`、`CHECK_PROFILE`、`TLS_MISMATCH`、额外端口或未知密钥时停止。私有链路无法证明公网可达性。

## 重连与移除

自动重连由外部进程管理器负责。下面是应用节点的 systemd 服务段示例。请替换为独立的本地用户、绝对路径和已核验的 `PLAN` 值，由管理员安装服务。

```ini
[Service]
User=solo-outbound
ExecStart=/opt/solo-vps/bin/solo-vps nat-link run /etc/solo-link --expect PLAN
Restart=always
RestartSec=10s
KillMode=control-group
NoNewPrivileges=yes
```

测试期间只中断此客户端。确认监听消失，重连后再核验 TLS 和新的一次性响应。回滚时先撤下依赖路由，再停止并禁用该服务，撤销密钥，结束残留会话，确认端口已关闭且再次登录被拒绝。检查配置后移除专用规则，保留管理访问。
