# 选择应用主机

应用应该留在原处、迁移到现有工作节点，还是再购置一台服务器？Advisor 每次比较一个应用的部署方案，列出资源余量、预计月费以及各节点未入选的原因。购买、授权和迁移都由所有者另行决定。

## 先试离线示例

使用已核验的 Solo VPS v2.2.0 完整源码。精简版启动器会返回 `FULL_SOURCE`。以下示例使用 Bash 和 `jq`。演示无需凭据或联网。

```bash
bin/solo-vps advisor demo --json | jq '{reason_code, outcome, recommended, possible_saving, authority}'
```

```json
{
  "reason_code": "SIMULATED",
  "outcome": "REVIEW_MOVE",
  "recommended": "apps",
  "possible_saving": 600,
  "authority": "NONE"
}
```

示例中现有服务器的月费共 32 欧元。应用每月传输 200 GiB，当前主机的套餐仅剩 50 GiB，超出部分每 GiB 收费 0.04 欧元。使用已连接的工作节点每月可节约 6 欧元流量费。入口（4 欧元）、控制器（16 欧元）和工作节点（12 欧元）这三台服务器仍全部计费。再买一台主机时预计总月费为 40 欧元，符合预算，但还没有实测可用性。

## 1. 开始一轮评估

使用只包含一个控制器的最新[节点清单](nodes.md)，给节点和分组取中性别名。将清单原样放在可信工作站的私有目录中，权限为 0600，放在源码目录之外。根据实际位置设置 `REGISTRY`。报告也应保密。散列值只能帮助识别混用的数据，来源仍需由所有者核验。

```bash
set -eu -o pipefail
umask 077
WORK=$(mktemp -d "$HOME"/solo-placement.XXXXXXXX)
STATE="$WORK/solo-advisor"
mkdir -m 700 "$STATE"
REGISTRY="$HOME/.local/share/solo-nodes/registry.json"
bin/solo-vps advisor prepare --registry "$REGISTRY" --json > "$WORK/prepare.json"
jq -e '.request' "$WORK/prepare.json" > "$STATE/request.json"
ROUND=$(jq -er '.round' "$STATE/request.json")
```

事先准备好角色、价格和应用需求。**准备完成后有 15 分钟可用于比较。** 所有主机应同步时间，时间戳使用 UTC Unix 整秒。清单变化或超时后请重新采集数据。不要为了延长时限修改时间戳。

## 2. 测量现有主机

分别通过固定主机密钥的 SSH 会话登录控制器和各应用工作节点。在每台机器上设置相同的 `ROUND`，再以普通用户身份从已核验的源码运行下列命令。

主机需运行 Linux 和 systemd，使用已登记的 Ed25519 主机密钥。`DATA_PARENT` 和 `DOCKER_ROOT` 应指向已存在的数据目录及容器存储目录。每个绝对路径只填写一次，最多八个。单个目录只需一个 `--storage-dir`。使用 `--single-filesystem` 前，请确认数据库、上传文件、镜像和新增层都在同一块本地 ext4 或 XFS 文件系统上。设备不同、软链接、只读目录、远程卷或路径不可用时，采样会停止。遗漏的卷和配额需由运维人员核实。

```bash
bin/solo-vps advisor sample --round "$ROUND" --seconds 30 --json \
  --single-filesystem --storage-dir "$DATA_PARENT" --storage-dir "$DOCKER_ROOT"
```

采样期间会核对启动标识、主机密钥、CPU 集合和文件系统。可以测量 5 到 120 秒。结果给出可用内存和磁盘空间的最低读数，以及各间隔内最低的 CPU 空闲量。一个 CPU 等于 1000 毫核。等待 I/O 和被宿主机占用的时间不计入空闲量。请在典型负载下采样并为突发流量预留资源。短期样本无法代表持续峰值或其他卷的容量。

通过可信会话取回 JSON。例如，把工作节点 `apps` 的响应放在 `$WORK/apps.json`，只提取其中的采样对象。对每台应用主机（包括控制器）使用相应别名重复此步骤。

```bash
jq -e 'select(.reason_code == "SAMPLED") | .sample' "$WORK/apps.json" > "$STATE/sample-apps.json"
```

`$STATE` 目录中只保留权限为 0600 的 `request.json` 和各个 `sample-别名.json`。样本放错位置、清单变化、计数器缺失或混用不同批次都可能导致比较失败。入口主机不参与部署评估，无需采样。

## 3. 核实候选资格

为整个 `panel` 对象选择同一个来源。

- **手动核对**适用于 API 关闭的情况。保留模板中的 `panel.source`、`round` 和 `inventory` 原值。在 Coolify 中检查本地控制器、各工作节点的注册情况、可用性和可达性。把检查时间写入 `observed`，再为 `states` 中的各节点填写 `CONTROLLER`、`REGISTERED`、`UNKNOWN`、`UNAVAILABLE`、`ABSENT` 或 `PENDING`。
- **COOLIFY** 使用控制器上的相同清单和已有的本地 API 权限，单独执行[实时状态检查](nodes.md)。仅把响应中的完整 `advisor` 对象放入 `panel`。未完成注册时不会提供该对象。无需为了计算开启 API 或复制令牌。

实时投影会检查运行中面板的 `SSH_HOST_KEY_CHECKING=enforce`。不指定轮次的普通 `nodes status` 不执行此检查。手动核对时，应独立核实运行时策略和 SSH 密钥。若无法确认，请选择 `UNKNOWN`。

实时查询沿用首次请求的时间。检查节点详情和 SSH 策略后，命令会再次核对成员列表与可用状态。如果结果发生变化，请重新开始一轮采集。两次查询之间的变动可能无法发现。

```bash
bin/solo-vps nodes status --advisor-round "$ROUND" --state "$HOME/.local/share/solo-nodes"
```

分别核验控制器或[工作节点状态](workers.md)、备份覆盖范围、应用兼容性、存储和网络访问以及是否有冲突操作。每台实际应用主机都应在 `reviewed` 中记录检查时间。只有核验通过后才能将 `review` 标为 `READY`。其他值为 `UNKNOWN`、`PENDING`、`PAUSED`、`RETIRED`、`DRIFT` 和 `UNAVAILABLE`。任何能修改输入文件的人都能伪造结果，请只使用可信数据。

## 4. 填入负载和价格

以下为演示中的 `policy`。请使用清单中的实际别名，保留原请求的外层结构和其他字段。

```json
{
  "current": "primary", "clusters": ["blue", "green"], "allow_controller": false,
  "workload": {"cpu_m": 400, "ram_mib": 768, "disk_mib": 4096},
  "resident_in_sample": {"cpu_m": 0, "ram_mib": 0, "disk_mib": 0},
  "growth": {"cpu_m": 100, "ram_mib": 256, "disk_mib": 512},
  "reserve": {"cpu_m": 200, "ram_mib": 512, "disk_mib": 1024},
  "probe": "https", "vantage": "client", "timeout_ms": 1500, "limit_ms": 180,
  "currency": "EUR", "budget": 6000, "transfer_gib": 200, "minimum_saving": 200
}
```

- `current` 是应用所在主机的别名，新应用填 `null`。在 `workload` 中填写参考峰值需求，在 `growth` 中填写预计增长，在 `reserve` 中填写误差及并发负载的预留量。以毫核和 MiB 为单位填入整数。负载和预留量必须为正。将新负载放在控制器上需要 `allow_controller`。
- 如果没有同期的独立应用用量数据，请将 `resident_in_sample` 保持为零。仅填入**此应用**在整个采样期间每种资源占用量的可靠下界。只有当前主机可以抵扣这部分用量，抵扣量不得超过 `workload`。采样器只测量整台主机，无法判断每个应用的用量。与主机容量矛盾时将返回 `SOURCE_CAPACITY_CONFLICT`。
- 例如，主机空闲 400 毫核，应用峰值需要 450 毫核，采样时已占用至少 100 毫核，因此还需 350 毫核。加上增长 10 毫核及预留 100 毫核后，仍缺 60 毫核。没有占用证明时，应按全部 450 毫核计算。请选择有代表性的负载进行采样。`STAY` 无法保证多个应用同时达到峰值时容量依然充足。
- 所有月费只用一种货币，以最小单位的整数表示。每台主机的 `fixed` 包括与该应用位置无关的固定支出及其他已知费用。各候选节点需填写扣除其他流量后剩余的套餐流量 `included_gib` 和每额外 GiB 的价格 `overage`。即使是当前主机，也只扣除其他服务的用量。若套餐为 1000 GiB，其他服务已用 700，应用用量为 200，应填 300。填 100 将重复计算该应用的用量。月费达到 2^53 个最小单位时会返回 `COST_RANGE`。零表示免费，`null` 表示未知。简单计费模型不含阶梯价格或汇率换算。
- 请手动输入价格，逐一核对别名、币种和周期。程序无法识别填错主机的价格。如果其他服务已超出流量配额，请将 `included_gib` 设为 0，并将已有的超额费用计入 `fixed`。网关流量变化、税费和跨区域费用需另行考虑。已就绪节点缺少费率时，即使其空间不足，比较仍可能停止。
- 每个已测节点的 `timing` 包括 `round`、`node`（别名）、`started`、`observed`、`vantage`、`probe`、`timeout_ms` 和 `values`。记录首次开始和最后结束的 Unix 秒数。所有序列必须具有共同的时间区间。在本轮内从相同位置使用新的 HTTPS 连接测量 20 到 1000 次同类请求，核验 TLS、状态码和响应内容。毫秒数向上取整。每次失败或超时均填 `null`。按最近秩法计算成功请求的第 95 百分位。发生任何失败或 p95 超过 `limit_ms` 时均排除该路径。
- 计划中的服务器可通过 `forecast` 提供相同单位的 `total`、`available` 和预估 `p95_ms`。预估费用包含全部已有服务器和新增主机的价格。缺少预测时填 `null`。

## 5. 比较并复核

```bash
bin/solo-vps advisor compare --registry "$REGISTRY" --round "$ROUND" --state "$STATE" --json
```

`compare` 仅读取本地文件。候选主机按月费从低到高、p95 从低到高、最紧张资源的剩余比例从高到低以及别名排序。若当前主机仍满足要求，价格相同或节约额低于 `minimum_saving` 时会建议保留原位置。建议不授予部署权限。

| 结果 | 下一步 |
| --- | --- |
| `STAY` | 按当前假设保留原位置。 |
| `REVIEW_MOVE` 或 `REVIEW_PLACEMENT` | 检查建议主机、迁移风险和一次性费用，另行准备计划。 |
| `NO_FIT` | 查看各项排除原因。计划中的主机始终是 `NOT_PROVISIONED`，入口始终是 `INGRESS_ONLY`。 |
| `REVIEW_EVIDENCE` 或退出码 2 | 结果不完整。补查价格、就绪状态和读数，必要时重新采集。 |

将必要证据保存在私有存储中，评估完成后删除本次创建的临时目录。
