# 检查已有的 Coolify 环境

Solo VPS v1.1 可在本地记录两台服务器的基准并比较后续报告。入口、隧道、证书、应用发布与备份计划仍由原负责人管理。这项实验功能**没有流量或应用的控制权限**。请勿为满足检查条件而重新安装、加入 Mini 或再次恢复管理身份。

在 Linux 上使用经过验证的仓库运行离线示例。无需服务器和凭据。

Linux 需要系统 Python 3.12 或更高版本以及 `python3-yaml`。

```bash
bin/solo-vps fleet demo
```

`SIMULATED` 表示模拟数据。检查 `reason_code`、`gaps`、`live_probe` 和 `authority`。退出码为 2 时停止。使用 Git、Coolify 和运行状态目录之外的绝对路径，目录权限为 0700，普通文件为 0600，禁止链接。对于需要 `--approve-plan` 的命令，请审阅计划，将本次 `plan_id` 赋给对应变量。计划哈希不授予权限。

## 1. 先保存管理记录

已验证的环境为 **Ubuntu 24.04 amd64**、恢复过的 v0.5.0、历史 `state` 和活动 `state-recovered`，具有 4.7.11 的恢复凭据及后续 Stable 补丁凭据（测试版本 4.7.13）。还需要向导生成的标准配置、匹配的 Sentinel URL、无注释的 Ed25519 公钥、已验证的回环 SSH 主机密钥、健康的运行镜像与原始 root 代码。保留两份注册信息、首次迁移证据并单独保护凭据和依赖项。发现不一致时停止，切勿为通过检查而修改原文件。

1. 在独立设备上生成 age 密钥并保留私钥。在主机上设置已验证的公钥接收者 `AGE_RECIPIENT`。安装 age 并使用完整、已验证的 v1.5.0 源码。
2. 以 root 创建私有目录 `/root/material/sources` 和 `/root/solo-custody`。`/root/material/toolchain.json` 只包含两个字符串字段，`root_commit` 为原始 root 仓库的完整提交号，`ansible_core` 为准确版本。对 root 和两份注册记录中的每个不同版本，使用检出到相应提交的完整可信仓库。即使在线仓库是浅克隆，也要从完整仓库创建归档。设置 umask 077，执行 `git bundle create "/root/material/sources/$(git rev-parse HEAD).bundle" HEAD`。输入总量上限 48 MiB。
3. 与各方协调暂停写操作，包括旧版 CLI、部署、证书续期、备份和定时任务。确认没有未完成的操作。`--paused` 表示已由操作者完成协调，工具不会暂停外部程序。以下命令在应用主机上执行。

仅从经过验证、由 root 拥有的 v1.5.0 仓库运行特权命令。请将 `--stable` 示例替换为原始、未更改的 root 仓库的绝对路径。向导中的存储示例地址不指定服务商。

```bash
umask 077
sudo bin/solo-vps custody collect --admin ops --paused \
  --stable /root/solo-vps --material /root/material \
  --recipient "$AGE_RECIPIENT" --archive /root/solo-custody/g1.age
```

将密文交给独立的备份系统，通过可信的独立渠道确认返回的 SHA-256。保持原有计划和保留规则。在禁止外发的隔离设备上取回**同一快照**，从可信记录设置 `TRUSTED_SHA256`。使用全新目标。

```bash
bin/solo-vps custody restore --archive "$HOME/solo-custody/g1.age" \
  --identity "$HOME/keys/recovery.agekey" --sha256 "$TRUSTED_SHA256" \
  --into "$HOME/solo-custody/g1"
bin/solo-vps custody check --tree "$HOME/solo-custody/g1"
```

`METADATA_RESTORED` 只确认管理文件。每个 Git 归档都要在独立的空离线仓库中执行 `git bundle verify`，获取 `HEAD`，比较提交号，运行 `git fsck` 并检出代码，切勿执行它。另行检查应用数据和密钥。不要向运行中的服务器复制机器身份、旧授权和主机绑定。崩溃后 `.incomplete-*` 可能包含明文元数据。请隔离该目录并从备份任务中排除，确认写操作停止后换新名称重试。

## 2. 离线比较负责人提供的报告

以下为练习。处理真实报告时使用**独立空目录**，以可信来源交付的文件代替 sample 命令。不得把样例标为实测结果。

```bash
umask 077
WORK=$(mktemp -d "$HOME/observe.XXXXXXXX")
STATE=$WORK/solo-observer
REPORT=$WORK/solo-exports/g1.json
mkdir "$STATE" "$WORK/solo-inputs" "$WORK/solo-exports"
bin/solo-vps fleet sample --into "$WORK/solo-inputs"
bin/solo-vps fleet export --inputs "$WORK/solo-inputs" --out "$REPORT"
bin/solo-vps fleet plan --summary "$REPORT"
```

四个文件展示 `solo-vps.fleet-input.v1` 格式。`inventory.json`、`routes.json`、`backups.json` 和 `operations.json` 必须来自同一已验证批次，来源为 `REPORTED`。为兼容状态读取器，以原管理员运行 `bin/solo-vps reader identity` 获取私有 pair 值。批次标记为 64 位小写十六进制字符串。使用 Unix 秒，数据不得超过 900 秒或来自未来。

- 从**独立的**路由清单计算预期数量和 `scripts.fleet_evidence.route_summary(expected_rows)["policy"]`。比较透传、访客、单层通配符、入口例外、面板、Webhook 及资源规则。包括全部七个计数，允许零。私有名称和路径使用一致的别名，禁止提供密钥。
- 单层通配符的公开预览使用 `one_label_public`，需要票据的验收窗口使用 `one_label_tickets`。在独立清单中记录每个别名的策略。另行检查票据过期和撤销发布。
- 所有 11 类备份都需提供一致的快照、外部副本和隔离恢复标识。必须在 24 小时有效期内验证同一版本的恢复。缺失、配额用尽和失败都会阻止接受。Solo VPS 检查一致性，报告来源和实际恢复由负责人验证。
- 另行协调其他写入者。本地观察不会锁定外部工具。精简报告也要保密。

```bash
bin/solo-vps fleet accept --summary "$REPORT" --state "$STATE" --approve-plan "$PLAN_ID"
bin/solo-vps fleet status --summary "$REPORT" --state "$STATE"
```

接受后只写入本地凭据。状态仅对应**所提供的文件**。时间下限固定在首次接受时。如果之后出现失败，900 秒内的旧成功报告仍可能被接受。独立确认预期批次和报告哈希。遇到 `BASELINE_DRIFT`、`DRIFT`、`STALE` 或 `INCOMPLETE` 时联系相应负责人。

请单独核对每个应用的镜像版本，基准不会比较它们。

## 3. 比较在线状态读取器

获得主机访问授权后，以原普通管理员身份操作。在克隆前设置 umask 077，使用主目录内干净完整的 Git 仓库。将已验证的 v1.5.0 提交号赋给 `PIN`。保留原活动仓库和 Ansible 环境。使用真实且已接受的报告。**计划和状态也会通过回环 SSH 运行 Ansible。** 实验室选项 `--lab` 接受模拟报告，但仍使用真实 SSH。

报告和观察目录应归同一管理员所有。`versions.reader` 指原始注册，选择后仍为 `0.5.0`。报告有效期为 900 秒，副本有效期从创建快照起算 24 小时。

```bash
bin/solo-vps reader plan --summary "$REPORT" --state "$STATE" --commit "$PIN"
bin/solo-vps reader select --summary "$REPORT" --state "$STATE" --commit "$PIN" --approve-plan "$READER_PLAN"
bin/solo-vps reader status --summary "$REPORT" --state "$STATE" --commit "$PIN"
```

程序在同一恢复注册记录上比较 v0.5.0 和指定读取器。四项检查必须通过，单独的审计仍跳过。选择只影响 `reader status`，范围为 `STATUS_ONLY`。默认命令、root 更新、SSH 绑定和注册信息保持不变。此步骤无法独立确认 root 版本和路由健康。

## 4. 在每台主机上留下指引

这是需要单独批准的可选写入。应用主机使用 `origin`，入口使用 `edge`。写入前核对管理员和每个计划。

```bash
sudo bin/solo-vps fleet guide-plan --admin ops --role origin
sudo bin/solo-vps fleet guide-publish --admin ops --role origin --approve-plan "$GUIDE_PLAN"
sudo bin/solo-vps fleet guide-link-plan --admin ops --role origin
sudo bin/solo-vps fleet guide-link --admin ops --role origin --approve-plan "$LINK_PLAN"
bin/solo-vps inspect --json
```

智能体无需交互登录即可读取 `/etc/solo-vps/AGENTS.md` 和 `/etc/solo-vps/INFRA.md`。主目录指引为可选项，保留用户文件。如出现 `POINTER_MISSING` 或只完成部分指引，重新执行 `guide-link-plan` 并审阅剩余更改。冲突交由负责人处理。其他智能体可能忽略这些文件，文件不授予权限。完全回到先前状态时可能再次得到相同计划。

## 5. 撤销本地注册

未选择读取器时跳过 reader 步骤。每次删除都需要独立审阅计划。

```bash
bin/solo-vps reader rollback-plan --state "$STATE"
bin/solo-vps reader rollback --state "$STATE" --approve-plan "$ROLLBACK_PLAN"
bin/solo-vps fleet forget-plan --state "$STATE"
bin/solo-vps fleet forget --state "$STATE" --approve-plan "$FORGET_PLAN"
```

在每台已发布指引的主机上运行 `fleet guide-remove-plan`，再使用相同管理员和角色以及本次 `--approve-plan` 执行 `fleet guide-remove`。仅能移除未经修改的受管指引。主目录指引会保留，可能指向已移除的文件，请手动核对。备份及导出文件遵循原保留策略。

请使用原始代码完成或恢复待处理的 Stable 操作。更换控制器可能导致 `PLAN_CHANGED`。要回退已安装的 v4 CLI，请用**新版** bootstrap 指定已验证的旧标签和提交号。旧版 bootstrap 无法识别 v4。
