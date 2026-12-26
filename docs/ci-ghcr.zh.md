# GitHub Actions 和 GHCR

本参考介绍 Solo VPS 的交付流程，以及如何将模板用于已有的应用。如果想通过完整示例体验创建 SSH 账号和 Coolify 令牌、首次自动部署等步骤，请参阅[部署第一个应用](operations/first-app.md)。

## 交付流程

| 触发条件 | 结果 |
| --- | --- |
| 拉取请求 | 运行测试、代码检查、迁移预检和镜像试构建 |
| 推送到 `main`，未启用 CD | 运行检查，向 GHCR 发布镜像，并拉取镜像验证 |
| 推送到 `main`，已启用 CD | 完成同样的检查，然后使用 `production` 环境和受限 SSH 隧道进行部署 |

GitHub Actions 构建镜像，Coolify 在 VPS 上拉取并运行镜像。发布的 `name@sha256:digest` 标识镜像的确切内容。部署前，独立的运行器会拉取该镜像并检查 `/healthz`。

应用工作流模板位于 `templates/github-actions/hello-app-ci.yml`。Solo VPS 自己的 `.github/workflows/repository-ci.yml` 用于检查基础设施仓库，采用独立的检查和凭据。

## 在本地电脑上验证示例

在 Solo VPS v1.0.0 的源码目录中，可以选择运行 `make smoke-example-app`。需要本地 Linux Docker Engine、Docker Unix 套接字的访问权限和系统级 Buildx 插件。检查会使用临时 Docker 配置下载公开镜像，构建示例，在环回端口启动两次，检查 HTTP 和正常停止，然后删除测试容器、镜像标签和临时构建器。共享的 BuildKit 镜像可能留在本地缓存中。

验证时应看到两次成功启动和最后的清理消息。出现故障时，用输出中的测试运行名查找遗留资源。检查不会发布镜像或联系 Coolify。

独立的 GitHub 验证任务会按摘要拉取镜像，要求 `/healthz` 返回 HTTP 200，并且响应体必须是 `{"status":"ok"}`。如果应用返回其他内容，请相应调整检查。检查失败会在部署前停止交付，并且任务输出不包含应用日志。

## 将模板用于已有应用

示例生成器会复制完整模板。如果已有应用，可按以下对应关系复制文件：

```text
templates/github-actions/hello-app-ci.yml -> .github/workflows/app.yml
scripts/coolify_deploy_api.py             -> scripts/coolify_deploy_api.py
scripts/check_release_revision.py        -> scripts/check_release_revision.py
tests/test_release_revision.py           -> tests/test_release_revision.py
scripts/validate_coolify_image_handoff.py -> scripts/validate_coolify_image_handoff.py
templates/github-actions/tests/*          -> tests/
```

如尚未存在，请创建空的 `scripts/__init__.py` 和 `tests/__init__.py`。从 `examples/hello-app/` 复制或改写 `requirements-dev.txt`、`ruff.toml` 以及由应用维护的 `migration_preflight.py`。将 `APP_DIR`、测试和构建的路径及命令调整为适合你的应用的值。文件组织见 `templates/github-actions/README.md`。

镜像需要能够反映应用状态的健康检查。启用 CD 前，手动部署固定摘要的镜像，等待 `running:healthy`。发生更新故障时，可以恢复到该镜像。对于私有 GHCR 镜像，请在 Coolify 中配置并验证[拉取镜像的仓库凭据](https://coolify.io/docs/knowledge-base/docker/registry)。

## 部署设置

按照部署指南先[创建密钥并设置 CI 的连接方式](operations/first-app.md#ci-key)，再[配置 GitHub 环境](operations/first-app.md#github-production)。所需设置如下：

| 范围 | 名称 | 值 |
| --- | --- | --- |
| `production` 环境的密钥 | `SOLO_VPS_DEPLOY_SSH_KEY` | CI 专用私钥，无密码短语 |
| `production` 环境的密钥 | `COOLIFY_API_TOKEN` | 一个团队令牌，权限为 `read`、`write`、`deploy` |
| `production` 环境的变量 | `SOLO_VPS_DEPLOY_HOST` | 服务器地址，不含用户名、协议或端口 |
| `production` 环境的变量 | `SOLO_VPS_SSH_KNOWN_HOSTS` | 与该地址对应的一行可信服务器 Ed25519 主机公钥，末尾无换行 |
| `production` 环境的变量 | `SOLO_VPS_DEPLOY_SSH_FINGERPRINT` | CI 密钥指纹，格式为 `SHA256:...` |
| `production` 环境的变量 | `COOLIFY_RESOURCE_UUID` | 应用 UUID |
| 仓库变量 | `SOLO_VPS_DEPLOY_ENABLED` | 首个镜像运行正常、凭据齐全后设为 `true` |

服务器账号 `solo-vps-ci` 只允许向 `127.0.0.1:8000` 进行本地 TCP 转发。该账号没有 shell、sudo 或 Docker 组权限。请通过可信的管理员会话获取服务器公钥。CI 不应信任未经验证的 `ssh-keyscan` 结果。`CI_DEPLOY_*` 参数只影响计划预览。应用配置时，请在 `ci_deploy.ssh_public_key_file` 中设置 CI 公钥的路径。

## 数据库迁移

**Application migration preflight** 在测试之后、镜像发布前运行，只有 `contents: read` 权限。任务不会获得生产、部署或数据库凭据。

应用自行负责迁移。保持预检只读，优先采用向后兼容的扩展与收缩（expand/contract）迁移。执行不可逆的数据变更前，先创建新的备份，并准备和验证恢复方案或后续修复方案。Solo VPS 不会替应用执行通用的数据库迁移。

## 部署失败或版本过时

脚本要求当前应用处于 `running:healthy`，且镜像使用固定摘要，然后才会更改应用。部署任务串行执行。任务会核对代码版本，如果 `main` 上已有更新的提交，就跳过当前部署。

确认新版本部署失败后，脚本尝试恢复并重新部署上一镜像。即使恢复成功，CI 仍标记为失败，结果为 `DEPLOY_FAILED_ROLLBACK_OK`。恢复的是上一容器镜像。数据库和外部服务需要单独恢复。

如果部署状态未知或工作流超时，原部署可能仍在运行。在重试或更改配置前，请先检查 **Coolify → 应用 → Deployments**。结果代码和恢复步骤见[部署恢复指南](operations/deployment-rollback.md)。

## 安全边界

- 拉取请求不获得生产凭据，也不发布或部署镜像。
- 发布到 GHCR 时使用仓库的 `GITHUB_TOKEN`。只有发布任务拥有 `packages: write` 权限。
- 第三方 Action 固定到完整的提交 ID。
- 部署任务使用 `cancel-in-progress: false`，并严格校验 SSH 主机密钥。
- 管理端口 `8000/6001/6002` 保持私有。CI 通过受限隧道访问 8000。
- 使用一个有 `read`、`write`、`deploy` 权限的团队令牌，避免授予 root 权限。令牌按所选期限过期。
- 部署密钥存放在 GitHub，应用运行时密钥存放在 Coolify。SOPS + age 用于基础设施和恢复所需的密钥。

设置分支保护时，请只要求应用工作流实际产生的检查，例如应用测试和拉取请求镜像构建。如果应用仓库未运行 Solo VPS 的 `fast-source` 等检查，请勿要求它们通过。

## 在哪里查看

| 任务 | 位置 |
| --- | --- |
| 查看测试、构建或部署任务 | GitHub → 仓库 → Actions |
| 查找发布的镜像摘要 | Actions 运行摘要或 GHCR 软件包 |
| 查看部署历史和启动错误 | Coolify → 应用 → Deployments |
| 查看应用输出 | Coolify → 应用 → Logs |
| 修改运行时环境变量 | Coolify → 应用 → Environment Variables |

运行时配置见[应用配置与密钥](operations/application-config-and-secrets.md)，常用界面见[日常运维](operations/operator-ui.md)。

## 估算运行器用量

v1.0.0 模板只会取消同一个拉取请求中的过期检查。每次推送属于不同的工作流并发组。独立的 `solo-vps-production` 组会保护正在进行的部署。新的等待部署可以替换较早的等待部署。详见 [GitHub 并发控制](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)。

以一个月内可比的 Linux 任务为样本。将每次运行中所有任务的分钟数相加，包括并行任务。纳入每次拉取请求运行，并计算取消前已消耗的时间。下方示例在浏览器内估算运行器用量。请使用你自己的时间预算，并单独核对[实际账单和存储用量](https://docs.github.com/en/billing/concepts/product-billing/github-actions)。

<div data-solo-planner="ci"></div>

手动计算时，用已完成的运行次数乘以平均分钟数，再加上取消前消耗的时间和 `main` 的所有运行时间。

| 方案 | 采用前需要比较的内容 |
| --- | --- |
| 使用托管运行器，并取消过期的拉取请求检查 | 记录同一拉取请求完整运行和被取消的运行用时。新的推送仍会构建、发布并验证自己的镜像摘要。 |
| 使用带依赖缓存的托管运行器 | 比较冷缓存和热缓存的用时，以及传输和存储成本。根据依赖版本缓存公开下载内容。不要在[缓存](https://docs.github.com/en/actions/concepts/workflows-and-actions/dependency-caching)中存放密钥或部署输入。始终验证发布的镜像摘要。 |
| 使用独立的自托管运行器 | 评估算力、补丁、清理和远程日志。要求隔离的[单任务运行器](https://docs.github.com/en/actions/reference/runners/self-hosted-runners#ephemeral-runners-for-autoscaling)、取消后销毁环境，并将拉取请求与发布隔离。这不属于模板提供的方案。 |

在应用 VPS 之外构建应用镜像。模板使用 GitHub 托管运行器。更换运行器归属需要单独评估架构。

## 复用镜像层

v1.0.0 模板读取名为 `solo-vps-app-main` 的 [GitHub Actions BuildKit 缓存](https://docs.docker.com/build/cache/backends/gha/)。拉取请求可以读取缓存。只有从 `main` 发布的任务会写入最终镜像层，导出超时为两分钟，导出错误不会中止构建。不要将私有构建输入放进镜像层。每次构建仍使用 `pull: true` 解析基础镜像，发布的镜像也必须通过摘要验证。估算节省的用量时，请比较 Actions 中冷缓存和热缓存的耗时及缓存占用。
