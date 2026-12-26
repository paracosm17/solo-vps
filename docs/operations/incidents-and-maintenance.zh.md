# 处理应用故障和计划维护

以最近一次确认正常的状态为起点。记录故障时间、受影响的应用或主机、最近一次部署或配置变更，以及首个错误。尝试修复前，先从 VPS 外部查看应用的公开健康检查地址，并确认是否已有操作正在进行。

## 确定从哪里排查

| 现象 | 排查起点 |
| --- | --- |
| 拉取请求的检查失败 | 在 GitHub 打开失败的 PR 检查，查看第一个失败步骤。修复分支，等检查全部通过再合并。 |
| `main` 分支在测试、迁移预检、发布或镜像摘要验证阶段失败 | 在 GitHub Actions 中找到失败的任务，检查旧版本是否仍能从外部访问。候选版本尚未进入 **Deploy immutable image to Coolify**。 |
| **Deploy immutable image to Coolify** 失败 | 发起新部署前，先查看部署工具的结果和 Coolify 中的 **Deployments**。 |
| 没有发布新版本，但健康检查失败 | 查看公开 URL、Coolify 应用的 **Logs** 和外部监控中的历史记录。如果 SSH 也无法访问，请使用服务商控制台。 |
| Coolify 不可用，但 SSH 正常 | 先查看[服务器状态和容器日志](status-and-logs.md)，再检查受管平台。 |

## 部署失败或长时间没有响应

在 GitHub Actions 中打开失败的部署任务，然后在 Coolify 的 **Application → Deployments** 中查看同一次发布。

- `DEPLOY_FAILED_ROLLBACK_OK`：部署工具已恢复之前的不可变镜像，并确认它通过了健康检查。通过公开的应用 URL 和 `/healthz` 验证旧版本。失败候选版本的 CI 检查仍为失败状态。
- `DEPLOY_FAILED_ROLLBACK_FAILED`：保留部署错误，检查当前应用和镜像是否与预期一致。等 Coolify 确认前一项操作完成后，使用 CI 输出的已知良好摘要，遵循[部署失败恢复指南](deployment-rollback.md)。
- 超时或结果未知：等待 Coolify 给出明确的最终状态。原部署可能仍在进行。结果未明时，请暂停其他部署。

镜像回滚会恢复容器镜像。数据库迁移、数据变更和其他影响需按各自的恢复方案检查。确认服务恢复运行后，再通过新的 PR 修复失败的候选版本。

## 没有发布新版本，但应用不可用

1. 打开公开的 `/healthz` URL。如果已配置 UptimeRobot，请与其当前状态对照。
2. 在 Coolify 中查看应用状态、近期的 **Deployments** 和 **Logs**。如果应用已经停止，并且没有正在进行的部署，请选择 **Start**，然后重新检查 `/healthz`。
3. 如果故障始于修改 **Environment Variables**，请恢复旧值。敏感值从你的密钥存储中取回。选择 **Save**，等正在进行的部署完成后再重新部署。等待 **Running (healthy)** 并验证受影响的应用功能。
4. 在 Grafana 中，使用 **Drilldown → Logs** 查看故障时段的日志，用 **Drilldown → Metrics** 检查 CPU、内存和 `/` 的可用磁盘空间。

如果这些检查指向主机问题，请在控制端运行：

```bash
make ops-status
make verify
make audit
```

审计输出中的 `UNAVAILABLE` 表示该项需要另外验证。使用 `make verify-coolify` 检查 Coolify 运行状态，使用 `make backup-status` 检查已配置的异地仓库。只在工作站使用的 SOPS 工具，在 VPS 上可能显示为未配置。如果 SSH 不可用，请打开服务商控制台先排查主机状态，再变更访问规则。

## 重启收集器或检查备份状态

如果应用仍可访问，只有 Grafana 数据停止更新，请登录 VPS，在 `~/solo-vps` 中排查对应的收集器。

对于留存日志：

```bash
sudo systemctl restart solo-vps-alloy.service
make verify-observability-runtime
```

向应用发起一个新请求，然后在 Grafana 中找到对应的新记录。

对于指标：

```bash
sudo systemctl restart solo-vps-metrics.service
make verify-metrics-runtime
```

等待新的采样数据，然后在 **Drilldown → Metrics** 中点击 **Refresh**。

异地备份检查从 `make backup-status` 开始。需要新快照时，`make backup` 会写入已配置的仓库并执行检查。仓库和恢复的检查方法见[异地备份](offsite-backups.md)。

## 更换 CI 部署令牌

如果使用了[第 2 章](first-app.md)中有效期为 30 天的令牌，请在到期前更换。

1. 在 Coolify 中打开 **Keys & Tokens → API Tokens**。创建新的令牌，授予 `read`、`write` 和 `deploy` 权限，保持 `root` 和 `read:sensitive` 关闭。将新值保存在密码管理器中。
2. 在 GitHub 中打开 **Settings → Environments → production → Environment secrets**，更新 `COOLIFY_API_TOKEN`。
3. 验证下一次常规发布，再撤销旧令牌。如果令牌已经泄露，请立即撤销，然后将 GitHub 密钥更新为新令牌。

## 为计划内重启做好准备

Ubuntu 安全更新由 `unattended-upgrades` 安装。在这个配置下，Coolify 自己的 **Automatic security updates** 开关保持关闭。如果 Ubuntu 要求重启，请安排在服务商控制台可用、重启后能够及时验证主机的时间。

在 VPS 上检查 UFW 能否在开机时启动：

```bash
systemctl show ufw.service -p LoadState -p UnitFileState -p ActiveState
```

应看到 `loaded`、`enabled` 和 `active`。如果 UFW 服务被屏蔽，请保留一个可用的 SSH 会话，并打开服务商控制台。恢复启用前，核对保存的 IPv4/IPv6 规则和 TCP `22` 的访问状态。修复后以及重启后，都要再测试一次新会话登录。

如果有软件包被保留在旧版本，先检查依赖计划和可用空间。例如，以下命令会模拟升级 `linux-firmware`：

```bash
sudo apt-get -s --no-remove install --only-upgrade linux-firmware
```

检查计划中新增的软件包和需要重启的服务。如果上一次软件包操作失败，请使用 `sudo dpkg --audit` 检查其状态。

### 重启前

1. 确认 GitHub 和 Coolify 中没有正在进行的部署。
2. 从 VPS 外部检查 `/healthz`。
3. 在控制端运行 `make verify` 和 `make audit`。已配置异地备份时，运行 `make backup-status`，确认所需的最近一次 PostgreSQL 备份已完成。
4. 在维护窗口内，在 VPS 上运行 `sudo reboot`。SSH 会话将断开。

### 重启后

1. 使用配置中的管理员身份重新连接，在当前代码目录中运行 `make verify` 和 `make audit`。
2. 对于已经启用的可选收集器，使用 `make verify-observability-runtime` 和 `make verify-metrics-runtime` 验证，并在 Grafana 中确认收到新的数据。
3. 已配置异地备份时，运行 `make backup-status`，并通过 `systemctl list-timers solo-vps-backup.timer --no-pager` 查看定时器。
4. 再次检查外部健康地址，确认监控显示 **Up**。如果之前暂停了监控，请恢复。

!!! note "使用临时 VPS 演练"
    生产 VPS 需要重启时请使用此清单。维护演练请在临时 VPS 上进行。

## 升级前检查组件版本

在控制端运行 `make update` 可查看可用的维护操作。参照[更新 Solo VPS、Coolify 和 Traefik](updates.md)选择已注册的渠道，并按[升级指南](../upgrades.md)检查组件的前置条件。如果需要重建 VPS，请按照 [VPS 丢失恢复](../disaster-recovery.md)操作。
