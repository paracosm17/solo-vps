# 单个 Coolify 面板与多台服务器

区域部署为实验功能。完整生命周期使用模拟面板验证（V2）。SSH 和 Coolify 4.7.13 应用创建分别通过隔离测试（V3）。生产节点的端到端部署尚未验证。

先用一个不含数据的临时应用。所有者选择区域和允许的节点，智能体报告实际容量并提出计划。每次应用变更都需所有者单独签名。唯一受信任的面板拥有各节点 Docker 管理权限。

## 1. 准备主机

在可信 Linux 电脑上使用完整且已验证的 Solo VPS v2.4.1 源码。默认单机、[私有工作节点](workers.md)与 [TLS 链路](nat-link.md) 保留既有要求。区域配置连接已准备就绪的服务器。不要在现有主机上运行单机安装程序。

- 一个 ingress 负责公网域名和 TLS，不设置 Docker 目标。面板和 SSH 与公开站点路由分开。切换前验证 SNI、Host、证书以及陌生域名被拒绝。

- 一个 controller 运行 Coolify 4.7.13，保留本机服务器 0。限制面板访问，启用 MCP 并将 SSH 主机密钥校验设为 `enforce`。将控制节点排除在应用策略之外可实现专用管理，也可显式允许轻量应用。

- 每台 application 主机需准备 Docker、Coolify 的 deployment 或显式指定的 both 角色和独立 SSH 管理密钥。direct 使用私有 IPv4，nat 先配置下述链路。应用节点不得持有面板或其他节点的管理凭据。独立核对主机密钥，在 Coolify 中验证连接，检查 Docker、容量限制和恢复。

Solo MCP 默认要求 `deployment`。如果已有主机还负责从 Git 构建其他项目，请在 Coolify 中显式保存 `both`，并在目录的 `application` 节点对象中设置 `"server_role":"both"`。当字段为空时，Coolify 可能默认显示 `both`。此默认值和 `build` 角色均无法通过验证。

更改目录前，请先用原版本完成未结束的操作。创建独立配置并重新绑定。签名前检查新计划中的 `observation.server_role` 和 `source_build=false`。Solo MCP 运行按摘要锁定的现成镜像。请另行检查 Git 构建的隔离、源代码可信度和容量。操作期间暂停其他构建。专用 worker 注册仍使用 `deployment` 角色。在整个操作期间保持角色和主机设置不变，包括最后一次检查到向面板发送请求之间的时间。

## 2. 连接 NAT 后的节点

控制端需有可达的 TCP SSH 入口，NAT 后可使用服务商映射的端口。为面板设置独立可信网桥和固定 IP。每个对端分配不同的网桥地址、端口和仅转发用户。租户容器不能连接该网桥。下文地址及标识均为示例。

```json
{"gateway":"control.example.org","ssh_port":2222,"login":"solo-peer-east","listen":31001,"target":22,"bind":"10.42.0.1","panel_ip":"10.42.0.5","interface":"br-panel"}
```

在两端独立目录 `D=/etc/solo-vps/east` 放置 `link.json`。添加 ED25519 公钥 `client.pub` 用于转发，`worker.pub` 用于应用主机。将唯一已校验的入口记录 `solo-entry ssh-ed25519 BASE64` 写入 `known_hosts`。仅发送端持有专用私钥 `identity`，权限 0600。只有管理员可修改配置，服务用户只读各自所需文件。以配置所有者身份执行命令。将已验证的源码放在 root 管理的 `/opt/solo-vps`。

```sh
D=/etc/solo-vps/east
bin/solo-vps nat-link plan "$D"
bin/solo-vps nat-link policy "$D" --expect "$PIN"
bin/solo-vps nat-link key "$D" --expect "$PIN"
bin/solo-vps nat-link firewall "$D" --expect "$PIN"
bin/solo-vps nat-link relay-unit "$D" --expect "$PIN"
bin/solo-vps nat-link unit "$D" --expect "$PIN"
```

比较两端 plan 摘要并设置 `PIN`。安装前检查输出。先在控制端应用独立 nft 表，再配置 Match 和 AuthorizedKeysFile 公钥。检查 `sshd -t`、`sshd -T -C`、仅回环 PermitListen 和其他端口拒绝。保留应急入口。控制端以独立用户 `solo-relay` 运行 relay-unit，应用端以 `solo-peer-east` 运行 unit。开机启动服务前先恢复规则。这些命令只生成文件。

先验证私网可达性。前置 nft accept 无法覆盖后续 DROP。保留 UFW 和默认拒绝策略。必要时单独批准限定接口、来源 panel_ip、目标 bind 和 TCP 端口 listen 的 INPUT 例外。验证其他来源被拒绝，重新审计，停用时撤销该例外。此例外与单机 VPS 默认审计的兼容性尚未验证。

```sh
bin/solo-vps nat-link check "$D" --expect "$PIN"
```

控制端应返回 SSH_HOST_KEY_SEEN。此检查仅读取所声明的公钥。应用操作前，MCP 还会从面板使用固定的主机密钥建立新的认证 SSH 会话并运行 true。在 Coolify 中填写 bind 和 listen。验证面板登录、中断、systemd 恢复及其他地址拒绝。停用时先停止两个专用服务，撤销密钥，确认两个监听端口均消失且新连接失败，再删除自己的规则。保留管理 SSH。

## 3. 声明部署策略

在 Git 外使用权限 0700 的目录和 0600 的文件。替换为准确的 SSH 别名、无注释主机公钥、面板 UUID、Docker 网桥名称和完整 ID。key_sha256 为 Coolify PrivateKey 的 fingerprint 字段文本的 SHA-256。不要加入面板凭据。

```json
{
  "schema":"solo-vps.regional.v1","team":0,
  "nodes":{
    "edge":{"role":"ingress","region":"AA","host_key":"EDGE_PUBLIC"},
    "panel":{"role":"controller","region":"AA","host_key":"PANEL_PUBLIC",
      "server":"server01","destination":"local001",
      "networks":{"local001":{"name":"coolify","id":"LOCAL_ID"}}},
    "east":{"role":"application","region":"AA","host_key":"EAST_PUBLIC",
      "server":"server02","destination":"apps0001","key":"key00002","key_sha256":"FINGERPRINT_HASH",
      "networks":{"apps0001":{"name":"private-east","id":"EAST_ID"}},
      "transport":"nat","ip":"10.42.0.1","port":31001,"login":"root",
      "relay":{"login":"solo-peer-east","interface":"br-panel","panel_ip":"10.42.0.5"}}
  },
  "stores":{"archive":"AA"},
  "policies":{"demo-site":{"mode":"site","nodes":["east"],"regions":["AA"],
    "store":"archive","backup_regions":["AA"]}}
}
```

直连私网使用 transport=direct，省略 relay。多个目标时，在 extra_destinations 列出其他 UUID，并将全部目标加入 networks。相关策略必须设置 destinations，逐一将允许的别名映射到一个 UUID。同一服务器的各目标必须使用不同网络。poll 应用需要一个密钥。managed 仅用于迁移映射。区域和存储由所有者声明。接收数据前单独确认位置、加密、计划及[恢复](backups-restic.md)。报告的 backup_verified 保持 false。

## 4. 连接 MCP

核对 SSH 别名及包括代理在内的完整客户端配置。面板和 Docker 检查需授予可信 Python sudo 权限，等同 root。入口指标只需普通用户。每个应用使用新的状态目录 S。在终端输入面板令牌。URL 用于标识面板，区域 MCP 通过固定主机密钥的 SSH 在面板容器内执行。使用经审核的镜像，例如 registry.example.org/team/site@sha256 加完整摘要。

```sh
umask 077
S="$HOME/.local/share/solo-vps/region-demo"
bin/solo-vps mcp --state "$S" cluster --file "$CATALOG"
bin/solo-vps mcp --state "$S" connect --panel https://panel.example.org --ssh-config "$CONFIG"
bin/solo-vps mcp --state "$S" cluster --live --workload demo-site
bin/solo-vps mcp --state "$S" bind --name demo-site --region AA --node east --ssh panel \
  --owner-key "$OWNER_PUB" --image "$IMAGE" --exclusive --project "$PROJECT" --environment "$ENVIRONMENT"
bin/solo-vps mcp --state "$S" config
bin/solo-vps mcp --state "$S" plan --action launch --region AA --node east
```

让智能体调用 solo_start、solo_cluster 和 solo_plan。PARTIAL 表示有数据不可用或已过期。指定 region，出现多个候选时还需给出 node。切换已绑定节点须走迁移流程。使用相同的 `--state` 按 [MCP 指南](mcp.md) 签名并观察。站点在内网监听 8080。验证响应、准备入口 TLS 后再接入公开路由。测试镜像回退，另行恢复数据库结构及文件。

## 5. 检查控制器迁移

[Coolify 服务器迁移](https://coolify.io/docs/core/infrastructure/servers/server-transfer) 不支持 localhost。保留原主机作为今后的应用节点。在隔离环境恢复加密备份。在同版本新面板重建目标和停用状态的资源。另行核对密钥、项目、空环境、Git 源、域名、服务、卷、计划及任务。保留 id=0。每组数据只能有一个写入方。停止原触发器和写入，排空队列，核对最终增量。旧面板仍可读时采集 before。采集 after 时应包含完整目标清单并移除临时应用。

```sh
bin/solo-vps mcp --state "$S" handoff before --source east
bin/solo-vps mcp --state "$S" handoff after
bin/solo-vps mcp --state "$S" handoff verify
```

before.json 与 after.json 按项目、环境、类别和名称标识资源。在 source-manifest.json 和 restore-manifest.json 中为每个资源键分别记录一致性原始导出与恢复导出的 SHA-256。文件放在 S 中，权限 0600。在 handoff.json 中替换 KEY 和下列摘要。使用 `scripts.mcp_store.digest` 计算 JSON 摘要。files 为 source-manifest 映射的摘要。如实填写 old_fenced 和 new_writes，两者均由操作员确认。

```json
{"schema":"solo-vps.handoff.v1","before":"BEFORE_HASH","after":"AFTER_HASH",
 "catalog":"CATALOG_HASH","files":"MANIFEST_HASH","old_fenced":true,"new_writes":false,
 "placements":{"KEY":{"node":"east","policy":"demo-site","destination":"apps0001"}}}
```

超过 15 分钟或修正目标后，使用 `--round retry` 重做 after 和 verify，并提供新的 after-retry.json、handoff-retry.json 与 restore-manifest-retry.json。比较包含清单、部分版本字段及部署目标，拒绝在同一节点合并或拆分网络。INVENTORIES_MATCH 不授权也不切换路由。新端写入前，先停止新端再恢复原端。写入后须先核对数据库、文件和队列。重复恢复、入口及外部响应检查。

### 移交控制器时保留一个试点站点

在 `before` 之前，在工作站上采集目标面板的完整清单。此时只有本地服务器、一台远程应用主机 (`east`) 和该主机上的一个站点。请单独保存返回的 SHA-256。也可使用此前同样检查所得的原始 `inventory` 文件和独立保存的校验值。

```sh
bin/solo-vps mcp --state "$S" handoff pilot
```

在最终验证时，将 `inventory-pilot.json` 原样放入完整配置的私有目录，文件权限为 0600。在目录中为原主机添加第二台远程应用服务器，例如 `west`。按上述顺序执行 `before --source west` 和 `after`。两个面板各自保留本地服务器。目标面板实例发生变化时验证会停止。

在 `preserve.json` 中保留 `handoff.json` 的所有字段，将 schema 设为 `solo-vps.handoff.v2` 并添加以下顶层字段。请替换为单独保存的文件校验值、`resources` 中的唯一键、节点名及其允许的 `site` 策略。`placements` 和两份清单仅包含待迁移资源。

```json
{"pilot":{"sha256":"PILOT_SHA256","key":"SITE_KEY","node":"east","policy":"demo-site"}}
```

将保存的校验值赋给 `PIN`。使用 `--round retry` 重试时，准备 `preserve-retry.json` 和本轮的新文件。保留原始清单和相同的校验值。

```sh
bin/solo-vps mcp --state "$S" handoff verify --pilot-sha256 "$PIN"
```

`INVENTORIES_MATCH_WITH_PILOT` 报告待迁移数 (`count`)、保留的一个资源 (`preserved`) 和总数 (`after_total`)。检查站点键、UUID、`shape` 版本指纹、服务器、目标和网络名。其他新增项会使验证停止。另行核对数据、设置、站点可用性和写入隔离。此结果不授权切换。省略该选项时仍要求资源集合完全相同。

校验值仅覆盖一个预先记录的资源。站点策略由操作员声明。请独立确认应用类型、策略绑定、主机 SSH 密钥和原始 Docker network ID。存在试点文件时必须提供 PIN 才能验证。
