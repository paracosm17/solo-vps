# 配置应用变量和密钥

在 **Coolify → 应用 → Environment Variables** 中设置运行中的容器所需的值，例如 `DATABASE_URL` 或 API 令牌。如果表单提供环境选择器，请为运行中的应用选择 **Production**。

## 应用运行时设置

1. 点击 **Add** 或打开现有变量，填写 **Name** 和 **Value**。
2. 在 **Runtime** 下选择 **Available in the container**。在 **Build time** 下选择 **Not available during build**。
3. 点击 **Add variable** 或 **Save**。等待正在进行的 CI 部署完成，再点击 **Redeploy**。
4. 应用启动后，测试依赖该变量的功能，或检查应用日志是否报错。避免在日志和 HTTP 响应中输出变量值。

如果值中含有需要原样传递的 `$`，请选择 **Interpolation → Literal (keep $ characters as-is)**。如果值跨多行，请选择 **Value type → Multiline**。

## 用一个变量存放 JSON 文档

如果应用需要 JSON，可创建 `APP_CONFIG_JSON` 变量，将 **Value type** 设为 **Multiline**。粘贴有效的 JSON，让应用在启动时读取并解析它。例如：

```json
{
  "notifications": {
    "channel": "operations",
    "enabled": true
  }
}
```

需要独立轮换或覆盖的值应分别设置。例如，数据库连接地址和 SMTP 密码通常在不同时间更新。

## 保护敏感值

只有获得 Coolify 应用相应权限的用户才能修改其变量。如果需要保留替换权限，同时禁止从界面或 API 复制已保存的值，请使用 **Lock**。在密码管理器中保留原值，以便恢复或轮换。

多个资源确实需要同一个值时，可以使用 **Shared variables**。将作用范围设为需要该值的资源。仅供一个应用使用的密钥可以保留在该应用内。

如果软件需要读取文件，可以配置应用或启动脚本在运行时读取变量并生成文件，将访问权限限制为应用用户。

## 在哪里设置变量

| 使用方 | 设置位置 |
| --- | --- |
| VPS 上运行的应用 | Coolify → 应用 → Environment Variables |
| GitHub 的发布和部署任务 | 对应范围的 GitHub Actions 密钥，例如 `production` 环境 |
| 在 GitHub Actions 中运行的构建 | 构建工作流。私有依赖通过 BuildKit 传入 **Docker Build Secrets** |
| 加密异地备份或日志转发的主机自动化 | [SOPS + age](../secrets-sops-age.md) |

在 Coolify 中构建时，**Build time** 控制 **Build Variable** 设置。如果构建支持 BuildKit，可通过密钥挂载传入敏感值。普通构建参数可能将值留在元数据、日志或镜像层中。推荐的预构建 **Docker Image** 流程由 GitHub 构建镜像。要修改已写入镜像的值，需要重新构建并部署。

SOPS + age 让运维人员自行管理加密的基础设施配置文件。它与 Vault 的功能不同。

完整选项见 [Coolify 环境变量参考](https://coolify.io/docs/applications/configuration/environment-variables)和[共享变量的作用范围](https://coolify.io/docs/core/team/shared-variables)。
