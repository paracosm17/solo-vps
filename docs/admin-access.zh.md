# 配置管理员访问

使用 Solo VPS 创建的管理员账户进行日常维护。这个账户授权两把不同的 SSH 公钥：用于自动化的控制端公钥，以及供你登录的工作站公钥。工作站私钥应保留在工作站上。

## 添加工作站公钥

导入前，先运行 `make setup`，然后在当前配置中填写 `server.host` 和 `admin.user`。运行 `make paths` 可找到配置文件。需要生成工作站密钥时，请参照[快速入门](quick-start.md)中的密钥生成步骤。

如果控制端就在 VPS 上，请在工作站上执行以下命令。按提示输入服务商提供的初始登录名、VPS 地址，以及现有 OpenSSH 公钥文件（扩展名为 `.pub`）的完整路径。

=== "Linux / macOS"

    ```bash
    read -r -p 'Provider login: ' BOOTSTRAP_USER
    read -r -p 'VPS address: ' SERVER_IP
    read -r -p 'Public-key file (full path): ' PUBLIC_KEY
    ssh "${BOOTSTRAP_USER}@${SERVER_IP}" 'cd ~/solo-vps && make human-admin-key-stdin' < "$PUBLIC_KEY"
    ```

=== "Windows PowerShell"

    ```powershell
    $BootstrapUser = Read-Host 'Provider login'
    $ServerIp = Read-Host 'VPS address'
    $PublicKey = Read-Host 'Public-key file (full path)'
    Get-Content -Raw -LiteralPath $PublicKey | ssh "${BootstrapUser}@${ServerIp}" "cd ~/solo-vps && make human-admin-key-stdin"
    ```

如果 Linux 控制端位于另一台机器上，而且公钥文件已经复制过去，请在控制端的代码目录中运行：

```bash
read -r -p 'Public-key file (full path): ' PUBLIC_KEY
make human-admin-key-file HUMAN_SSH_PUBLIC_KEY_FILE="$PUBLIC_KEY"
```

此工具接受一行 OpenSSH 公钥，拒绝私钥，并以原子方式更新当前配置中的 `admin.human_ssh_public_key`。

## 验证新的登录方式

运行 `make apply` 后，配置中的管理员账户拥有主目录和 Bash 登录终端，加入了 `sudo` 组，并通过 `/etc/sudoers.d/` 中经过验证的配置获得免密 sudo 权限。Solo VPS 将该账户的 `.ssh` 目录权限设为 `0700`，将 `authorized_keys` 设为 `0600`。这个阶段会添加两把公钥，并保留原有的访问方式。

保留服务商提供的会话。在工作站上打开一个新终端，使用 `admin.user` 配置的用户名连接。如果 SSH 默认选择了错误的密钥，用 `ssh -i` 指定工作站密钥。

=== "Linux / macOS"

    ```bash
    read -r -p 'Configured administrator: ' ADMIN_USER
    read -r -p 'VPS address: ' SERVER_IP
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

=== "Windows PowerShell"

    ```powershell
    $AdminUser = Read-Host 'Configured administrator'
    $ServerIp = Read-Host 'VPS address'
    ssh "${AdminUser}@${ServerIp}"
    ```

在新的 SSH 会话中运行：

```bash
sudo -n id -u
```

应在不提示输入密码的情况下返回 `0`。另外，确认可以使用服务商控制台或救援模式。两项检查都通过后，再继续[加固 SSH](ssh-hardening.md)。

## 无法登录新账户时

保留当前可用的服务商或救援会话。确认使用的是配置中的管理员用户名，而且私钥与导入的公钥配对。如果导错了公钥，请通过可用的访问方式导入正确的公钥，在当前控制端的代码目录中重新运行 `make apply`，然后再用新会话测试。Solo VPS 写入的 `authorized_keys` 条目可通过项目配置重新应用。如果旧密钥仍在授权列表中且应该撤销，先确认新密钥能正常登录，再移除旧密钥。
