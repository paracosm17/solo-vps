# 验证受管平台

完成安装、平台变更或恢复后，在当前控制端的代码目录中运行：

```bash
make verify
```

验证首先检查本地控制端和目标服务器的运行前条件，然后检查基础系统、管理员、防火墙、安全更新和 Docker。接着验证已完成的 SSH 和 Coolify 管理阶段，并输出平台摘要。新安装应先完成 HTTPS 和 Sentinel 配置，再执行完整的 Coolify 验证。

## 缩小问题范围

| 怀疑的问题区域 | 只读检查 |
| --- | --- |
| 控制端、清单、权限或连接 | `make doctor` |
| 加固后的 OpenSSH 策略 | `make verify-ssh` |
| UFW 规则、监听和开机启用 | `make verify-firewall` |
| APT 定时器和无人值守更新策略 | `make verify-updates` |
| Docker 主机软件包、版本和配置 | `make verify-docker` |
| Coolify 集成、健康状态和私有端口 | `make verify-coolify` |
| 安全控制和对外访问范围 | `make audit` |

从第一条失败的任务开始排查。运行 `make paths` 确认当前状态目录，从对应清单中核对目标地址和登录名，然后再分析配置不一致的原因。如果受管操作尚未完成，请参照相关的[命令参考](command-reference.md)或恢复指南。

## 检查用户实际使用的功能

从服务器外部打开公开的管理面板和应用。检查应用文档规定的健康地址，并确认当前是预期版本在提供服务。如果已配置[外部可用性告警](operations/external-uptime.md)和[备份恢复](backups-restic.md)，分别检查。主机验证反映的是受管状态，外部检查用来确认请求、告警和恢复在实际使用中都能正常工作。
