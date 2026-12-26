# 从应用部署失败中恢复

如果 GitHub Actions 在部署时失败，请打开失败的 **Deploy immutable image to Coolify** 任务，并在 **Coolify → 应用 → Deployments** 中查看最近一次部署和应用状态，再决定下一步。操作可能仍在 VPS 上运行。

## 查看 GitHub Actions 的结果

| 结果 | 处理方式 |
| --- | --- |
| `DEPLOY_NOT_STARTED` | Coolify 拒绝了更新。阅读错误信息，确认上一版本仍在处理请求，再重试。 |
| `DEPLOY_FAILED_ROLLBACK_OK` | 新版本部署失败，脚本已恢复上一镜像并确认应用健康。检查应用的公开 URL，查明新版本失败的原因后再发布修复。GitHub 任务仍标记为失败。 |
| `DEPLOY_FAILED_ROLLBACK_FAILED` | 新版本部署和自动恢复都失败了。查看 Deployments 和应用日志。等待所有操作结束，再按下文恢复上一镜像。 |
| `DEPLOY_STATE_UNKNOWN` 或超时后没有结果 | 原请求可能仍在执行。先查看部署历史，确认正在运行的版本，再进行更改。此结果不会触发自动回滚。 |

脚本要求当前应用处于 `running:healthy`，然后才会记录上一镜像的不可变摘要并更新镜像。像 `latest` 这样的可变标签无法作为恢复点。Coolify 中配置的摘要表示预期状态。请通过部署结果和应用本身确认实际运行的镜像。

## 恢复已验证的镜像

1. 等待 Coolify 的部署和 GitHub 任务全部结束。恢复期间暂停可能与其冲突的 CI 部署。
2. 在 Actions 的错误输出中查找 `previous_image_ref`。其格式为 `name@sha256:…`。使用其中完整的摘要。
3. 在 **Coolify → 应用 → Configuration → General** 中，将 **Image** 设为 `@` 前的部分，将 **Tag** 设为 `sha256-…`，也就是把摘要前的冒号改为连字符。保存后点击 **Deploy**，在 **Deployments** 中查看结果。
4. 确认状态为 **Running / Healthy**，测试公开 URL 和受影响的功能。如果应用提供版本端点，也请检查版本。

如需通过 API 恢复，脚本会输出使用相同上一镜像的 `recovery_command`。检查命令后，在 VPS 上的 Solo VPS 工作目录中执行，并通过环境变量提供短期有效的 `COOLIFY_API_TOKEN`。命令访问的本地 API 地址为 `127.0.0.1:8000`。不要在命令行参数中传入令牌，也不要将端口 8000 向外开放。

如果故障也影响了 Coolify 或 VPS 本身，请在 VPS 上的 Solo VPS 目录中运行 `make verify-coolify` 和 `make audit`。

## 发布前规划数据库变更

镜像回滚改变正在运行的应用镜像。回滚数据库、恢复应用数据，以及补偿外部服务或队列中的操作，都需要各自的处理流程。

使用向后兼容的**扩展与收缩（expand/contract）**迁移，让上一镜像仍可运行。对于不可逆的变更，请在部署前准备并验证恢复数据库或发布后续修复的方案。应用自行负责迁移。**Application migration preflight** 任务执行只读检查，不使用生产凭据。

另见 [CI/CD 参考](../ci-ghcr.md)和 [PostgreSQL 备份与恢复](../database-backups.md)。
