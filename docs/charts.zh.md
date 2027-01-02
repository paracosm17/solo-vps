# 在 Coolify 中查看 CPU 与内存

在新安装 Solo VPS v2.4.1 的主机上，打开 **Servers → 目标服务器 → Metrics**。配置 HTTPS 后，请等待几分钟，让 Sentinel 收集首批数据。默认每 10 秒采样一次，保留 7 天历史。对于未安装 Docker 的服务器，可以在 Coolify 首页添加一张[独立的图表卡片](#sensor)。

[公网测试 VPS](https://github.com/smisla-net/solo-vps/blob/v2.4.1/reviews/v2.2-provider.zh.md) 运行 39 小时后，较早的 923 对数据间隔约为一分钟，近期的 8,729 对数据间隔约为 10 秒。导出文件保留实际数据点。如需分析短时 CPU 或内存峰值，请在时间间隔增大前保存近期数据。

| 想检查的内容 | 查看位置 |
| --- | --- |
| 面板所在主机 | Sentinel 内置图表与 `charts local` |
| 独立服务器 | 首页收藏的服务 → **Links** 或 **Logs** |
| 异地副本 | [Restic 与 S3](#backup)，然后[试恢复](#restore) |

<a id="local"></a>

## 检查面板主机

首次安装时，仅当面板尚无所有者且设置符合默认值，Solo VPS 才会启用历史记录。完成[面板设置](setup.md)，验证服务商控制台可用并登录 Coolify。`charts` 命令需要已验证的完整源码、系统 Python 3.12+ 和 PyYAML。精简客户端会返回 `FULL_SOURCE`。在 VPS 上执行特权命令时，源码目录只能由 root 写入。

```bash
sudo bin/solo-vps charts local
```

`LOCAL_CHARTS` 表示相隔 25 秒的两次读取之间出现了新数据。CLI 已将 Coolify 中最近的成对数据与单独导出的 SQLite 比对。`HISTORY_DISABLED` 表示历史记录未启用。遇到 `CHECK_CUSTOM_SETTINGS` 时请检查采样间隔和保留期。遇到 `WAIT_FOR_SAMPLES` 时，请检查时钟、TLS、最近的报告以及 Sentinel 到面板的路径。请保留访问保护。如果报告请求被引导至登录页，先为正确的 HTTPS 域名配置可信的内部路径。

**已有主机。** 更新 CLI 会保留所有者的原有选择。先验证面板备份、当前上报情况和计划任务。如需开启历史记录，请在单独的维护窗口通过 Coolify 中该服务器的 Sentinel 设置启用。保存时可能会重启 Sentinel。等新数据出现后再检查。旧备份配置还需要单独启用下文的归档。

<a id="sensor"></a>

## 未安装 Docker 的服务器

实验性配置。面板主机必须完成[向导安装](setup.md)和 `verify`。请使用本机 Coolify 4.7.10 或已验证的 Stable 4.7.13，团队 0 中只有一个所有者和一个本机部署目标。每台独立主机安装一个采集器，主机上不能有 Docker、Solo VPS、Mini 或 worker 注册。两台主机均需使用带 systemd 的 Ubuntu 26.04、Ubuntu 24.04 或 Debian 13（amd64）。采集器需要出站 HTTPS、DNS 和准确的时钟。面板不会获得该主机的 SSH 权限。

**批准前。** 新项目和服务会改变面板清单。请先确认备份和空队列，独占两台机器的操作窗口。增加服务后会超出 [`rebuild capture`](rebuild.md) 的适用范围。如有外部观察器，请预先安排新清单的独立审核，切勿自动接受偏差。预留一个只解析到面板主机已注册地址的空闲域名。检查证书签发、域名冲突和 443 端口。保留面板原有的 Access 策略。图表使用独立域名，该配置要求 HTTPS 直连，中间不能有登录页面。

### 1. 在所有者的工作站上配对

在 Linux 上使用已验证的 v2.4.1 源码，将 `edge` 换成节点短名，将 `charts.example.org` 换成自己的域名。每一对都要在 Git 目录之外创建新目录。

```bash
umask 077
PAIR="$HOME/edge-monitor/solo-charts"
mkdir -m 700 -- "$HOME/edge-monitor" &&
mkdir -m 700 -- "$PAIR" &&
bin/solo-vps charts init --state "$PAIR" --node edge --site charts.example.org
```

看到 `PAIR_CREATED` 后，由所有者加密保存整个目录。通过已验证的通道，只把 `viewer.json` 发送到 Coolify 主机，只把 `sensor.json` 发送到独立主机。每台机器都要新建 `/root/solo-charts`，其中只放对应文件。目录和文件由 root 所有，权限分别为 `0700` 和 `0600`。`reader-password` 是浏览器密码，仅保留在所有者的工作站上。这三个文件都不能发到聊天、Git 或日志里。

### 2. 依次安装两个角色

先在面板主机设置 `ROLE=viewer`。检查 `CREATE_VIEWER` 计划。它将创建 `solo-charts-edge` 项目以及一个名为 `edge (CPU RAM)` 的 Coolify 服务，配置域名并为所有者收藏该卡片。受保护的 HTTPS 地址将对外可达。容器不会收到 Docker 套接字、SSH 密钥或云凭据。看到 `VIEWER_READY` 后在另一台机器设置 `ROLE=sensor`，重复相同步骤。预期依次得到 `INSTALL_SENSOR` 和 `SENSOR_READY`。

```bash
sudo bin/solo-vps charts plan --state /root/solo-charts --role "${ROLE:?}"
```

核实主机和操作。仅由已独占变更窗口的所有者输入该计划的完整 `plan_id`。两个角色的计划不同。出现 `NO_OP` 时无需写入。

```bash
read -r PLAN
sudo bin/solo-vps charts apply --state /root/solo-charts --role "${ROLE:?}" \
  --exclusive --approve-plan "${PLAN:?}"
```

### 3. 验证整个链路

用各自的角色在两台机器执行 `status`。采集器应返回 `SENDING`，面板应返回 `RECEIVING`。前者确认当前进程新采集的数据已送达。再次执行 `plan` 应得到 `NO_OP`。

```bash
sudo bin/solo-vps charts status --state /root/solo-charts --role "${ROLE:?}"
```

在所有者的工作站执行以下检查。`CHARTS_VERIFIED` 表示 TLS、无密码拒绝访问、页面资源比对以及 40 秒内新增数据的检查均已通过。`offsite=UNCHECKED` 表示异地备份还需单独核实。

```bash
bin/solo-vps charts check --state "${PAIR:?}"
```

打开 **Dashboard → edge (CPU RAM) → Links**。只在已验证的 HTTPS 域名上输入 `owner` 和 `reader-password` 中的密码。可选择一小时、一天或一周。开启自动刷新后，可见页面每 30 秒请求更新。**Logs** 每分钟输出最近一小时的趋势。20 个位置各表示三分钟内的 CPU 峰值和最后一个内存值。Logs 的访问权限由 Coolify 控制。

采集器每 10 秒读取一次 `/proc`。CPU 不计空闲和 I/O 等待时间，内存使用率按 `1 − MemAvailable / MemTotal` 计算。缺失数据会保留空白。连接恢复后先发送最新数据，再补传最近 7 天内可用的历史。请求通过 HTTPS 传输并使用独立的 HMAC-SHA256 签名。采集器无需开放入站端口。

<a id="backup"></a>

## 备份到 Yandex 或其他 S3 服务

新安装的主机在配置备份后，托管的 Restic 会自动包含图表。数据来自面板主机。本机导出为独立 SQLite 文件，只包括 `cpu_usage` 和 `memory_usage` 两张表。每个已注册的查看服务会导出最近 7 天的 `<node>.json`。尚未从采集器送达的数据不会进入本次快照。项目、数据库、用户文件和密钥需要[单独验证恢复](operations/offsite-backups.md)。

请按 [Yandex 指南](https://yandex.cloud/en/docs/storage/tools/aws-cli) 创建私有存储桶并配置访问权限。先核对费用和限制。在控制端配置里填写真实桶名和前缀。示例使用 `ru-central1`。若已有仓库，请保留原来的配置和 `server.hostname`。

```yaml
backup:
  repository:
    endpoint: https://storage.yandexcloud.net
    bucket: replace-with-your-private-bucket
    prefix: solo-vps
    region: ru-central1
```

按 [Restic 操作说明](backups-restic.md) 准备凭据并送到面板主机。不要写入 YAML、采集器目录或命令行。单独保管 Restic 密码。存储桶、DNS、权限和费用由所有者管理。

**升级时**，v1 备份配置会保留原来的路径范围。要使用独立归档，先检查 `charts local`，再在原有的 `coolify` 节下加入 `metrics_history: true`。若新装时不想自动启用，请在安装面板前设为 `false`。即使设为 `false`，v2 配置也会排除运行中的 Sentinel 目录。更改此项不会关闭已启用的图表。

**首次设置计划。** 使用面板 VPS 上的管理员账户预览并运行向导。只有新建的空仓库才用 `new`。已初始化的仓库请将两条命令中的 `new` 都改成 `existing`。向导会创建快照、试恢复并在验证通过后启用每日定时器。默认在服务器时间 03:15 左右执行，随机延迟最长 30 分钟。

```bash
bin/solo-vps backup --repository new --schedule daily --json
bin/solo-vps backup --repository new --schedule daily --run
```

**已有定时器时**，不要再次初始化。保留旧配置和一份已验证的快照。选择没有其他操作的窗口，检查 `make paths` 并审核升级。普通托管主机在获得批准后，可用 `make backup-runtime` 和 `make verify-backup-runtime` 更新已安装的程序。执行 `make backup-now`、`make backup-status`、`make backup-check` 和 `make backup-restore-test`。如果失败，请停止并核对原有计划，切勿绕过锁。

`CORE_SAVED_CHARTS_MISSING` 表示核心文件已保存，但图表不完整。请根据 `LOCAL`、`SENSOR`、`SENSOR_SET` 或 `PROJECTION` 检查相应环节、日志和可用空间。遇到 `CHART_BACKUP_BUSY` 请等待已有操作完成。核实定时器和下一份快照，保留旧副本。启用历史记录后，托管清理要求最新快照完整且能回读图表。若此前已备份的节点名消失，请检查注册记录和历史目录。向导不会启用删除旧快照的功能。


<a id="restore"></a>

## 恢复历史记录

在面板主机或隔离环境中，使用已核验的程序和同一仓库的访问权限查找目标主机的完整备份。核对时间、面板的 `local=true`、`sensors` 中的名称以及完整的 64 位 ID。列出快照无法证明数据可读。请勿直接选取最后一行。

```bash
sudo /usr/local/libexec/solo-vps/restic-runtime chart-list
```

若 `/var/tmp/solo-vps-disaster-recovery` 不存在，请运行下方命令创建。若已存在，先确认实际目录属于 `root:root`，权限为 `0700`，路径中没有符号链接。不符时请停止。

```bash
sudo mkdir -m 700 -- /var/tmp/solo-vps-disaster-recovery
```

在 `read` 后输入完整 ID。每次检查都使用新目录名。此命令通过 `--no-cache --verify` 仅恢复图表文件，随后检查结构和值。预期结果为 `production_paths_modified: false`。失败时保留结果供排查，并停止操作。

```bash
read -r SNAPSHOT
target=/var/tmp/solo-vps-disaster-recovery/charts-trial
sudo mkdir -m 700 -- "$target" &&
  sudo /usr/local/libexec/solo-vps/restic-runtime restore-charts \
    --snapshot "${SNAPSHOT:?}" --target "$target"
```

在该目录的 `run/solo-vps-charts/capture-…/` 下查看面板的 `host.sqlite` 和每个传感器的 JSON 文件。对照同一时段的独立观测结果核对数量和时间。以 `edge` 为例，在已验证 JSON 副本旁重建独立的 SQLite 数据库。

```bash
sudo mkdir -m 700 -- "${target:?}/solo-charts" &&
  sudo sh -ec 'set -- "$1"/run/solo-vps-charts/capture-*/edge.json "$1/solo-charts/edge.json"
    test "$#" -eq 2 && install -m 600 -- "$1" "$2"' sh "$target" &&
  sudo bin/solo-vps charts restore --state "$target/solo-charts"
```

`HISTORY_RESTORED` 和 `live_replaced=false` 表明从新 `history.sqlite` 读回的所有数据点与归档一致。请勿替换正在使用的 Sentinel 或接收端文件。恢复整个面板请遵循独立的[恢复计划](disaster-recovery.md)。检查结束后按照保留规则仅清理本次临时副本。

<a id="interrupted"></a>

## 安装中断时

保留原有配对文件和日志。检查所有者、版本、Coolify 状态、实际 DNS 和 TLS、全部容器及队列，再用原角色执行 `charts plan`。检查时确保只有你可以执行变更。结果不一致时视为未知。请勿重复提交创建或启动请求。

- `NO_OP`。核验两个角色和 `charts check`，然后检查下一份备份。
- `RECORD_VIEWER`。若响应丢失，请在 Coolify 检查项目、UUID、镜像、网络、卷、网址和权限。若服务已运行且完全匹配，请使用[接入步骤](#sensor)中的常规 `apply` 命令批准**新**计划。`VIEWER_RECORDED` 表示回执已补齐，无需再次启动。
- `HOLD_UNUSED_SLOT`。只有经独立核实不存在项目、服务、数据、容器（包括已停止的容器）、任务或在途请求后，才可在批准该 `viewer` **新**计划时加上 `--confirm-absent`。`SLOT_HELD` 表示未用的安装目录已移入 `/opt/solo-vps-chart-holds/` 并禁止复用该密钥。请保护此目录。在独立目录创建新配对后再尝试。
- `INSPECT_DISPATCH`、`INSPECT_INSTALL`、`SERVICE_DRIFT` 或 `CHECK_PANEL`。请停止。检查部分创建的项目、服务和任务，保留排查资料。请勿为获取全新计划而删除日志。
- 传感器返回 `INSPECT_UNIT`、`SENSOR_FILES`、`CHECK_COLLECTOR` 或 `SERVICE_DRIFT` 时，请勿手动启动文件不完整的服务。核对 `/opt/solo-vps-sensor/private/intent`、配对文件、源码包、`systemctl show solo-vps-sensor.service` 和安装日志。请勿输出密钥或整个配置文件。启动前写入中断时，常规 `apply` 会停止并等待人工检查。如果无法核验状态，请先隔离这对节点并保留数据，然后在干净主机上准备新传感器。

**要停止发送**，在传感器主机上核实名称和单元文件后执行 `sudo systemctl disable --now solo-vps-sensor.service`。关闭页面时，在面板主机上对照 `/opt/solo-vps-charts/edge/receipt/created` 核实项目与 UUID，仅在 Coolify 中停止该服务。若凭据泄漏，请立即限制页面访问，保留备份并撤销访问权限。重新接入前需要核实状态并使用新的配对。系统不会自动删除服务或轮换密钥。
