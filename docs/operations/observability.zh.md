# 3. 在 Grafana 中留存应用日志

完成本章后，你可以按时间和文本查找应用日志，包括旧容器被新部署替换之前写入的记录。

请先完成 [VPS 设置](../quick-start.md)和[应用交付](first-app.md)。在 Coolify 的 **Logs** 中查看正在运行的应用，本章为它补充可搜索的历史记录。

<div class="solo-delivery-flow" role="list" aria-label="应用日志如何到达浏览器">
  <div role="listitem"><span>1</span><div><strong>应用 · VPS</strong><p>应用将请求和错误写入容器日志。</p></div></div>
  <div role="listitem"><span>2</span><div><strong>Grafana Alloy · VPS</strong><p>收集器读取记录，并通过 HTTPS 发送。</p></div></div>
  <div role="listitem"><span>3</span><div><strong>Grafana Cloud · 浏览器</strong><p>Loki 存储记录，可在 Grafana 中搜索和下载。</p></div></div>
</div>

这个方案只需要一台 VPS。它会收集本机上由 Coolify 管理的应用和服务容器的标准输出与标准错误（stdout/stderr）。主机指标、GitHub Actions 构建日志和独立数据库日志不在收集范围内。

启用前，请确认应用日志适合发送到 Grafana Cloud。收集器不会自动去除密码、令牌或个人信息，首次启动时也可能发送容器中已有的日志。

## 开始之前

需要已运行的示例应用、配置中的 `admin.user` 的 SSH 访问权限，以及工作站和 VPS 上的**同一个 Solo VPS 代码版本**。从本章开始，部分 Solo VPS 辅助脚本直接在工作站上运行。

如果工作站上已有 Solo VPS 目录，请直接使用；否则请准备与服务器一致的源代码：

- **Git：**克隆 `<repository-url>`，进入 `solo-vps`，然后检出第 1 章使用的同一个 `<reviewed-revision>`。
- **ZIP：**在工作站解压同一个 Solo VPS ZIP 文件，并在解压目录中打开终端。

工作站需要联网下载加密工具，VPS 需要通过 HTTPS 下载 Alloy 并发送日志。使用基础章节中的 `SERVER_IP`、`ADMIN_USER` 和应用域名。VPS 上的源代码目录仍为 `~/solo-vps`。

步骤 3 和 4 按照工作站的操作系统选择命令。标记为 **VPS** 的命令在 SSH 会话中运行。

## 1. 创建 Grafana Cloud 账户和堆栈

在浏览器中：

1. 打开 [Grafana Cloud](https://grafana.com/products/cloud/)，选择 **Create free account**。
2. 使用页面提供的登录方式完成注册。如果要求验证邮箱，请完成验证。
3. 打开 **Cloud Portal**。堆栈（stack）是 Grafana 工作区及关联的日志存储。
4. 使用注册时自动创建的堆栈。免费计划只提供一个堆栈。如果使用付费计划且确实需要新的堆栈，请在 Cloud Portal 中选择 **Add Stack**，并设置名称和数据区域。
5. 打开堆栈，在 Grafana 卡片中选择 **Launch**，进入 Grafana 界面。将 Cloud Portal 保留在另一个标签页中。

已有账户时，登录并选用接收 Solo VPS 日志的现有堆栈。注册和堆栈管理分别见 [Grafana 账户指南](https://grafana.com/docs/grafana-cloud/learn-and-build/get-started/)和[堆栈指南](https://grafana.com/docs/grafana-cloud/platform/security-and-account-management/account-management/cloud-stacks/create-update-stacks/)。

发送应用日志前，查看堆栈的保留期限和每月日志配额。确认保留期覆盖需要追溯的故障时段，并估算应用的日志量。配额因计划而异，请参见 [Grafana Cloud 定价](https://grafana.com/pricing/)。

门户应显示选中的堆栈，而且它的 Grafana 界面应能正常打开。记下保留期限，以便后续检查历史记录。

## 2. 获取三项连接信息

在 **Cloud Portal** 中：

先打开堆栈的 **Details**，再打开 **Loki / Logs** 卡片的 **Details**。找到 **Sending Logs to Grafana Cloud using Grafana Alloy** 示例，保存其中的 `url` 和 `username`。[Grafana 文档说明了这些信息的位置](https://grafana.com/docs/loki/latest/operations/meta-monitoring/deploy/)。

继续在 **Cloud Portal** 中操作：

1. 打开 **Security → Access Policies**。
2. 选择 **Create access policy**，将策略命名为 `solo-vps-logs`。
3. 如果页面要求指定适用范围（realm）或堆栈，仅选择上一步中的堆栈。
4. 启用 **Logs → Write**（`logs:write`）。收集器只需要这项权限，无需读取、删除、指标或管理权限。
5. 创建策略，然后选择 **Add token**。
6. 将令牌命名为 `solo-vps-alloy`，设置可以按时更换的到期日期，然后创建令牌。
7. 令牌值只显示一次，请立即保存在密码管理器中。

Grafana 将访问策略放在 Cloud Portal 的 **Security** 中。部分账户还可在堆栈界面中的 **Cloud access policies** 页面操作。只要策略限定为目标堆栈且只有 `logs:write`，两处都可以。通过 [Cloud 访问策略](https://grafana.com/docs/grafana-cloud/platform/security-and-account-management/security-and-access/authentication-and-permissions/access-policies/create-access-policies/)创建用于写入 Loki 的令牌，Grafana 服务账户令牌不适用于此用途。

工作站脚本提示输入时，按下表填写：

| 提示或存储字段 | 要输入的内容 |
| --- | --- |
| Grafana Cloud Loki push URL / `LOKI_URL` | 以 `/loki/api/v1/push` 结尾的完整 HTTPS `url` |
| Grafana Cloud Logs user ID / `LOKI_USERNAME` | Loki 示例中的数字 `username` |
| Grafana Cloud access-policy token / `GRAFANA_CLOUD_API_KEY` | 刚创建的 `logs:write` 令牌 |

请使用 Loki 提供的用户 ID 和接收地址。复制时不要带外层引号。如果门户只显示 Loki 的基础地址，请在末尾添加一次 `/loki/api/v1/push`。

确认三项信息已经妥善保存。令牌应留在密码管理器中，不应出现在命令、GitHub 变量、应用环境变量或聊天消息中。

## 3. 在工作站准备加密

Solo VPS 在工作站上保存连接信息的加密副本，用于解密的 age 私钥也保留在工作站。

### Windows PowerShell

在工作站的 Solo VPS 目录中操作。

如果项目来自下载的 ZIP，Windows 可能会标记其中的 PowerShell 脚本。为 Solo VPS 的 Windows 辅助脚本移除该标记，然后运行安装工具：

```powershell
Get-ChildItem .\scripts\windows\*.ps1 | Unblock-File
.\scripts\windows\install-secrets-tools.ps1
```

这不会降低 PowerShell 执行策略。如果 `Get-ExecutionPolicy` 返回 `RemoteSigned`，按现有设置继续即可，无需改为 `Unrestricted`。

准备加密密钥。重复运行时，工具会验证已经存在的密钥，并保留原文件。

```powershell
.\scripts\windows\new-age-key.ps1
```

应看到 `PASS Solo VPS age key created` 或 `PASS Solo VPS age key already exists`。保留现有密钥，然后运行：

```powershell
.\scripts\windows\init-sops-policy.ps1
.\scripts\windows\test-age-key.ps1
```

预期输出是 `PASS Solo VPS production age key SOPS roundtrip`。

如果工作站之前已用于 Solo VPS，可能还留有旧的加密策略和密文文件。脚本会保留这些文件。如果接收者密钥不匹配，脚本会显示当前密钥、原来的接收者和 `*.enc.yaml` 文件数量。

如果仍需要旧的加密文件，请停止并找回原有的 age 密钥。如果这次是重新配置，而且你可以重新输入原有的令牌或密码，请运行：

```powershell
.\scripts\windows\init-sops-policy.ps1 -StartFresh
```

`-StartFresh` 会将旧策略和当前使用的 `*.enc.yaml` 文件移动到 `%LOCALAPPDATA%\solo-vps\archive\workstation-secrets\<timestamp>\`，然后为当前密钥创建新策略。age 私钥保持原样。再次运行 `test-age-key.ps1`，通过后继续。

如果运行 `Unblock-File` 后 PowerShell 仍阻止脚本，请参照[工作站密钥故障排查](../secrets-sops-age.md#windows-workstation)。

### Linux 工作站

在工作站的 Solo VPS 目录中运行：

```bash
make secrets-tools
solo_age_keygen="$(python3 scripts/secrets_toolchain.py paths | sed -n 's/^age-keygen=//p')"
test -x "$solo_age_keygen"
mkdir -p ~/.config/solo-vps
chmod 700 ~/.config/solo-vps
if [ ! -e ~/.config/solo-vps/age-key.txt ]; then
    "$solo_age_keygen" -o ~/.config/solo-vps/age-key.txt
fi
chmod 600 ~/.config/solo-vps/age-key.txt
make init-sops-policy SOPS_AGE_RECIPIENT="$("$solo_age_keygen" -y ~/.config/solo-vps/age-key.txt)"
```

命令使用由项目安装且通过校验和验证的 age 工具，并保留现有密钥。如果有命令失败，请先停下排查。下一步将使用同一个密钥验证解密。

无论使用哪种系统，都要把 `~/.config/solo-vps/age-key.txt` 的可恢复副本存放在工作站之外且由你控制的地方。在 Windows 中，`~` 指用户主目录。丢失所有副本后，加密文件就无法解密。请勿将此密钥复制到 Git 或 VPS。若已自定义密钥或状态路径，请向脚本传入同样的路径。

## 4. 加密令牌并传送到 VPS

开始前，请确认以 `ADMIN_USER@SERVER_IP` 登录的普通 SSH 会话可用。传送工具使用基础配置中的非交互式 SSH 和免密 sudo。如果 SSH 密钥有口令，先将其载入 SSH 代理。

### Windows PowerShell

在工作站的 Solo VPS 目录中运行：

```powershell
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\init-observability-secrets.ps1
.\scripts\windows\test-observability-secrets.ps1
.\scripts\windows\push-observability-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

如果还没有密文文件，第一条脚本命令会询问步骤 2 中的三项信息，输入令牌时不会回显。如果文件已经存在并且符合当前密钥，工具会验证并复用，不会再次询问。任何命令失败时请先停止排查。如果 SSH 需要显式指定密钥，使用你的管理员密钥，并在传送命令中添加 `-IdentityFile "$env:USERPROFILE\.ssh\your-admin-key"`。

密文文件为 `%LOCALAPPDATA%\solo-vps\state\secrets\observability.enc.yaml`。

### Linux 工作站

在工作站的 Solo VPS 目录中运行：

```bash
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make observability-secrets-init
make observability-secrets-check
make observability-secrets-push OBSERVABILITY_VPS_HOST="$SERVER_IP" OBSERVABILITY_VPS_USER="$ADMIN_USER"
```

按提示填写同样的三项信息。如需指定现有的管理员密钥，在传送命令中加入 `OBSERVABILITY_SSH_IDENTITY_FILE="$HOME/.ssh/your-admin-key"`。密文默认保存在 `~/.local/share/solo-vps/secrets/`，运行 `make paths` 可查看实际位置。

如果 `observability.enc.yaml` 已存在并可用当前密钥解密，工具会验证并复用该文件，不会覆盖。更换 Grafana 凭据时，请[创建新的密文文件](#replace-a-token)。

如果 VPS 上的项目目录不是 `~/solo-vps`，Windows 使用 `-RemoteProject`，Linux 使用 `OBSERVABILITY_REMOTE_PROJECT`。

传送成功时应看到 `PASS workstation-to-VPS observability credential delivery`。凭据在工作站解密，通过 SSH 的标准输入传送。age 密钥仍在工作站。这一步尚未启动 Alloy，也未向它授权访问 Docker 套接字。

## 5. 安装并启动日志收集

从工作站连接：

=== "Linux / macOS"

    ```bash
    read -r -p 'VPS address: ' SERVER_IP
    read -r -p 'Configured administrator: ' ADMIN_USER
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS address'
    $AdminUser = Read-Host 'Configured administrator'
    ssh "${AdminUser}@${ServerIp}"
    ```

以管理员身份在 VPS 上运行：

```bash
cd ~/solo-vps
make verify-observability-credentials
make observability-tooling
make observability-runtime
```

按顺序执行，任意一步失败时先排查。凭据检查会验证 `/etc/solo-vps/observability/grafana-cloud.json`，但不输出具体值。工具安装命令会下载并验证固定版本的 Grafana Alloy，运行环境命令会启动收集并验证其状态。

运行环境启动后，Alloy 会将符合条件的容器日志发送到堆栈。Solo VPS 会配置所需的 Docker 日志访问权限，保持项目管理的权限即可。这个方案不需要额外配置 Coolify Log Drain、通过 Grafana 向导安装其他收集器或开放入站端口。

最后应看到 `alloy_service: running/enabled`、`docker_api_proxy: running` 和 `current_invocation_diagnostic_errors: false`，且 Ansible 不应有失败任务。看到这些结果说明收集器正在运行。下一步在 Grafana 中查找实际应用日志，确认已成功投递。

## 6. 在 Grafana 中查找一条请求

在浏览器中打开以下地址，将域名换成实际的示例应用域名：

```text
https://app.example.com/solo-vps-log-check-before
```

示例应用会有意返回 `404` 和 `{"status":"not_found"}`。这个唯一的路径并不存在，但会被写入日志，请求也不会更改应用数据。在 **Coolify → 应用 → Logs** 中确认有一行包含 `solo-vps-log-check-before`，记录日期、时间和时区。

本章的常规查找在 Grafana Logs Drilldown 中完成。

在 Grafana 中：

1. 在左侧菜单打开 **Drilldown → Logs**。
2. 检查右上角的 **Data source**。选择堆栈的 Loki 数据源，名称通常为 `grafanacloud-<stack>-logs`。
3. 将范围设为 **Last 15 minutes**。
4. 在概览中找到应用的服务卡片。示例通常名为 `solo-vps-demo`。如果名称不同，请找到刚才处理请求的服务，然后选择 **Show logs**。
5. 在服务页面的日志列表上方找到 **Line filter**，保持选中 **Include**，在 **Filter logs by string** 中输入：

```text
solo-vps-log-check-before
```

6. 列表中应出现包含该路径的记录。选择这行即可查看时间、`service_name` 及其他字段和标签。

Grafana Logs Drilldown 可以直接浏览 Loki 日志。参见 [Grafana 日志浏览指南](https://grafana.com/docs/grafana-cloud/learn-and-build/visualizations/simplified-exploration/logs/view-logs/)中的 **Drilldown → Logs**、**Show logs** 和行筛选用法。

!!! note "Grafana 中有两种相近的文本搜索"
    请用列表上方的 **Line filter** 按文本筛选整个选定时段。日志侧栏中的放大镜打开 **client-side search**，只搜索已经加载的行。如果看到 `1/2` 一类的结果计数和上下箭头，说明启用的是后者，请关闭并改用 **Line filter**。这一过程无需打开 **Code** 编辑器。

`service_name` 由 Coolify 提供，可能与预期名称不同。如果应用较多，可以在概览通过 **Add label → service_name** 或服务名称搜索缩小范围，再选择 **Show logs**。

同一条请求应出现在 Coolify 和 Grafana 中，并包含时间戳和应用信息。用这条新记录验证从应用到 Grafana 的投递。

## 7. 验证重新部署和重启后的历史记录

在没有其他部署进行时，对示例应用执行以下操作。

1. 确认步骤 6 的 `before` 记录已经出现在 **Drilldown → Logs** 中。
2. 在 **Coolify → 应用** 中选择 **Redeploy**，等待部署成功。
3. 在同一个应用域名下打开以下地址：

```text
https://app.example.com/solo-vps-log-check-after
```

4. 返回 **Drilldown → Logs → 你的应用**，选择覆盖两次请求的时间范围，并在 **Line filter** 中输入：

```text
solo-vps-log-check-
```

应同时看到 `solo-vps-log-check-before` 和 `solo-vps-log-check-after`。即使旧容器已被替换，较早的日志也应继续可查。

接着确认重启收集器后可以继续收集。以管理员身份在 VPS 上进入 Solo VPS 目录后运行：

```bash
sudo systemctl restart solo-vps-alloy.service
make verify-observability-runtime
```

检查通过后，打开：

```text
https://app.example.com/solo-vps-log-check-restarted
```

用同样的 **Line filter** 应能看到 `before`、`after` 和 `restarted` 三条记录。这能确认历史日志在重新部署后仍在，且 Alloy 重启后继续收到新日志。任意网络或收集器故障期间是否有日志丢失，需要另行验证。

在私下保存原始 `before` 时间戳。三天后打开时间选择器，设置覆盖该请求的 **Absolute time range**，通过 **Line filter** 再次找到 `solo-vps-log-check-before`。重复练习时，换一个路径后缀，以免误把旧结果当作新记录。

## 8. 排查早前的错误

接到错误报告时，先了解大致时间、时区，以及可用的请求 ID 或可辨认的错误文本。

进入 **Drilldown → Logs → 对应应用**：

1. 在故障前后设置 **Absolute time range**，检查 Grafana 显示的时区。
2. 在 **Line filter** 中输入请求 ID、URL 的一部分、`error` 或其他可能出现的文本。
3. 打开匹配行的 **⋮ → Show context**，查看该行之前和之后的附近记录。
4. 将时间戳与 **Coolify → Deployments** 对照，确定当时运行的是哪个版本。
5. 如果需要导出文件，展开右侧控件并使用 **Download logs**。支持 `TXT`、`JSON` 和 `CSV`。发送给他人前先检查导出的时间范围和行数。

[Grafana 文档](https://grafana.com/docs/grafana-cloud/learn-and-build/visualizations/simplified-exploration/logs/view-logs/)介绍了行上下文和下载功能。保存链接或筛选条件不会延长日志保留期限。

### 需要使用 LogQL 时

复杂查询可在 Drilldown 的日志面板中打开 **⋮**，选择 **Explore**。Grafana 会带入当前上下文。**Explore** 的 Loki 编辑器提供 **Builder** 和 **Code** 模式。例如，可在 **Code** 中运行：

```logql
{job="solo-vps"} |= "solo-vps-log-check-"
```

**Code** 是 Explore 编辑器中的选项。参见 [Loki 查询编辑器指南](https://grafana.com/docs/grafana/latest/datasources/loki/query-editor/)。

收集开始之前已删除的日志无法通过本流程恢复，超过堆栈保留期的日志也可能已被清理。自己的应用宜采用结构化日志，记录清晰的错误信息和请求标识。请求 ID 应放在日志内容中，以免为每个 ID 创建独立的流标签。

## 找不到记录时

| 现象 | 检查位置 |
| --- | --- |
| Coolify 的日志中没有标记 | 检查域名是否指向示例应用，并确认请求实际到达。如果应用只写入自己的文件，请将日志改为写入 stdout/stderr。 |
| Coolify 中有记录，Grafana 中没有 | 检查所选堆栈、Loki 数据源、时间范围和步骤 6 输入 **Line filter** 的准确文本，然后在 VPS 上运行 `make verify-observability-runtime`。 |
| 收集器找不到应用 | 默认筛选需要 `coolify.managed=true`，且 `coolify.type` 为 `application` 或 `service`。独立数据库和无关容器不在范围内。 |
| 身份验证错误 | 核对日志服务的用户 ID、接收 URL、令牌到期时间，以及目标堆栈上的 `logs:write` 权限。必要时按下文更换令牌。 |
| 运行环境报告缺少 Alloy | 在 VPS 上运行 `make observability-tooling`，然后重试 `make observability-runtime`。 |
| 通过 SSH 传送失败 | 使用现有管理员密钥，检查 SSH 代理、`SERVER_IP`、`ADMIN_USER` 和源代码目录。传送工具要求免密 sudo。 |
| 新记录能到达，但旧记录找不到 | 核对绝对时间范围、时区、保留期限，以及当时是否已开始收集。 |
| 出现重复记录 | 检查其他收集器或 Coolify Log Drain 是否也在发送同一批日志。 |

遇到身份验证或网络问题，可以发送一条测试记录来单独核查连接。以管理员身份在 VPS 上进入 Solo VPS 目录后运行：

```bash
make test-observability-loki
```

该命令直接向 Grafana Cloud 发送固定且不含秘密的消息 `solo-vps retained-log connectivity smoke`，预期返回 HTTP 204。打开 **Drilldown → Logs**，选择 **Last 15 minutes**，通过 **Add label** 添加 `job = solo-vps-smoke`，然后选择 **Show logs**。成功说明接收端能接收日志，应用收集需要通过真实请求另外验证。HTTP 401/403 通常指向身份验证或权限，404 指向 URL，429 指向频率或用量限制，网络错误或 5xx 则需要检查连接或服务商状态。

排查时不要扩大 Docker 权限，也不要粘贴完整的环境变量输出。其他主机问题请参见[服务器诊断](status-and-logs.md)。

需要排查收集器时，可在 VPS 上查询有限条数的日志，分享之前先审阅输出。将时间戳与 Grafana 和 Coolify 中的记录对照。

```bash
sudo journalctl -u solo-vps-alloy.service -n 100 --no-pager
```

## 更换令牌 {#replace-a-token}

按步骤 2 为同一个堆栈和策略创建新令牌。保留旧令牌，等新的工作正常后再撤销。如果旧令牌已经泄露，立即撤销。

创建新的密文文件，验证后明确指定该文件进行传送，以保留现有可用的密文。Windows 在初始化脚本中使用 `-OutputPath`，检查和传送时使用 `-EncryptedPath`。Linux 为初始化、检查和传送三个 Make 命令设置相同的 `OBSERVABILITY_SECRET_FILE`。将文件保存在源代码目录之外，并记录当前使用的文件。

传送完成后，在 VPS 上运行 `make observability-runtime` 更新服务的凭据文件，并在必要时重启 Alloy。在 Grafana 确认能看到新的日志记录，然后在 **Cloud access policies** 中撤销旧令牌。将密文文件和 age 密钥纳入恢复资料。

## 完成：可以搜索历史日志

现在你可以找到已知请求，在重新部署后查看新旧记录，并在收集器重启后找到新的记录。达到你实际需要的历史时长后，再查一次最初记录的请求。可访问的历史范围取决于 Grafana 计划和账户配额。

留意保留期限、日志摄入量以及令牌到期时间。主机指标和外部故障告警需单独设置。

**下一步：**在[基础设置之后](after-basic-setup.md)选择下一项任务。如果应用使用数据库，优先配置备份并实际验证恢复。
