# 安全加固 SSH

运行 `make apply` 后，受管管理员可以使用密钥登录，已有的访问方式也仍可用。接下来的步骤会启用公钥认证，关闭 root 登录、密码登录和键盘交互式认证。

## 确认两条访问路径

1. 从工作站打开一个新会话，以 `admin.user` 配置的用户名登录。运行 `sudo -n id -u`，预期无提示地返回 `0`。
2. 打开服务商的控制台，或确认可进入救援模式。应用变更期间，保留原有的可用 SSH 会话。

如果新账户无法登录，请参见[配置管理员访问](admin-access.md)。

## 启用加固策略

保留当前控制端会话，在准备好的 Solo VPS 代码目录中运行：

```bash
SSH_HARDENING_CONFIRM=I_HAVE_VERIFIED_PROVIDER_RECOVERY SSH_HARDENING_ADMIN_LOGIN_CONFIRM=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN make secure
```

如果控制端就在 VPS 上，命令也会为管理员准备工作目录。加固流程会在重新加载 SSH 前验证实际生效的 OpenSSH 配置，之后再通过受管身份验证新策略。

## 重新连接后再继续

从工作站使用刚才验证过的地址和密钥，重新以管理员身份连接。再次运行 `sudo -n id -u`，预期返回 `0`。如果控制端就在 VPS 上，接下来使用管理员的 `~/solo-vps` 代码目录。确认新的访问方式可用后，可以关闭保留的会话。继续[安装 Coolify](coolify-installation.md)。

验证失败时，请保留可用会话。查看第一条失败检查，确定是语法错误、实际生效的配置问题，还是连接失败。受管文件是 `/etc/ssh/sshd_config.d/00-solo-vps-hardening.conf`。如果失去访问权限，请通过服务商控制台或救援环境检查该文件，并按服务商的流程恢复登录。先验证新的 SSH 会话，再继续更改平台。
