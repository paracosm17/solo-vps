# 服务器状态和日志

此处独立命令用于 **single**。[Mini](../mini.md) 请使用 `bin/solo-vps mini status --profile "$profile"`。不要在成员上执行单机写入。

Coolify 或 Grafana 无法访问时，可以在当前 Linux 控制端的代码目录中运行以下只读检查。常规发布、实时日志和应用配置请使用[日常运维界面](operator-ui.md)。

## 查找下一步操作

必要时先[注册安装](../command-reference.md#register)，然后在控制端的 v2.4.0 代码目录中运行：

```bash
bin/solo-vps next
```

查看当前检查结果和历史记录。出现 `AUDIT_FAILED` 时，重新运行响应中提示的验证。出现 `OPERATION_UNRESOLVED` 时，保留操作日志和锁定记录，直到查明尚未完成的阶段。参见[运维响应指南](../agents.md)。v0.2.9 可使用下文的 Make 命令。

## 检查 Stable 补丁

在注册的控制端上运行：

```bash
solo-vps status --json
```

Stable 补丁验证通过时，`reason_code` 为 `OK`，`channel` 为 `stable`，`drift` 列表为空。已运行的 Coolify 补丁版本可以不同于 `coolify.expected` 中的源代码基准。通过 `source.tag` 确认注册的源代码版本。更新启动器会保留注册记录。如果[迁移后恢复了管理功能](../move.md#recover-management)，请先选择恢复后的注册记录。使用该指南中的状态目录时：

```bash
export SOLO_VPS_STATE_DIR="$HOME/.local/share/solo-vps/state-recovered"
```

在 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13（amd64） 的引导安装中，命令会核对受保护的 Stable 记录、安装历史、清单文件、标记和正在使用的 Coolify 镜像，包括摘要和 ID，同时也验证 Traefik 和 Sentinel 的镜像及健康状态。出现 `VERSION_DRIFT` 时，请对比镜像和标记。出现 `CHECKS_INCOMPLETE` 时，请检查容器健康状态。还有操作未完成时，请先查看[已记录的阶段](updates.md)。安全审计使用 `make audit`。

## 查找容器并查看近期日志

在控制端使用受管管理员清单运行：

```bash
make ops-status
```

输出会概述主机、容器、发布端口和当前资源使用情况。复制需要检查的准确容器名：

```bash
read -r -p 'Container name from ops-status: ' CONTAINER
make ops-logs CONTAINER="$CONTAINER" TAIL=100
```

`TAIL` 接受 1 至 1000 之间的值。日志可能包含应用的敏感信息，分享前请先检查。

## 选择下一项检查

- 连接、清单或主机运行前检查失败：运行 `make doctor`。
- 受管服务似乎运行异常：运行 `make verify`。
- 出现意外的监听或发布端口：运行 `make audit`。
- 容器已被替换，需要查看更早的日志：如果收集当时已启用，请查看 [Grafana 中留存的日志](observability.md)。

如果故障由新版本触发，请先检查对应的 GitHub Actions 运行和 Coolify 部署，再发起下一次操作。
