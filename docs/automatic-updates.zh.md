# 自动安全更新

Solo VPS 在执行 `make apply` 时启用 Ubuntu 的 `unattended-upgrades`。APT 使用 Ubuntu 的发行版和安全更新软件源，在可用时也纳入相应的 Ubuntu ESM 安全更新源。常规 `-updates`、`-proposed`、`-backports`、PPA 和第三方仓库均不在自动更新策略中。Docker 和 Coolify 按各自的[升级流程](upgrades.md)更新。

## 检查当前策略

在控制端的代码目录中运行：

```bash
make verify-updates
```

命令会读取当前生效的 APT 策略，确认 `apt-daily.timer` 和 `apt-daily-upgrade.timer` 已启用并处于活动状态。报告会显示 `reboot_required` 和更新日志目录 `/var/log/unattended-upgrades`。检查通过表示配置和定时器符合预期。要确定某个更新是否已成功安装，请查阅 VPS 上的更新日志。

Coolify 的 **Automatic security updates** 开关控制它自己的更新程序。使用 Solo VPS 通过 APT 管理主机时，请将此开关保持关闭。

## 安排必要的重启

Ubuntu 创建 `/var/run/reboot-required` 后，主机会继续运行。请在能够重新连接并立即检查服务器的时间安排重启，按照[故障处理和维护](operations/incidents-and-maintenance.md)中的清单操作，包括重启后从外部检查应用健康状态。

如果检查报告额外的 APT 软件源或未运行的定时器，请将实际生效的配置与 `/etc/apt/apt.conf.d/99zz-solo-vps-unattended-upgrades` 对比，并检查本地配置是否覆盖了它。按明确的升级流程变更 Docker 和 Coolify 版本。
