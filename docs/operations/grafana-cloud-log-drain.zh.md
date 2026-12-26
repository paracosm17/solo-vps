# 已弃用的 Coolify 原生 Grafana Cloud 日志转发

此历史操作指南用于识别并移除已有的 **Custom FluentBit** 配置。新配置请参照[在 Grafana 中留存应用日志](observability.md)，使用当前维护的方案。仍可通过 Coolify 的常规 **Logs** 页面查看应用的实时输出。

## 确认旧配置

旧方案会把容器日志发送到 `127.0.0.1:24224` 上的本地 Fluent Bit 接收端，再转发到 Grafana Cloud Loki。Grafana 中的记录以 `COOLIFY_APP_NAME` 为依据设置 `service_name` 标签。

在 Coolify 中，检查本机服务器的 **Configuration > Log Drains**，确认是否启用了 **Advanced / Custom FluentBit**。同时查看相关应用的 **Drain Logs** 设置。在移除日志转发前，记录哪些应用启用了该功能。

## 移除日志收集器

1. 在使用过旧方案的常规 Coolify 安装中，为每个启用过转发的应用关闭 **Drain Logs**。
2. 在服务器的 **Configuration > Log Drains** 中关闭 Custom FluentBit 转发并保存配置。
3. 在当前控制端的代码目录中，确认 Coolify 已停止旧收集器：

```bash
make verify-observability-log-drain-disabled
```

如果检查仍发现接收端或收集器，请查看服务器的日志转发配置和 Coolify 服务状态。排查期间，保持监听端口私有。

## 移除前检查当前实例

在控制端运行 `make verify-observability-log-drain` 检查 Coolify 配置。如果未发现回环地址上的接收端，运行 `make diagnose-observability-log-drain`。检查是否能向 Grafana 投递时，可以运行 `make test-observability-loki`，向配置的 Loki 地址发送一条测试记录。这会写入 Grafana，用于验证接收地址和凭据。

旧版 Windows 工具 `.\scripts\windows\copy-observability-log-drain.ps1` 会把配置连同令牌一起放入剪贴板。如果需要在临时环境中复现，仅将其粘贴到 Coolify 的目标字段，然后清空剪贴板。

清理后，配置[仍在维护的 Grafana Alloy 收集器](observability.md)，并在 Grafana 中查找一条新的应用日志。如果同一个策略令牌仍被其他收集器使用，请根据它们的使用情况另行处理令牌撤销。
