# 为 Coolify 控制台配置 HTTPS

在通过 SSH 隧道注册 Coolify 所有者后，使用本指南。在实例设置中指定控制台域名，再验证浏览器登录和实时连接。

## 设置控制台 URL

1. 在 DNS 服务商的控制台中，为控制台域名添加一条 **A** 记录，例如 `coolify.example.com`，值为 VPS 的公网 IPv4 地址。将示例域名换成自己的域名。使用 Cloudflare 时，请选 **DNS only**。仅在 IPv6 已正确路由到这台 VPS 且可以访问 HTTPS 时，才发布 AAAA 记录。
2. 在 Coolify 左侧栏中，选择 **Settings → Configuration → General**。
3. 将 **URL** 设为完整地址，例如 `https://coolify.example.com`，然后点击 **Save**。服务器的 **IP Address/Domain** 字段是 SSH 连接地址。内置服务器应保留 `host.docker.internal`。
4. 在新标签页打开 HTTPS 地址，确认浏览器信任证书并成功登录，再关闭原 SSH 隧道。

如果现有服务器显示 **Proxy changes not applied**，请在 Coolify 中检查代理设置，点击 **Restart proxy**，等待 **Proxy Running**。在已有应用运行的服务器上，重启代理会短暂中断经代理转发的流量。

如果更改了现有控制台地址，还需更新 **Servers → 你的服务器 → Sentinel → Configuration → Coolify URL**。点击 **Sync** 或 **Restart** 应用更改，并等待 **Sentinel In Sync**。

## 检查服务器

在 VPS 上，以配置好的管理员身份进入 Solo VPS 目录并运行：

```bash
make verify-coolify
make audit
```

检查会验证控制台和实时连接的环回地址端点，同时检查能否通过受管理的目标地址直接访问这些端口。管理端口继续保持私有。

| 访问路径 | TCP 端口 |
| --- | --- |
| 公网 SSH 和 HTTP/HTTPS 代理 | 22、80、443 |
| 仅通过环回接口访问的管理端口 | 8000、6001、6002 |

## 测试浏览器终端

在 **Servers → 你的服务器 → Security → General** 中找到 **Terminal access**。需要此功能时，请点击 **Enable terminal**。为一个正在运行的应用打开 **Terminal**，然后运行以下只读检查：

```sh
id
pwd
printf 'terminal-ok\n'
```

终端会显示所选容器中的用户和工作目录，最后输出 `terminal-ok`。终端通过与控制台相同的 HTTPS 路由建立实时 WebSocket 连接。

## 排查访问问题

- **无法通过 HTTPS 打开控制台。** 检查 A 记录、已有的 AAAA 记录、服务商的 80/443 端口和 **Proxy Running** 状态。对照浏览器地址与实例的 **URL**。排查时保持私有隧道可用。
- **控制台可以打开，但终端失败。** 运行 `make verify-coolify`，检查 **Terminal access**，再在浏览器开发者工具中查看失败的 WebSocket 请求。如果服务器检查通过，请检查 HTTPS 代理路由和浏览器会话。保持端口 6002 私有，提交报告前清除 cookie、请求头和令牌。
- **Sentinel 一直未同步。** 检查 VPS 能否访问配置的 HTTPS 地址，以及 VPS 是否信任该地址的证书链。

另见 [Coolify DNS 配置](https://coolify.io/docs/knowledge-base/dns-configuration)和 [Web 终端参考](https://coolify.io/docs/core/infrastructure/servers/web-terminal)。
