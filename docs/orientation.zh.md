# 新代理的第一次运维会话

在有完整源码的可信控制端运行 `bin/solo-vps mcp start --goal setup`。请参阅 [Solo MCP 指南](mcp.md)，仅选择所需的连接。安装后若要部署轮询机器人，先以 `goal=poll` 调用 `solo_start`，再调用 `solo_status`。如需跨 NAT 连接，请选择 `goal=nat-link`。不要在聊天中索取凭据。更改之前将计划交给所有者审核。响应丢失时请使用 `solo_operation`。 · [NAT 私有链路](nat-link.md)

初次登录陌生的服务器时，你可能需要知道哪台机器运行 Coolify、谁负责网络、取得凭据前可以检查什么。从普通账户和受信任的 Solo VPS 客户端开始。

使用 `solo-vps agent --task charts` 查看 [CPU 和内存历史](charts.md)的后续步骤。收到 `LOCAL_CHARTS`、`SENDING`、`RECEIVING` 或 `CHARTS_VERIFIED` 后，另行验证备份。代理响应不授予写入权限。

## 一分钟示例

`--help` 默认显示俄语。可以为单次调用将 `SOLO_VPS_LANG` 设置为 `zh-CN`、`ru` 或 `en`。

```bash
SOLO_VPS_LANG=zh-CN bin/solo-vps agent --help
```

命令名称、JSON 字段、原因代码和机器响应中的链接不随语言改变。可在指南顶部菜单中切换语言。

在已核验的源码目录中运行以下命令。示例完全离线，无需凭据。节点清单演示使用 Linux 的系统 Python 3.12 或更新版本和 `python3-yaml`。

```bash
bin/solo-vps agent
bin/solo-vps agent --task worker
bin/solo-vps nodes demo | bin/solo-vps agent --result -
```

第一条命令列出可用的任务和指南位置。第二条命令显示部署工作节点的负责人及首项检查。第三条命令把虚构的节点清单传给代理。以下是部分输出。

```json
{
  "task": "nodes",
  "source_reason": "SIMULATED",
  "source_request_ok": true,
  "simulated": true,
  "check": "REVIEW_SAMPLE",
  "inventory": {
    "groups": 2,
    "controller": 1,
    "worker": 1,
    "ingress": 1,
    "planned": 1,
    "registered_workers": null,
    "absent_workers": null,
    "panel_unavailable": null,
    "pending": null
  },
  "authority": "NONE",
  "runtime": "UNKNOWN"
}
```

两个组共用一个控制器。清单还声明了一个工作节点、一个专用入口和一台计划中的主机。示例未连接 Coolify，已注册工作节点数显示为 `null`，含义是未知。在 `nodes status` 结果中，`panel_unavailable` 统计面板标记为不可用或无法连接的服务器。`absent_workers` 统计已在清单声明、但面板中还没有记录的工作节点。在申请重新添加前，先与负责人核对注册状态。不要在入口上部署应用。

## 确认机器的职责

在服务器上使用已安装且受信任的客户端。如果使用完整源码，请把 `solo-vps` 替换为 `bin/solo-vps`。

```bash
solo-vps agent --here
```

客户端核对本机受保护的 `/etc/solo-vps/AGENTS.md` 和 `/etc/solo-vps/INFRA.md` 是否与已知模板一致。此时不会查询服务。看到 `LOCAL_GUIDE` 后请阅读两个文件。指南版本可以早于客户端。主目录中的 `AGENTS.md` 可能包含指向它们的提示。第三方代理可能忽略这些文件。

| 本地结果 | 下一步由谁检查 |
| --- | --- |
| `single` | 控制器负责人核对[注册、状态和上次报告](operations/status-and-logs.md)。另外通过 [Coolify 节点清单](nodes.md) 核实工作节点。 |
| `worker` | 管理员核对[节点身份和状态](workers.md)，面板负责人确认注册。 |
| `ingress`、`prod`、`standby` | [Mini](mini.md) 负责人核实整个成员列表。`REPLACEMENT_READY` 仍要求保持入口私有。 |
| `external-edge`、`external-origin` | 外部运维人员负责网络和访问。[观察模式](existing.md) 保留现有责任划分。 |
| `GUIDE_MISSING`、`GUIDE_CONFLICT` | 停止操作，保留文件并向管理员核实负责人。缺少指南无法证明机器为空。 |

## 读取一份结果

请所有者提供允许查看的命令标准输出，在私有目录中保存。从标准输入传入一个不超过 65,536 字节的 JSON 文档。禁止提交注册文件、原始日志、备份和密钥。解析无需网络。

```bash
solo-vps agent --result - < response.json
```

响应使用 `solo-vps.orientation.v1`。客户端的 `request_ok` 表示解析是否成功。看到 `SNAPSHOT_ONLY` 后，还需查看 `source_request_ok`、`source_reason` 和 `check`。报告时应保留原始请求的失败状态。来源真实性、当前健康度和时效性都未知。`help_argv` 仅包含帮助命令或 `null`。不要自动执行结果中的任何内容。

客户端检查响应格式和主要字段的一致性。放置计算和所有者检查单独执行。遇到 `OUTCOME_UNKNOWN` 或丢失注册日志时，`inventory` 为 `null`。管理员应先核对 Coolify 中的服务器和两份本地凭据，再考虑重试。单机可使用 `diagnose --brief` 的简短输出或包含 `node_guide` 的完整 `status --json`。后者在返回 `OK` 时必须包含四项主机检查，并明确跳过 `audit`。保存的 `FRESH` 仅反映当时的检查。

可读取 `diagnose --brief` 的检查摘要、`nodes demo`、`nodes list`、无扩展字段的 `nodes status`、[观察器演示和状态](existing.md) 以及 [Advisor 比较或演示](advisor.md)。需要实时结果时，应由已注册控制器的负责人获取。对于受支持的[维护](maintenance.md)、[授权](delegation.md)、[迁移](portable.md)和[重建](rebuild.md)结果，还可[查看详情](receipts.md)。

负责人还可提供 `worker status` 或 `mini status` 的 JSON 输出。这两条状态命令都会连接服务器。只有读取已保存的结果时才全程离线。若原始结果无法区分测试环境和真实部署，输出会包含 `simulated: null`。普通单机状态也属于这种情况。`false` 仅反映文件中的声明，读取器无法验证其真实性。

- 在 `worker` 中，`phase` 是已记录的阶段。若 `pending` 非空，说明下一阶段尚未完成。请保留回执，由管理员检查主机。`READY` 表示主机准备就绪。面板注册和备份仍需相应负责人确认。请一并传达说明文件指针冲突和重启提示。
- 在 `mini` 中，将 `completed` 与 `total` 比较。若 `prod_only: true`，只有应用主机报告了未完成的操作。请恢复连接并核对**两台**主机。即使所有步骤已完成，回执也不授予修改路由的权限。操作中断或证书变更后应由负责人重新检查。

若 `worker` 或 `mini` 为 `null`，结果只说明失败原因，无法确认阶段。请保留 `source_reason` 并重新核验相关主机。

```bash
solo-vps diagnose --brief --result - < response.json
```

请保留 `--result -`。省略该参数的诊断可能连接服务器。架构不受支持、字段矛盾或输出不完整时，`CHECK_RECEIPT` 表示需要查看原始证据。请勿修改证据以通过检查。处于 `PRIVATE_VERIFIED` 时保持隔离。若安装结果未知，请勿重试安装。

<a id="v190"></a>

## 运维技能与从 v2.0.0 过渡

从 [v2.4.0 发布页](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.0) 下载 `solo-vps-operator.zip` 和 `solo-vps-operator.zip.sha256` 到新目录。核对发布来源和校验和，然后列出压缩包内容。

```bash
sha256sum -c solo-vps-operator.zip.sha256
unzip -Z1 solo-vps-operator.zip
```

压缩包中含有指南 `solo-vps-operator/SKILL.md`、Apache-2.0 许可证 `LICENSE`、`LICENSES/Apache-2.0.txt`、补充授权 `LICENSES/Solo-VPS-grant.md`和 `RELEASE.txt`。阅读后按客户端说明导入，保留已安装的版本。空白 VPS 的首次安装使用[单独的技能](agents.md)。管理员可以另行[授予一个签名任务](delegation.md)。安装技能本身不授予权限。

使用原版本完成所有进行中的操作，包括 Mini 和工作节点的任务。保留准确的提交、两份已核实的源码、注册记录、SSH 主机密钥指纹和经过恢复测试的备份。请先确定要更新的对象。

1. **仅更新已安装的客户端。** 按照 [GitHub 仓库迁移说明](command-reference.md#github-owner)操作。运行 `~/.local/bin/solo-vps agent` 检查。启动器保留原注册记录。迁移后请使用 v2.4.0 下载。1.9 版本使用 `diagnose --brief --result -`。
2. **更新普通控制端注册指向的源码。** 旧目录保留在原处。从完整的 v2.4.0 源码运行 [`maintenance plan solo` 和 `maintenance apply solo`](maintenance.md#select-source)。回退启动器前，请先恢复使用原 Git 地址的 v2.0.0、v2.1.0 或 v2.1.1 注册记录。为此，仍用 v2.4.0 工具指定原路径，重新制定并批准计划。对于已恢复的安装，按[读取器选择流程](existing.md)操作。

若显示 `COMPACT_OR_PARTIAL`，执行 `full_source_tasks` 中的任务需要完整且已验证的源码。`SOURCE` 也只表明文件存在。两种操作都会保留应用和数据库的更改。
