# 部署应用并启用 CI/CD

完成[手动安装](../quick-start.md)或[向导安装](../setup.md)后，就能通过 HTTPS 访问 Coolify。接下来创建一个小应用，发布两个版本。手动部署第一个镜像，然后在 GitHub 上合并一次更改，验证第二个版本能否自动部署到 VPS。最后修改一项设置并查看应用日志。

GitHub Actions 检查代码并构建镜像，GHCR 存储镜像，Coolify 部署指定的镜像。在 Coolify 中创建资源时选择 **Docker Image**。

**自定义命令参数**表单会将 IP 地址、管理员用户名和域名填入可复制的命令。参数保存在当前标签页中，直至关闭标签页，也可以通过表单清除。关闭 JavaScript 后，终端会提示输入参数。密码、密钥和令牌请另行保管。

## 开始之前

本地电脑需要安装 Git 和 Python 3.12 或更新版本，并准备完整的 Solo VPS 源码，版本与服务器上安装的一致。如果已有源码，请打开包含 `Makefile` 和 `scripts` 的目录。对于 v1.1.0 的安装，可以用 Git 获取干净的源码副本：

```bash
git clone --branch v1.1.0 https://github.com/paracosm17/solo-vps.git solo-vps
```

如果目标目录已存在，请选择未使用的路径。也可以将已审核的源码归档解压到单独的目录。

准备一个 GitHub 账号，并确认可通过 Git 认证进行推送。示例使用新建的公开仓库和公开镜像。请勿将私有代码或真实凭据放入其中。

| 参数 | 值 |
| --- | --- |
| `SERVER_IP` | 设置服务器时使用的 VPS IPv4 地址 |
| `ADMIN_USER` | 设置服务器时填写的 `admin.user` |
| `APP_DOMAIN` | 示例应用域名，例如 `app.example.com` |
| `GITHUB_OWNER` | GitHub 用户名或组织名，在镜像名中使用小写 |
| `APPLICATION_REPOSITORY_URL` | 从 GitHub 复制的新仓库 URL |

应用名为 `solo-vps-demo`，其目录与 `solo-vps` 并列。此示例无需数据库。

## 1. 创建 GitHub 仓库

**在浏览器中打开 GitHub：**

1. 点击 **+ → New repository**。
2. 将 **Repository name** 设为 `solo-vps-demo`。
3. 选择 **Public**。
4. 保持 README、`.gitignore` 和许可证的初始化选项关闭。
5. 点击 **Create repository**。
6. 根据已配置的 `git push` 认证方式，复制空仓库的 HTTPS 或 SSH URL。

保持标签页打开。使用全新的空仓库，避免旧项目的文件或规则阻止首次推送。

## 2. 在本地电脑上创建应用

**在本地电脑上，进入 solo-vps 目录并打开终端：**

=== "Windows PowerShell"

    ```powershell
    python scripts/create_app.py ../solo-vps-demo
    ```

=== "Linux"

    ```bash
    python3 scripts/create_app.py ../solo-vps-demo
    ```

看到 `Created application:` 及新目录的路径后，再继续。如果目标目录已存在，工具会保留其中的文件。请选择其他未使用的目录名，并在后续步骤中使用新名称。

**在本地电脑的同一个 PowerShell 或 Linux 终端中：**

```bash
cd ../solo-vps-demo
git init -b main
```

Git 提交需要作者姓名和电子邮件。以下命令只会提示输入缺少的值，并将它们保存在新仓库中。

=== "Windows PowerShell"

    ```powershell
    if (-not (git config user.name)) { git config --local user.name (Read-Host 'Git author name') }
    if (-not (git config user.email)) { git config --local user.email (Read-Host 'Git author email') }
    ```

=== "Linux"

    ```bash
    if ! git config user.name >/dev/null; then
      printf '%s' 'Git author name: '; read -r GIT_AUTHOR_NAME
      git config --local user.name "$GIT_AUTHOR_NAME"
    fi
    if ! git config user.email >/dev/null; then
      printf '%s' 'Git author email: '; read -r GIT_AUTHOR_EMAIL
      git config --local user.email "$GIT_AUTHOR_EMAIL"
    fi
    ```

**在同一个终端中：**

```bash
git add .
git commit -m "Create demo application"
```

独立的应用仓库现在包含应用、Dockerfile，以及 `.github/workflows/app.yml` 中的完整工作流。

## 3. 推送应用并等待第一个镜像

**在本地电脑的 solo-vps-demo 目录中：**

=== "Windows PowerShell"

    ```powershell
    $ApplicationRepositoryUrl = Read-Host 'New application repository URL'
    git remote add origin $ApplicationRepositoryUrl
    git push -u origin main
    ```

=== "Linux"

    ```bash
    printf '%s' 'New application repository URL: '; read -r APPLICATION_REPOSITORY_URL
    git remote add origin "$APPLICATION_REPOSITORY_URL"
    git push -u origin main
    ```

如果此前已创建 `origin`，请运行 `git remote -v` 检查。只有在它指向新应用仓库时才继续。

**在 GitHub 中打开 solo-vps-demo → Actions：**

1. 打开第一次提交触发的 **Hello app CI** 运行。
2. 等待 **Application tests**、**Application migration preflight**、**Publish main image** 和 **Verify published image by digest** 全部通过。
3. 从运行摘要中复制 **Published immutable image**。其格式如下：

```text
ghcr.io/<github-owner>/solo-vps-demo@sha256:<64-hex-digest>
```

它标识刚刚构建的确切镜像，请保留以备下步使用。此时 **Build pull request image** 和 **Deploy immutable image to Coolify** 会被跳过。暂时不要创建 `SOLO_VPS_DEPLOY_ENABLED`。

**在 GitHub 上打开仓库所有者的资料页 → Packages：**

1. 打开 `solo-vps-demo`，然后打开 **Package settings**。
2. 在 **Danger Zone → Change visibility** 中选择 **Public**，并确认将此示例软件包公开。

如果软件包已经公开，请保留现状。仓库与软件包的可见性是独立设置。

## 4. 准备应用域名

**在域名的 DNS 管理面板中**创建以下记录：

| 类型 | 名称 | 值 |
| --- | --- | --- |
| A | `app` | VPS 的 IPv4 地址 |

示例域名为 `app.example.com`。使用 Cloudflare 时，请选择 **DNS only**。仅在 IPv6 已正确配置且可用时添加 AAAA 记录。

## 5. 在 Coolify 中创建应用

1. 打开 **Projects**，创建名为 `solo-vps-demo` 的项目。
2. 在项目的 `production` 环境中选择 **New Resource → Docker Image**。选择现有服务器，其名称来自 `server.hostname` 或你在 Coolify 中设置的自定义名称。
3. 在 **Image name** 中输入已发布镜像引用的 `@` 前的部分，例如 `ghcr.io/<github-owner>/solo-vps-demo`。将所有者名替换为实际值并使用小写，然后点击 **Create application**。

在 **应用 → Configuration → General** 中设置：

| 字段 | 值 |
| --- | --- |
| **Name** | `solo-vps-demo` |
| **Image** | 已发布的镜像引用中 `@` 前的部分 |
| **Tag** | 镜像引用中的 `sha256:…` 部分，将冒号改成连字符，格式为 `sha256-…` |
| **Container → Custom Docker options** | 留空 |

`sha256-` 后要填入摘要的全部 64 个字符。部分版本使用 **Docker Image** 和 **Docker Image Tag or Hash** 作为镜像字段名称。点击 **Save**。

在 **General → Internal access** 中选择 **Edit networking**。如果端口设置已在 **General** 页面显示，直接使用这些字段即可。将 **Ports exposes** 设为 `8080`，**Port mappings** 留空，然后点击 **Save**。Coolify 的代理会将 HTTPS 请求转发到容器内的 8080 端口。

在应用设置中打开 **Domains → Add domain**。选择 **Protocol → https**，在 **Domain** 中输入域名，例如 `app.example.com`，点击 **Save**。如果实际版本在 **General** 中显示 **Domains** 字段，请在该字段中输入完整的 URL `https://app.example.com` 并保存。

保持 Coolify 的额外 **Health Check** 关闭。镜像已通过 Dockerfile 配置了 `/healthz` 检查。

## 6. 部署第一个镜像

**在 Coolify 的应用页面：**

1. 点击 **Deploy**。
2. 打开 **Deployments** 和当前部署的日志。
3. 等待部署成功并显示 **Running / Healthy**。

**在浏览器中**访问你的域名：

- `https://app.example.com/` 返回 JSON，其中有 `version: "1"` 和 `message: "Hello from Solo VPS"`。
- `https://app.example.com/healthz` 返回 `{"status":"ok"}`。

在 Coolify 中打开应用的 **Logs**，应该能看到这些 HTTP 请求。

第一次部署成功后再继续。CI 需要有一个正在正常运行的应用来更新。

## 7. 为 CI 创建专用 SSH 密钥 {#ci-key}

**在本地电脑上打开一个新终端：**

GitHub Actions 将使用此密钥。个人管理员密钥无需交给 CI。如果已创建 CI 密钥，请跳过 `ssh-keygen` 并使用现有密钥，切勿确认覆盖。

=== "Windows PowerShell"

    ```powershell
    $SshDir = Join-Path $HOME '.ssh'
    $CiKey = Join-Path $SshDir 'solo-vps-demo-ci'
    New-Item -ItemType Directory -Force -Path $SshDir | Out-Null
    ssh-keygen -t ed25519 -f $CiKey -C 'solo-vps-demo CI'
    ```

    密码短语出现两次提示时，均按 **Enter** 留空，以便 CI 无需交互即可使用密钥。

    只将公钥传到 VPS：

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    $AdminUser = Read-Host 'Linux administrator username'
    scp "$CiKey.pub" "${AdminUser}@${ServerIp}:/home/${AdminUser}/.ssh/solo-vps-demo-ci.pub"
    ```

=== "Linux"

    ```bash
    mkdir -p ~/.ssh
    chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -f ~/.ssh/solo-vps-demo-ci -C 'solo-vps-demo CI'
    ```

    密码短语出现两次提示时，均按 **Enter** 留空，以便 CI 无需交互即可使用密钥。

    只将公钥传到 VPS：

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    printf '%s' 'Linux administrator username: '; read -r ADMIN_USER
    scp ~/.ssh/solo-vps-demo-ci.pub "${ADMIN_USER}@${SERVER_IP}:/home/${ADMIN_USER}/.ssh/solo-vps-demo-ci.pub"
    ```

不带 `.pub` 后缀的私钥文件留在本地电脑上。

## 8. 在 VPS 上创建受限的 CI 用户

**从本地电脑连接 VPS：**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    $AdminUser = Read-Host 'Linux administrator username'
    ssh "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    printf '%s' 'Linux administrator username: '; read -r ADMIN_USER
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

**在 VPS 的这个 SSH 会话中，以管理员身份运行：**

```bash
cd ~/solo-vps
nano ~/.local/share/solo-vps/config/config.yml
```

在文件末尾加入下面的设置，`ci_deploy` 前不要缩进：

```yaml
ci_deploy:
  ssh_public_key_file: ~/.ssh/solo-vps-demo-ci.pub
```

如果该部分已存在，修改其中的字段即可，避免添加重复项。以 `#` 开头的示例是注释。保留文件的其他内容。在 nano 中按 **Ctrl+O → Enter → Ctrl+X** 保存并退出。

**在 VPS 上，以管理员身份留在同一目录：**

```bash
printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
make plan-ci-deploy-transport CI_DEPLOY_SERVER_HOST="$SERVER_IP" CI_DEPLOY_PUBLIC_KEY_FILE="$HOME/.ssh/solo-vps-demo-ci.pub"
```

确认计划中显示正确的 `server_host`、用户 `solo-vps-ci` 和 API 地址 `127.0.0.1:8000`，然后应用计划：

```bash
CI_DEPLOY_TRANSPORT_CONFIRM=I_HAVE_REVIEWED_THE_RESTRICTED_CI_SSH_TRANSPORT make ci-deploy-transport
```

预期看到 `failed=0`、`unreachable=0`，以及 CI 账号仅能转发到 `127.0.0.1:8000` 的确认信息。命令会验证这些限制。

新用户 `solo-vps-ci` 无权使用 shell、sudo 或 Docker，只允许 CI 通过 SSH 隧道访问 Coolify API。平时仍使用已配置的管理员账号登录。

## 9. 准备两个填入 GitHub 的公开值

**在 VPS 上保持打开的可信 SSH 管理员会话中：**

为第 11 步取得以下两个值。保留终端输出，或将它们连同名称记下，稍后按相同顺序填入 GitHub。

**第一个值 `SOLO_VPS_DEPLOY_SSH_FINGERPRINT`，即 CI 密钥指纹：**

```bash
ssh-keygen -lf ~/.ssh/solo-vps-demo-ci.pub -E sha256 | awk '{print $2}'
```

命令只输出可直接使用的 `SHA256:...`。请**完整复制，包括 `SHA256:` 前缀**。只复制冒号之后的内容无法通过检查。完整的 `ssh-keygen` 输出中单独列出的 `256` 是密钥长度，此命令已将它去掉。

**第二个值 `SOLO_VPS_SSH_KNOWN_HOSTS`，即服务器自己的主机公钥行：**

**在 VPS 上的可信 SSH 会话中运行，避免在本地电脑的 WSL 中运行：**

```bash
printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
awk -v host="$SERVER_IP" '{print host " " $1 " " $2}' /etc/ssh/ssh_host_ed25519_key.pub
```

复制 `IP ssh-ed25519 ...` 的完整单行，作为 `SOLO_VPS_SSH_KNOWN_HOSTS`，末尾不要添加换行。IP 必须与 `SOLO_VPS_DEPLOY_HOST` 一致。

第一个值用于检查 CI 连接时使用的密钥，第二个值让 CI 确认服务器的身份。两个值都是公开的，无需获取服务器的私钥。

## 10. 创建 Coolify API 令牌

**以团队所有者或管理员身份登录 Coolify：**

1. 在 **Settings → Configuration → Advanced** 的 **API and MCP** 中，将 **API access** 设为 **Enabled**。
2. 在应用所属的团队中打开 **Keys & Tokens → API Tokens**，点击 **New token**。
3. 在 **Description** 中填写 `solo-vps-demo CI`，在 **Expires in** 中选择 **30 days**。
4. 打开 **Selected permissions**。如果选中了 **Root**，先取消选择。选中 **Read**、**Write** 和 **Deploy**，其余权限保持未选中。本示例在 **Resources** 中选择 **All resources in the team**。令牌的访问权限范围是该 Coolify 团队。
5. 点击 **Create token**。Coolify 只显示一次令牌值。将该值以 `COOLIFY_API_TOKEN` 为名存入密码管理器。

在应用页面复制 URL 中 `/application/` 之后、下一个 `/` 或 `?` 之前的部分。它是应用的 UUID，用于 `COOLIFY_RESOURCE_UUID`。项目和服务器的 ID 位于 URL 的其他部分。

## 11. 填写 GitHub 的 production 环境 {#github-production}

**在 GitHub 的 solo-vps-demo 仓库中：**

1. 打开 **Settings → Environments**。
2. 点击 **New environment**，输入 `production`，再点击 **Configure environment**。如果该环境已存在，直接打开。
3. 在 **Environment secrets → Add Secret** 中添加以下两个密钥：

| 名称 | 密钥值 |
| --- | --- |
| `SOLO_VPS_DEPLOY_SSH_KEY` | 整个 CI 私钥，包括 `BEGIN OPENSSH PRIVATE KEY` 和 `END OPENSSH PRIVATE KEY` 两行 |
| `COOLIFY_API_TOKEN` | 同时具有 `read`、`write`、`deploy` 权限的令牌 |

要复制 **CI 私钥**，请**在本地电脑上**运行：

如果密钥之前创建在其他目录，请使用实际路径。PowerShell 中修改 `$CiKey`，Linux 中修改传给 `cat` 的路径。无需重新生成。

=== "Windows PowerShell"

    ```powershell
    $CiKey = Join-Path (Join-Path $HOME '.ssh') 'solo-vps-demo-ci'
    Get-Content -Raw -LiteralPath $CiKey | Set-Clipboard
    ```

    将剪贴板内容粘贴到 `SOLO_VPS_DEPLOY_SSH_KEY` 并保存。

=== "Linux"

    ```bash
    cat ~/.ssh/solo-vps-demo-ci
    ```

    将完整输出复制到 `SOLO_VPS_DEPLOY_SSH_KEY` 并保存。这是私钥，切勿将输出发送到对话或存入仓库。

**在 GitHub 的同一个 production 环境页面**，进入 **Environment variables → Add Variable**，创建：

| 名称 | 值 |
| --- | --- |
| `SOLO_VPS_DEPLOY_HOST` | 仅限 `SERVER_IP` 的值，不含用户名、协议或端口 |
| `SOLO_VPS_DEPLOY_SSH_FINGERPRINT` | 第 9 步的第一个值，即完整的 CI 密钥指纹，**包括 `SHA256:`** |
| `SOLO_VPS_SSH_KNOWN_HOSTS` | 第 9 步的第二个值，即完整的 `IP ssh-ed25519 ...` 一行 |
| `COOLIFY_RESOURCE_UUID` | 第 10 步获取的应用 UUID |

`production` 现在应有**两个密钥和四个变量**。

## 12. 启用自动部署

**在 GitHub 的 solo-vps-demo 仓库中：**

1. 打开 **Settings → Secrets and variables → Actions → Variables**。
2. 点击 **New repository variable**。
3. 将 **Name** 设为 `SOLO_VPS_DEPLOY_ENABLED`，**Value** 设为 `true`。
4. 点击 **Add variable**。

这个变量应设在**仓库级别**，用来启用部署任务。`production` 环境的变量不包括这一项。保存变量不会立即触发部署，接下来会用一次应用更改来验证。

## 13. 通过拉取请求发布第二个版本

**在本地电脑上，进入 solo-vps-demo 目录：**

```bash
git switch -c demo-version-2
```

用编辑器打开 `app.py`，只修改这一行：

```python
APP_VERSION: Final = "1"
```

改成：

```python
APP_VERSION: Final = "2"
```

保存文件。**在本地电脑的同一终端中运行：**

```bash
git add app.py
git commit -m "Show application version 2"
git push -u origin demo-version-2
```

**在 GitHub 上：**

1. 打开 **Pull requests → New pull request**。
2. 将目标分支设为 `main`，比较分支设为 `demo-version-2`，然后点击 **Create pull request**。
3. 等待测试、迁移预检和 **Build pull request image** 通过。处于拉取请求阶段的更改不会发布或部署应用。
4. 点击 **Merge pull request → Confirm merge**。
5. 打开 **Actions**，找到 `main` 上新提交的运行。
6. 等待镜像发布、摘要验证及 **Deploy immutable image to Coolify** 成功。如果环境要求审批，先批准等待中的部署。

**在浏览器中**刷新 `https://app.example.com/`，现在应该看到 `version: "2"`。**Coolify → 应用 → Deployments** 中会显示一条新部署记录。

至此 CI/CD 正常运行，GitHub 上的更改通过检查后自动部署到 VPS。该应用的 CI 部署任务运行期间，请勿手动点击 **Deploy**。

## 14. 修改环境变量

**在 Coolify → 应用 → Environment Variables 中：**

1. 点击 **Add**。如果 Coolify 显示环境选择器，选择 **Production**。
2. 将 **Name** 设为 `APP_MESSAGE`，**Value** 设为 `Hello from Coolify`。
3. 在 **Runtime** 下选择 **Available in the container**，在 **Build time** 下选择 **Not available during build**。
4. 点击 **Add variable**。
5. 等待 CI 部署结束，在 Coolify 中点击 **Redeploy** 并等待应用启动。

刷新 `https://app.example.com/`。版本仍为 `2`，消息变为 `Hello from Coolify`。无需重新构建镜像或修改 Git 仓库。

真正的应用密码和 API 令牌也可以在这里添加，并仅供运行时使用。示例应用会有意返回 `APP_MESSAGE` 的值，不要用它存放密钥。密钥不应出现在 HTTP 响应、日志、`app.py` 或 Dockerfile 中，也不应提交到 Git。

GitHub 保管两个**部署密钥**，Coolify 保管**运行中的应用**使用的变量和密钥。

## 15. 查找日志和部署结果

**在浏览器中**再次访问应用的 `/` 和 `/healthz`。

在 **Coolify → 应用 → Logs** 中，找到最近的 `GET /` 和 `GET /healthz` 记录，状态应为 `200`。这里显示的是运行中的应用输出。

| 现象 | 查看位置 |
| --- | --- |
| 测试、构建或自动部署失败 | GitHub → 仓库 → Actions → 运行记录 → 失败任务 |
| 容器未启动 | Coolify → 应用 → Deployments → 最近一次部署 |
| 正在运行的应用报错 | Coolify → 应用 → Logs |
| 需要修改环境变量或密钥 | Coolify → 应用 → Environment Variables |

## 确认结果

现在，应用的 HTTPS 地址会返回版本 `2` 和消息 `Hello from Coolify`。GitHub Actions 显示合并后的发布已成功，而 Coolify 显示部署记录和应用的 HTTP 请求日志。

- [将 CI/CD 模板用于自己的应用](../ci-ghcr.md)
- [配置应用变量和密钥](application-config-and-secrets.md)
- [查找日常使用的操作界面](operator-ui.md)
- [设置故障通知](external-uptime.md)、[异地备份](../backups-restic.md)、[PostgreSQL 备份和恢复](../database-backups.md)或[日志保留](observability.md)

## 某一步未完成时

如果 Actions 在连接 VPS 前报告 `SOLO_VPS_DEPLOY_SSH_FINGERPRINT` 错误，请打开 **Settings → Environments → production → Environment variables**。粘贴第 9 步的完整 CI 密钥指纹，包括 `SHA256:`。在当前 `main` 的运行中点击 **Re-run jobs → Re-run failed jobs**。如果 `main` 已有更新的提交，请使用新提交对应的运行。版本检查会跳过旧提交的部署。

| 现象 | 检查方法 |
| --- | --- |
| 创建工具提示目录已存在 | 先选择未使用的目录名，再重新创建应用。 |
| 首次推送被拒绝 | 确认 URL 指向新的空仓库，并检查 Git 认证和仓库规则。 |
| Coolify 无法拉取镜像 | 需要将 GHCR 软件包设为 Public。检查资源创建后的 **Image** 和 **Tag**。 |
| 无法打开应用域名 | 检查 A 记录、是否有错误的 AAAA 记录、服务商的 80/443 端口、**Proxy Running** 状态和部署日志。 |
| 合并后跳过 Deploy 任务 | `SOLO_VPS_DEPLOY_ENABLED=true` 应放在仓库变量中。请查看 `main` 的运行，而非拉取请求的运行。 |
| CI 的 SSH 检查失败 | 密钥应包含 CI 私钥，指纹应与该密钥对应，known_hosts 应标识同一 IP 地址的服务器。 |
| API 返回 401/403 | 检查 API 访问是否启用、令牌是否过期，以及 `COOLIFY_API_TOKEN` 的 `read`、`write`、`deploy` 权限。 |
| CI 超时或报告未知状态 | 先检查 Coolify 的 Deployments，原部署可能仍在运行。下一步见[回滚指南](deployment-rollback.md)。 |

更多细节见 [Coolify Docker Image 部署](https://coolify.io/docs/applications/)、[Coolify API 令牌](https://coolify.io/docs/api-reference/authorization)和 [GitHub 环境](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments)。
