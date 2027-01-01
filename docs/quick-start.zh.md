# 配置 VPS 和 Coolify

按照本页步骤逐项完成安装。最后，你将得到一台通过检查的服务器，并可通过 HTTPS 登录 Coolify 控制台。如需在终端中按提示操作，请使用[安装向导](setup.md)。三种 amd64 系统 还可使用实验性的[智能体技能](agents.md)。

每一步都注明操作位置。电脑上的命令适用于 Windows PowerShell 和 Linux/WSL，Make 和 Ansible 则在 VPS 上运行。

**自定义命令参数**表单会将 IP 地址、管理员用户名和域名填入可复制的命令。这些值只保留在当前标签页中，关闭标签页即清除，也可使用表单按钮清除。请勿输入密码、密钥或令牌。关闭 JavaScript 后，命令会在终端提示输入所需值。

新面板默认记录 CPU 和内存历史。[检查图表、接入传感器并设置 S3 备份](charts.md)。

## 开始之前

- 一台全新安装 **Ubuntu 26.04 LTS**（推荐）、**Ubuntu 24.04 LTS** 或 **Debian 13** 的 amd64 VPS，至少有 **2 vCPU、2 GiB 内存和 30 GiB 可用磁盘空间**。为后续运行的应用和数据库预留额外空间。
- 可通过 SSH 以 `root` 登录，且可以打开服务商的恢复控制台。在服务商的防火墙中允许入站 TCP **22、80 和 443**。
- 本地电脑可运行 `ssh` 和 `scp`，可以获取 Solo VPS 源码，并可管理域名的 DNS 记录。

| 参数 | 填写内容 |
| --- | --- |
| `SERVER_IP` | VPS 的公网 IPv4 地址 |
| `ADMIN_USER` | 新建的 Linux 管理员用户名，对应 `admin.user` 字段 |
| `COOLIFY_DOMAIN` | Coolify 控制台域名，例如 `coolify.example.com` |

**实测结果。** 三种 amd64 系统均通过安装、重启和新虚拟机恢复测试。另在全新 Debian 13 公网 VPS 上验证了 DNS、HTTPS、重启后登录，并确认重复执行 Coolify 安装阶段没有产生变更。[测量与限制](fit.md)。

安装前在 VPS 上检查 `systemctl --failed`。若有服务失败，保持 SSH 会话开启并在供应商控制台排查。[如何处理 `FAILED_HOST_UNITS`](setup.md#systems-22)。

## 1. 连接到新服务器

**在本地电脑上：**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    ssh "root@$ServerIp"
    ```

=== "Linux"

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    ssh "root@${SERVER_IP}"
    ```

首次连接时，对照服务商控制台核验 SSH 指纹，确认连接，再输入服务商提供的密码。

在已经打开的 VPS SSH 会话中运行以下命令。

## 2. 安装依赖并获取 Solo VPS

**在 VPS 上以 root 身份运行：**

```bash
apt-get update && apt-get install -y --no-install-recommends make git nano ca-certificates
```

第一条命令更新软件包索引，第二条安装获取和配置项目所需的工具。

三种系统均使用 [Solo VPS v2.3.0](https://github.com/smisla-net/solo-vps/releases/tag/v2.3.0)。可以使用 Git 或 ZIP 安装。

=== "Git"

    **在 VPS 上以 root 身份运行：**

    ```bash
    git clone --branch v2.3.0 https://github.com/smisla-net/solo-vps.git solo-vps &&
    cd solo-vps &&
    git rev-parse HEAD
    ```

    将最后一行的全部 40 个字符与[发布说明](https://github.com/smisla-net/solo-vps/releases/tag/v2.3.0)中的提交 SHA 对照。如果不一致，停止操作。检出标签时显示 detached HEAD 属正常情况。

=== "ZIP"

    在本地电脑上将 [v2.3.0 源码归档](https://github.com/smisla-net/solo-vps/archive/refs/tags/v2.3.0.zip)保存为 `solo-vps.zip`。其中包含 `solo-vps-2.3.0` 目录。另一个归档 `solo-vps-setup.zip` 包含智能体技能、许可证文本和源码链接。

    **在 VPS 上以 root 身份运行：**

    ```bash
    apt-get install -y --no-install-recommends unzip &&
    mkdir -m 700 /root/solo-vps-upload
    ```

    仅在成功创建新的私有上传目录后继续。如果目录已存在，请停止并检查其中的内容。只上传一次归档。

    **在本地电脑上，进入归档所在目录：**

    === "Windows PowerShell"

        ```powershell
        $ServerIp = Read-Host 'VPS IPv4 address'
        scp solo-vps.zip "root@${ServerIp}:/root/solo-vps-upload/solo-vps.zip"
        ```

    === "Linux"

        ```bash
        printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
        scp solo-vps.zip "root@${SERVER_IP}:/root/solo-vps-upload/solo-vps.zip"
        ```

    **回到 VPS 上的 root 终端：**

    ```bash
    test ! -e /root/solo-vps && test ! -L /root/solo-vps &&
    test ! -e /root/solo-vps-2.3.0 && test ! -L /root/solo-vps-2.3.0 &&
    unzip -q /root/solo-vps-upload/solo-vps.zip -d /root &&
    mv -T /root/solo-vps-2.3.0 /root/solo-vps &&
    cd /root/solo-vps && ls Makefile scripts ansible &&
    rm -- /root/solo-vps-upload/solo-vps.zip && rmdir /root/solo-vps-upload
    ```

    发生任何错误都应停止。确认当前目录为 `/root/solo-vps`，其中有 `Makefile`、`scripts` 和 `ansible`。

## 3. 准备项目并修改配置

**在 VPS 上，以 root 身份进入 solo-vps 目录：**

```bash
make setup &&
nano ~/.local/share/solo-vps/config/config.yml
```

`make setup` 安装自动化工具并创建配置。在打开的文件中修改 `server` 配置和管理员用户名：

```yaml
server:
  host: YOUR_SERVER_IP
  hostname: solo-vps-01
  timezone: UTC

admin:
  user: YOUR_ADMIN_USER
```

只修改列出的字段，保留文件中的其他设置，包括 `admin` 下的 SSH 密钥字段。

`hostname` 是服务器的简短名称，`timezone` 可以保留为 `UTC`。

按 **Ctrl+O → Enter → Ctrl+X** 保存并退出。

## 4. 发送管理员公钥 {#human-admin-key}

使用这对密钥，可以从本地电脑以配置中的 `admin.user` 登录。私钥留在电脑上。

**在本地电脑上打开一个新终端：**

=== "Windows PowerShell"

    设置常用 `id_ed25519` 密钥的路径：

    ```powershell
    $SshDir = Join-Path $HOME '.ssh'
    $AdminKey = Join-Path $SshDir 'id_ed25519'
    ```

    如果还没有 SSH 密钥，请用下面的命令创建。出现提示时，为个人密钥设置密码短语。

    ```powershell
    New-Item -ItemType Directory -Force -Path $SshDir | Out-Null
    ssh-keygen -t ed25519 -f $AdminKey -C 'Solo VPS admin'
    ```

    如果密钥已存在，直接使用即可。只发送公钥：

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    Get-Content -Raw -LiteralPath "$AdminKey.pub" | ssh "root@$ServerIp" 'cd ~/solo-vps && make human-admin-key-stdin'
    ```

=== "Linux"

    如果还没有 `~/.ssh/id_ed25519`，请先创建。出现提示时，为个人密钥设置密码短语。

    ```bash
    mkdir -p ~/.ssh
    chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C 'Solo VPS admin'
    ```

    如果密钥已存在，直接使用即可。只发送公钥：

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    cat ~/.ssh/id_ed25519.pub | ssh "root@${SERVER_IP}" 'cd ~/solo-vps && make human-admin-key-stdin'
    ```

预期输出包含 `PASS human admin workstation key configuration` 和 `private_key_received: false`。

## 5. 配置服务器

保持 root 终端打开，并确认可以使用服务商的恢复控制台。

**在保留的 VPS 终端中以 root 身份运行：**

```bash
cd ~/solo-vps
make use-bootstrap SSH_USER=root &&
make prepare-access &&
make apply
```

`make use-bootstrap` 选择服务商提供的 SSH 用户。`make prepare-access` 信任这台 VPS 自己的 SSH 主机密钥，并准备在本机运行自动化的密钥。`make apply` 创建管理员，并配置防火墙、自动安全更新和 Docker。命令会同时验证结果。

等待 `PASS Solo VPS host apply`。

## 6. 以管理员身份登录

**在本地电脑上打开另一个终端：**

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

**在 VPS 上的新 SSH 会话中：**

```bash
sudo -n id -u
```

预期输出为 `0`，表示新管理员可免密运行 sudo 命令。保持此会话打开。

## 7. 加固 SSH 并切换为管理员

管理员登录成功且检查返回 `0` 后，即可禁用密码登录和 root 直接登录。服务商的恢复控制台必须保持可用。

**在保留的 VPS 终端中以 root 身份运行：**

```bash
cd ~/solo-vps
SSH_HARDENING_CONFIRM=I_HAVE_VERIFIED_PROVIDER_RECOVERY SSH_HARDENING_ADMIN_LOGIN_CONFIRM=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN make secure
```

等待 `PASS Solo VPS SSH security transition`。命令还会为配置好的管理员准备项目副本。

**在本地电脑上打开一个新终端：**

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

**在 VPS 上的这个新 SSH 会话中：**

```bash
cd ~/solo-vps
```

在此会话中执行剩余的 VPS 命令。

## 8. 配置 DNS 并安装 Coolify

**在域名的 DNS 管理面板中**创建以下记录：

| 类型 | 名称 | 值 |
| --- | --- | --- |
| A | `coolify` | VPS 的 IPv4 地址 |

结果示例为 `coolify.example.com`。使用 Cloudflare 时选择 **DNS only**。仅在 IPv6 已正确配置且可用时添加 AAAA 记录。

请在安装前创建记录，为 DNS 生效留出时间。提前准备注册，[Coolify 启动后只提供十分钟](https://coolify.io/docs/start-with-self-hosted)创建第一个账号。

**在 VPS 上，以管理员身份进入 solo-vps 目录：**

```bash
make platform
```

此命令安装 Coolify，准备本地服务器和代理，并验证初始运行状态。第 10 步配置好控制台和 Sentinel 后，再执行完整检查。

等待 `PASS Solo VPS Coolify bootstrap`，看到通过结果后立即开始注册。

## 9. 在 Coolify 中注册

**在本地电脑上打开一个单独的终端：**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    $AdminUser = Read-Host 'Linux administrator username'
    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 -L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    printf '%s' 'Linux administrator username: '; read -r ADMIN_USER
    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 -L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "${ADMIN_USER}@${SERVER_IP}"
    ```

保持终端打开。SSH 隧道建立后没有命令提示符是正常的。本地端口 18000、6001 和 6002 必须可用。

**在浏览器中：**

1. 打开 [http://127.0.0.1:18000](http://127.0.0.1:18000)。
2. 使用姓名、电子邮件和密码创建第一个管理员账号。
3. 在 **Welcome to Coolify** 页面选择 **Skip Setup**。
4. 打开 **Servers → `server.hostname`**。

Coolify 会创建内置本地服务器，Solo VPS 会使用配置中的 `server.hostname` 作为显示名。如果已设置自定义显示名，会保留现有名称。预期看到 **Server is reachable and validated** 和 **Proxy Running**。使用这个已有的服务器，其 SSH 地址为 `host.docker.internal`。

## 10. 设置控制台域名

**在 Coolify 中：**

1. 点击左侧栏的 **Settings**。
2. 打开 **Configuration → General**。
3. 将 **URL** 设为 `https://coolify.example.com`，并换成自己的域名。
4. 点击 **Save**。
5. 在新标签页打开该 HTTPS 地址并登录。

这里修改的是实例设置。**Servers → `server.hostname` → IP Address/Domain** 是 SSH 连接地址，应保留 `host.docker.internal`。

如果服务器显示 **Proxy changes not applied**，请检查保存的设置，点击 **Restart proxy**。等待 **Proxy Running** 后再继续。通过 HTTPS 登录且最终检查通过后，才关闭隧道。

在 **Coolify → Servers → 你的服务器 → Sentinel → Configuration** 中，确认 **Coolify URL** 与控制台 HTTPS 地址一致。保持 **Debug logging** 关闭。如果 Sentinel 未启用，请点击 **Enable Sentinel**。URL 更改后，点击 **Sync** 应用新设置。如果 Sentinel 已运行，点击 **Restart**。等待 **Sentinel In Sync**。

**在 VPS 上，以管理员身份进入 solo-vps 目录：**

```bash
make verify-coolify
make verify
make audit
```

检查涵盖 操作系统 和 Coolify 的运行状态、固定版本的镜像及 Sentinel 的 HTTPS 端点。通过后，在隧道所在终端按 **Ctrl+C** 关闭隧道。

## 下一步

- 如需自动部署，可以[从 GitHub 部署第一个应用](operations/first-app.md)。要部署一个现成的自托管服务，可在 Coolify 中打开项目并选择 **New Resource**。部署后检查服务地址、运行状态和日志。
- 在存放重要数据前，请[选择所需的备份和监控](operations/after-basic-setup.md)。

## 安装中断时

| 现象 | 检查方法 |
| --- | --- |
| 新的 SSH 登录或 `sudo -n id -u` 失败 | 保持 root 会话打开。检查 `admin.user`，确认 SSH 客户端使用与已上传公钥配对的私钥。检查返回 `0` 后才继续第 7 步。 |
| Coolify 显示 `Setup window closed` | 保持隧道打开，参阅[尚未创建账号的新实例的处理步骤](setup.md#setup-registration-window)。 |
| 无法通过 HTTPS 打开控制台 | 检查 A 记录、服务商的 80/443 端口、代理状态，以及 **Settings → Configuration → General → URL** 的准确值。参阅 [HTTPS 配置与故障排查](operations/coolify-dashboard-domain.md)。 |
| Sentinel 一直未同步 | 检查 **Coolify URL**，确认 VPS 能访问该 HTTPS 地址并信任证书链。用 **Sync** 或 **Restart** 应用配置。 |
