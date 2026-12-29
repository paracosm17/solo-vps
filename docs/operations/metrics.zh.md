# 7. 在 Grafana 中查看 CPU、内存和磁盘

日志留下故障发生时的事件。指标则显示 VPS 随时间发生了什么，例如 CPU 负载是否上升、内存是否不足、磁盘空间是否所剩无几。

Solo VPS 会启动一个独立的 Grafana Alloy 进程，采集少量 Linux 主机指标并发送到 Grafana Cloud。第 3 章配置的日志服务继续独立运行。

完成本章后，你可以：

- 在 **Grafana → Drilldown → Metrics** 中查找 CPU、内存和磁盘数据。
- 在 **Explore** 中按百分比查看资源使用情况。
- 接收 Grafana 的测试邮件。
- 验证磁盘告警进入 `Firing`、邮件能够送达，以及告警规则能恢复到正常状态。

若只需要 CPU 和内存指标，可先查看 [Coolify 内置历史](../charts.md)。本章的 Grafana 集成为独立可选项。

## 开始之前

你需要：

- 一台完成第 1 和第 2 章设置且运行正常的 VPS。
- 工作站和 VPS 上使用同一个 Solo VPS 代码版本。
- 一个 Grafana Cloud 账户。如果已完成第 3 章，请使用同一个堆栈。
- 能够通过 SSH 以 VPS 上配置的 `admin.user` 身份登录。

指标服务使用相同的固定版本 Alloy 程序，运行在独立的 `solo-vps-metrics.service` 中。它不需要 Docker 套接字，也不会更改日志服务 `solo-vps-alloy.service`。

## 1. 获取 Grafana Cloud Metrics 的三项连接信息

在浏览器中打开 [Grafana Cloud Portal](https://grafana.com/)，选择你的堆栈，找到 **Prometheus** 卡片，然后点击 **Details**。

将以下三项信息保存在密码管理器中：

1. **Remote Write Endpoint**：以 `/api/prom/push` 结尾的 HTTPS URL。
2. **User**：数字形式的指标实例 ID。
3. 单独创建的访问策略令牌，仅授予 `metrics:write` 权限。

打开 **Cloud access policies**，创建策略，例如 `solo-vps-metrics`，添加 `metrics:write` 权限，再创建并复制令牌。请将令牌视为秘密，不要粘贴到议题、聊天或 Git 中。

在 [Grafana Cloud Metrics 文档](https://grafana.com/docs/grafana-cloud/observe-and-act/send-data/metrics/metrics-prometheus/query-http-api/)中，**Remote Write Endpoint** 和 **User** 位于 **Prometheus → Details**，令牌用作 HTTP 基本身份验证的密码。

## 2. 准备本地加密

如果已经在这台工作站上完成第 3 或第 6 章，并且 `test-age-key` 检查通过，请继续使用现有的 age 密钥。

### Windows PowerShell

在工作站上的 Solo VPS 目录中执行：

```powershell
Get-ChildItem .\scripts\windows\*.ps1 | Unblock-File
.\scripts\windows\install-secrets-tools.ps1
.\scripts\windows\new-age-key.ps1
.\scripts\windows\init-sops-policy.ps1
.\scripts\windows\test-age-key.ps1
```

重复执行时，会复用已有且有效的密钥和策略。预期输出：

```text
PASS Solo VPS production age key SOPS roundtrip
```

如果 `init-sops-policy.ps1` 报告接收者不匹配，请找回现有密文对应的 age 密钥，或按照[工作站策略恢复](../secrets-sops-age.md#windows-workstation)处理。

### Linux 工作站

在工作站上的 Solo VPS 目录中执行：

```bash
make secrets-tools
solo_age_keygen="$(python3 scripts/secrets_toolchain.py paths | sed -n 's/^age-keygen=//p')"
mkdir -p ~/.config/solo-vps
chmod 700 ~/.config/solo-vps
if [ ! -e ~/.config/solo-vps/age-key.txt ]; then
    "$solo_age_keygen" -o ~/.config/solo-vps/age-key.txt
fi
chmod 600 ~/.config/solo-vps/age-key.txt
make init-sops-policy SOPS_AGE_RECIPIENT="$("$solo_age_keygen" -y ~/.config/solo-vps/age-key.txt)"
```

age 私钥应保留在工作站和独立的恢复副本中。请勿将它复制到 VPS。

## 3. 加密 Metrics 凭据并传送到 VPS

### Windows PowerShell

在工作站上的 Solo VPS 目录中执行：

```powershell
$ServerIp = Read-Host 'VPS address'
$AdminUser = Read-Host 'Configured administrator'
.\scripts\windows\init-metrics-secrets.ps1
.\scripts\windows\test-metrics-secrets.ps1
.\scripts\windows\push-metrics-secrets.ps1 -VpsHost $ServerIp -VpsUser $AdminUser
```

初始化命令会请求三项连接信息：

```text
Grafana Cloud Prometheus remote write URL
Grafana Cloud Metrics user ID
Grafana Cloud access-policy token (metrics:write)
```

输入令牌时不会回显。如果 `metrics.enc.yaml` 已存在而且能用当前 age 密钥解密，工具会验证并复用该文件，不会覆盖。

预期输出：

```text
PASS workstation-to-VPS metrics credential delivery
```

VPS 收到的文件是 `/etc/solo-vps/metrics/grafana-cloud.json`，所有者和组为 `root:root`，权限为 `0600`。命令不输出具体凭据。

如果 SSH 需要指定密钥，请加入 `-IdentityFile "$env:USERPROFILE\.ssh\your-admin-key"`。

### Linux 工作站

在工作站上的 Solo VPS 目录中执行：

```bash
read -r -p 'VPS address: ' SERVER_IP
read -r -p 'Configured administrator: ' ADMIN_USER
make metrics-secrets-init
make metrics-secrets-check
make metrics-secrets-push METRICS_VPS_HOST="$SERVER_IP" METRICS_VPS_USER="$ADMIN_USER"
```

如果 SSH 需要指定密钥，请将 `METRICS_SSH_IDENTITY_FILE="$HOME/.ssh/your-admin-key"` 加到传送命令中。如果 VPS 的项目目录不在默认位置，Linux 使用 `METRICS_REMOTE_PROJECT`，Windows 使用 `-RemoteProject`。两种系统的传送成功提示相同。在 Linux 上运行 `make paths` 可找到密文文件的位置。

## 4. 启动指标收集

连接到 VPS：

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

在 VPS 上运行：

```bash
cd ~/solo-vps
make metrics-runtime
```

`make metrics-runtime` 会验证固定版本的 Alloy 程序，创建专用的非 root 用户 `solo-vps-metrics`，安装配置并启动服务，同时进行本地就绪检查。默认收集的指标包括 CPU、文件系统、平均负载、内存和基本系统信息。

最终验证应报告：

```text
service: running/enabled
collector: prometheus.exporter.unix
remote_write: Grafana Cloud Metrics
```

也可以直接查看服务状态：

```bash
systemctl status solo-vps-metrics.service --no-pager
```

指标服务无需公开入站端口。Alloy 的本地 HTTP 端点仅监听 `127.0.0.1:12346`。

## 5. 确认 Grafana 已收到指标

首次启动后等待约 1 至 2 分钟。

在 Grafana 中：

1. 打开 **Drilldown → Metrics**。
2. 在 **Data source** 下选择堆栈的 Prometheus 数据源。
3. 将右上角的时间范围设为 **Last 15 minutes** 或 **Last 1 hour**。
4. 搜索 `node_uname_info`。
5. 如果没有立即看到数据，请点击时间范围旁带圆形箭头的 **↻ Refresh**。这只会刷新 Grafana 查询，无需重启 Alloy。
6. 接着查找以下指标：

```text
node_cpu_seconds_total
node_memory_MemAvailable_bytes
node_filesystem_avail_bytes
```

可以按标签筛选：

```text
job = integrations/node_exporter
```

新启动的收集器在一开始可能只有一个采样点。等待几分钟后再次点击 **↻ Refresh**，图上应该会增加数据点。

预期可找到指标并看到来自 VPS 的新样本。`instance` 标签应为主机名，例如 `prod-001`。

[Metrics Drilldown](https://grafana.com/docs/grafana-cloud/learn-and-build/visualizations/simplified-exploration/metrics/drill-down-metrics/) 用于直接浏览指标，无需手写查询。刷新后仍找不到指标时，请在 VPS 上运行 `make verify-metrics-runtime`。

收集器每 60 秒采集一次主机指标。本地检查通过表示服务已就绪，Grafana 中出现新采样点则表示数据已投递。如果数据源有多台主机，可按 `node_uname_info` 中的 `instance` 标签选择此 VPS，并限定告警查询的范围。

## 6. 查看三个资源使用百分比

使用 Drilldown 查找指标，在 **Explore** 中计算百分比。

在 Grafana 中打开 **Explore**，选择相同的 Prometheus 数据源，并将查询编辑器切换到 **Code**。这一步在 **Explore** 中完成。

### CPU 使用率（%）

```promql
100 - (avg by (instance) (rate(node_cpu_seconds_total{job="integrations/node_exporter",mode="idle"}[5m])) * 100)
```

### 内存使用率（%）

```promql
100 * (1 - node_memory_MemAvailable_bytes{job="integrations/node_exporter"} / node_memory_MemTotal_bytes{job="integrations/node_exporter"})
```

### 根文件系统使用率（%）

```promql
100 * (1 - node_filesystem_avail_bytes{job="integrations/node_exporter",mountpoint="/"} / node_filesystem_size_bytes{job="integrations/node_exporter",mountpoint="/"})
```

逐条运行以上查询，分别判断 CPU、内存和磁盘还剩多少可用资源。

!!! note "本章为何没有提供预制仪表盘"
    先确认日常实际会用到哪些图表，再把查询保存到仪表盘中。Solo VPS 的基础配置包含少量主机指标，下一节将用它们配置一条可实际处理的告警。

## 7. 配置 Grafana 告警邮件

Grafana Cloud 的邮件联络点可能拒绝不是该组织成员的地址。本章可以直接使用登录 Grafana Cloud 的邮箱地址。

需要改用其他收件人时，先邀请该地址的所有者加入组织：

1. 在 `grafana.com` 打开账户层级的 **Grafana Cloud Portal**。
2. 打开 **Org Settings → Members**。
3. 点击 **Invite New Member**。
4. 输入收件人的邮箱地址，并选择 **Viewer** 角色。
5. 从该邮箱接受邀请。
6. 返回 Grafana 堆栈并刷新页面。

!!! warning "组织成员可以访问 Grafana"
    只有在确定某个邮箱的所有者需要访问 Grafana 时，才邀请其加入组织。本章可以直接使用现有成员的邮箱。

在堆栈的 Grafana 中，打开 **Alerts & IRM → Alerting → Notification configuration → Contact points**，点击 **Create contact point** 或 **New contact point**。

按以下示例填写：

```text
Name: solo-vps-email
Integration: Email
Addresses: an email of an existing Grafana organization member
```

点击 **Save contact point**，再点击 **Test** 发送测试通知。

等待邮件到达。Grafana Cloud 发送通知不要求 VPS 上有 SMTP 服务。第一封邮件可能进入垃圾邮件，请检查相关文件夹，必要时将邮件标为非垃圾邮件。

如果 Grafana 显示类似错误：

```text
Failed to save the contact point
Invalid receiver: invalid email ... addresses ... are not members of this organization
```

这表示该邮箱不属于当前 Grafana Cloud 组织的成员。请使用当前 Grafana 账户的邮箱，或先通过 **Org Settings → Members** 邀请目标邮箱。

保持恢复通知开启，以便在测试规则退出 `Firing` 后收到通知。

[Grafana Cloud 成员管理](https://grafana.com/docs/grafana-cloud/platform/security-and-account-management/account-management/cloud-portal/)介绍了 **Org Settings → Members → Invite New Member**。

## 8. 用临时阈值验证磁盘告警

要验证从指标到告警规则再到邮件的完整流程，可以短暂使用磁盘剩余空间 `< 101%` 的测试阈值。只要查询能返回数据、规则评估正常进行，当前采样值就会触发告警，无需实际填满磁盘。

以下步骤使用 Grafana 默认的简化规则编辑器。保持第 2 部分的 **Advanced options** 关闭。Grafana 会对查询结果自动取值并与阈值做比较，无需自行创建 `Reduce` 或 `Threshold` 表达式。

### 8.1. 创建规则

打开 **Alerts & IRM → Alerting → Alert rules → New alert rule**。

页面按 `1` 至 `6` 分为六部分。在 **1. Enter alert rule name** 中输入：

```text
solo-vps-root-disk-low
```

### 8.2. 添加剩余磁盘空间查询

在 **2. Define query and alert condition** 中：

1. 从左侧下拉菜单选择当前堆栈的 Prometheus 数据源，即前面在 **Explore** 中使用的 `...-prom`。
2. 点击查询框上方的 **Code**。
3. 粘贴以下查询：

```promql
100 * node_filesystem_avail_bytes{job="integrations/node_exporter",mountpoint="/"} / node_filesystem_size_bytes{job="integrations/node_exporter",mountpoint="/"}
```

4. 点击 **Run queries**。

查询返回根文件系统 `/` 的可用空间百分比。例如，VPS 还剩 85% 的空间时，结果约为 `85`。

如果没有结果，请先在 **Explore** 中测试同一条 PromQL，再点击 **Run queries**。确认有结果后再保存规则。

### 8.3. 设置临时测试阈值

查询框正下方有一个 **Alert condition** 区域，当前默认界面中显示为：

```text
WHEN QUERY   IS ABOVE   0
```

只调整这一行：

1. 保留 `WHEN QUERY`。
2. 点击 **IS ABOVE**，选择 **IS BELOW**。
3. 将 `0` 改为 `101`。

应显示：

```text
WHEN QUERY   IS BELOW   101
```

使用这一个条件即可，无需添加 `Rule A`、`Reduce`、`Threshold expression` 或其他查询。

点击 **Preview alert rule condition**。磁盘的实际可用空间总是低于 101%，因此预览应显示条件成立。

### 8.4. 选择文件夹

Grafana 要求先在 **3. Add folder and labels** 中选择文件夹，才能保存规则。

如果没有合适的文件夹：

1. 点击 **New folder**。
2. 创建 `Solo VPS` 文件夹。
3. 为本条规则选择该文件夹。

第一条规则的标签可选。

### 8.5. 配置评估

在 **4. Set evaluation behavior** 中：

1. 选择评估间隔为 `1m` 的现有组。
2. 如果没有这样的组，点击 **New evaluation group**，将组命名为 `solo-vps-1m`，并设置 **Evaluation interval: 1m**。
3. 将 **Pending period** 设为 **None**。
4. **Keep firing for** 保持 **None**。

在此次测试中，规则应在下一次按分钟执行的评估时进入 `Firing`。

### 8.6. 选择收件人

在 **5. Configure notifications** 中找到 **Contact point**，选择：

```text
solo-vps-email
```

如果列表里没有 `solo-vps-email`，请先完成步骤 7，确认 **Test** 能成功送达。这里也无需启用 **Advanced options**。

### 8.7. 保存并等待 Firing

**6. Configure notification message** 为可选配置。为了让邮件内容更清楚，可以填写：

```text
Summary: Solo VPS root disk has low free space
Description: Free space on / crossed the configured threshold.
```

点击页面底部的 **Save**。然后：

1. 打开 **Alerts & IRM → Alerting → Alert rules**。
2. 找到 `solo-vps-root-disk-low`。
3. 等待下一次评估。间隔为 `1m` 时，一般需要一两分钟。
4. 确认状态变为 **Firing**。
5. 等待发给 `solo-vps-email` 的邮件。如果收件箱里没有，请检查垃圾邮件。

如果页面没有更新，请点击 Grafana 的 **↻ Refresh**，再检查规则。

!!! warning "101% 仅用于测试"
    这个阈值是为了在不改变磁盘使用量的情况下触发告警。测试完成后，请恢复下面的生产阈值。

### 8.8. 恢复生产阈值

收到测试邮件后，编辑同一条规则。

在第 **2** 部分，仅更改 **Alert condition** 行中的数字：

```text
WHEN QUERY   IS BELOW   15
```

在第 **4** 部分更改：

```text
Pending period: 5m
Keep firing for: None
```

保存规则。

如果 `/` 的可用空间至少有 15%，规则应在下次评估后恢复为 **Normal**。启用了恢复通知时，Grafana 也会发送恢复邮件。

如果 VPS 的剩余空间已经低于 15%，应当按实际容量不足处理，先清理空间或扩容。

此生产规则会在 `/` 的可用空间连续至少 5 分钟低于 15% 时告警。

## 9. 日常查看指标

运行以下命令做例行健康检查：

```bash
cd ~/solo-vps
make verify-metrics-runtime
```

在 Grafana 中先通过 **Drilldown → Metrics** 查看 CPU、内存和文件系统指标。需要计算或精确比较时，再打开 **Explore**。

按需要采取的行动配置告警。例如：

- `/` 空间不足：查找增长过快的数据和日志，进行清理或扩容。
- 内存持续接近上限：找出占用内存的进程，判断是否需要增加 VPS 内存。
- CPU 使用率持续偏高：检查应用和容器负载。

HTTP `500` 的数量、请求延迟和队列长度等指标需由应用提供。本章只设置主机指标。

## 找不到指标时

在 VPS 上运行：

```bash
cd ~/solo-vps
make verify-metrics-credentials
make verify-metrics-runtime
sudo journalctl -u solo-vps-metrics.service -n 100 --no-pager
```

确认 Grafana 使用的是 **Prometheus** 数据源，而且所选时间范围包含最近几分钟。

如果返回 `401` 或 `403`，请重新核对指标服务的用户 ID，并确认令牌具有 `metrics:write` 权限。保留写指标所需的最小权限即可，定位问题不需要管理员权限。

## 更换 Metrics 令牌

为同一个堆栈创建新的 `metrics:write` 令牌，并在代码目录之外新建密文文件。Windows 初始化时使用 `-OutputPath`，检查和传送时使用 `-EncryptedPath`。Linux 为 `make metrics-secrets-init`、`make metrics-secrets-check` 和 `make metrics-secrets-push` 设置同一个 `METRICS_SECRET_FILE`。

在 VPS 上运行 `make metrics-runtime`，确认变更后 Grafana 收到新的采样点，再撤销旧令牌。泄露的令牌应立即撤销。

## 完成

确认以下四项：

1. `make verify-metrics-runtime` 检查通过。
2. 在 **Drilldown → Metrics** 中可以查看 CPU、内存和文件系统指标。
3. 联络点的测试邮件送达。
4. `solo-vps-root-disk-low` 曾进入 `Firing` 并发送邮件，设置为生产阈值 `15%` 后恢复为正常状态。

以后可使用这些资源指标，在磁盘、内存或 CPU 逐渐耗尽并导致故障之前发现问题。
