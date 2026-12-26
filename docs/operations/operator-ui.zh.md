# 发布、配置和排查应用

完成 [GitHub 自动部署设置](first-app.md)后，日常发布从应用仓库开始。用 GitHub Actions 跟踪构建和部署，再到 Coolify 检查正在运行的应用。

## 从修改代码到版本上线

<div class="solo-delivery-flow" role="list" aria-label="发布应用的六个阶段">
  <div role="listitem"><span>1</span><div><strong>本地电脑 · 修改代码</strong><p>创建分支，提交更改并推送分支。</p></div></div>
  <div role="listitem"><span>2</span><div><strong>GitHub · 创建拉取请求</strong><p>Actions 运行测试、迁移预检和镜像试构建。</p></div></div>
  <div role="listitem"><span>3</span><div><strong>GitHub · 合并到 main</strong><p>检查通过后合并代码，开始发布。</p></div></div>
  <div role="listitem"><span>4</span><div><strong>Actions → GHCR · 发布镜像</strong><p>GitHub Actions 构建并发布镜像，然后按准确的摘要拉取镜像并验证。</p></div></div>
  <div role="listitem"><span>5</span><div><strong>Coolify · 部署镜像</strong><p>CI 将镜像摘要传给 Coolify，Coolify 拉取镜像并在 VPS 上启动容器。</p></div></div>
  <div role="listitem"><span>6</span><div><strong>浏览器 · 检查结果</strong><p>Deploy 完成后，打开应用并测试修改过的功能。</p></div></div>
</div>

镜像**摘要（digest）**标识确切的镜像内容。Coolify 使用经 CI 验证的摘要进行部署。设置 `SOLO_VPS_DEPLOY_ENABLED=true` 后，直接推送到 `main` 也可以触发部署。

## 发布一次变更

在本地电脑的应用仓库中，先保存未提交的更改，再切换分支：

```bash
git switch main
git pull --ff-only
git switch -c change-homepage
```

为每次变更选择新的分支名。修改文件并运行测试。如果只修改了示例中的 `app.py`，可这样提交和推送：

```bash
git add app.py
git commit -m "Update homepage"
git push -u origin change-homepage
```

在 GitHub 上打开 **Pull requests → New pull request**，将 `main` 设为目标分支，将你的分支设为比较分支。等待检查。如果某项检查失败，打开失败的任务，将修复推送到同一分支。合并后打开 **Actions**，选择 `main` 上新提交对应的运行，等待 **Deploy immutable image to Coolify** 完成。最后访问应用的公开 URL。

## 更改运行时设置

在 **Coolify → 应用 → Environment Variables** 中填写 **Name** 和 **Value**。选择 **Runtime → Available in the container** 和 **Build time → Not available during build**。保存后，等待正在进行的 CI 部署完成，再点击 **Redeploy**。启动成功后，测试读取该值的功能。

在示例中，`APP_MESSAGE` 会改变响应的 `message` 字段。如果值在构建时写入了前端资源或其他镜像文件，请修改构建工作流并发布新镜像。敏感值和多行设置见[变量和密钥](application-config-and-secrets.md)。

运行中的应用需要的数据库密码和令牌应放在 Coolify。部署凭据应放在 **GitHub → Settings → Environments → production → Environment secrets**。

## 查找所需的日志

| 想检查什么 | 去哪里查看 |
| --- | --- |
| 测试、镜像构建或部署任务 | GitHub → Actions → 运行记录 → 任务 |
| 容器为何没有启动 | Coolify → 应用 → Deployments → 部署日志 |
| 应用当前的请求或错误 | Coolify → 应用 → Logs |
| 在启用日志采集后发生的早期故障 | Grafana → Drilldown → Logs |

处理之后才收到的故障报告时，记录受影响的操作、发生时间和时区。如果有请求 ID，也一并记录。在 Grafana 中选择应用，设置覆盖报告时间的绝对时间范围。用请求 ID 或错误文本搜索，并查看附近的日志。将时间戳与 **Coolify → Deployments** 对照，找出当时运行的版本。分享摘录前，请移除个人信息和凭据。设置采集和保留期见[应用日志历史](observability.md)。

## 处理发布失败

| 现象 | 处理方式 |
| --- | --- |
| 拉取请求的检查失败 | 阅读第一个失败任务，修复后推送到同一分支。 |
| `main` 的镜像已发布，但 Deploy 在连接前停止 | 修正 GitHub 变量、SSH 或 API 访问错误，再重新运行当前 `main` 上失败的任务。 |
| 新容器无法启动或变为不健康 | 检查 Deployments 的日志和 Actions 中的回滚结果。等待正在执行的操作结束，再发起下一次部署。 |
| CI 报告超时或连接中断 | 先检查 Coolify。原部署可能仍在运行。 |
| 部署成功，但功能出现故障 | 测试受影响的路径并检查请求日志。通过正常流程撤销变更或发布修复。 |
| 更改环境变量后应用出错 | 恢复上一值，点击 **Redeploy**，然后测试受影响的功能。 |

如果 Actions 报告 `DEPLOY_FAILED_ROLLBACK_OK`，上一镜像已恢复健康。检查应用的公开地址并调查发布失败的原因。如果报告 `DEPLOY_FAILED_ROLLBACK_FAILED` 或结果未知，请按[部署恢复指南](deployment-rollback.md)处理。恢复镜像会保留恢复当时的数据库结构和数据。

## 处理应用不可访问的问题

1. 从另一网络访问应用域名，记录故障开始的时间。
2. 如果 Coolify 可访问，请检查应用状态、**Deployments** 和 **Logs**，并将故障时间与最近的发布或环境变量更改时间对照。
3. 如果 Coolify 也无法访问，请在服务商面板中检查 VPS 状态。如果 SSH 不可用，请使用服务商提供的控制台，继续[服务器诊断](status-and-logs.md)。
4. 恢复后检查应用的公开 URL。如果已配置外部监控，请确认是否收到恢复通知。

备份和监控见[基本设置之后](after-basic-setup.md)。计划重启或更改版本前，参阅[故障与维护流程](incidents-and-maintenance.md)及[升级指南](../upgrades.md)。
