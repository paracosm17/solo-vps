# 使用 Solo MCP 部署机器人

**[一个 Coolify 控制面板、独立入口与多台应用服务器](regional.md)** · 调用 `solo_cluster` 查看 CPU、内存和磁盘情况。向 `solo_plan` 指定区域或节点。配置会检查部署目标、Docker 网络和声明的备份区域。通过专用 SSH 通道可连接 NAT 后的服务器。默认仍为单机部署。

请智能体先检查机器人需要什么。如果它使用长轮询，请给出单实例部署计划。准备 Linux 或 WSL 上经过核验的 Solo VPS v2.4.1 完整源码、系统 Python 3.12+ 和支持 stdio 的本地 MCP 客户端。

```bash
bin/solo-vps mcp start --goal poll
bin/solo-vps mcp config
```

没有配置时首条命令返回 `CONNECT_COOLIFY` 和 `authority=NONE`。第二条输出使用绝对路径、不含密钥的 `mcpServers` 配置。将其加入可信客户端，重启后调用 `solo_start`，确认有七个工具。分栏配置时复制 `command` 和 `args` 数组。仅支持 HTTP 时请使用控制端 CLI，不要将 stdio 发布到公网。

## 按任务选择连接

以所需 `goal` 调用 `solo_connections`。智能体可以使用客户端中已经授权的插件。请在服务商处确认所有者和权限范围。Solo 无法安装或限制第三方插件。

| 目标 | 所需连接 |
| --- | --- |
| `setup` | [控制台、SSH 和面板 DNS](setup.md)。安装后由所有者启用 Coolify MCP。 |
| `poll` | 已审核的镜像、出站连接、Coolify 和一个密钥。无需机器人域名或入站端口。 |
| `private-repo` / `ci` | 先检查面板的 GitHub App。[构建](ci-ghcr.md)只选择一个仓库和一个触发方式。 |
| `website` / `webhook` | 手动或通过服务商设置 DNS，检查 HTTPS 和[网站](operations/first-app.md)。验证 Webhook 签名。 |
| `backup` / `nat-link` | 按单独说明[恢复](backups-restic.md)或配置[私有链路](nat-link.md)。 |

默认配置允许为 `poll` 写入。区域配置增加 `site`，可管理端口 8080 上的私有应用。域名和公网 HTTPS 须单独验证。先调用 `solo_start`，再用 `solo_status` 获取实时信息。

## 连接面板并选择目标

仅可写入独立运行的应用主机。执行 `bind` 和每次签名前核验角色，排除并发启动、隔离及恢复状态。服务器 0 标识拓扑。区域及无迁移由所有者声明。请排除 Mini、工作节点和备用节点。

所有者在可信控制端终端运行命令。`~/.local/share/solo-vps/mcp` 以 0700/0600 权限明文存储令牌和变量值，请放在 Git 外。为另一个机器人创建独立的绝对路径，在包括 `config` 的每条命令中使用 `mcp --state /path/to/private/profile`。进程可访问令牌和管理 SSH。请勿让模型以该身份运行 shell、访问文件或使用签名密钥。客户端不可信时只做无凭据的初步检查。

1. 在 4.7.10 或 4.7.13 上启用 [Coolify MCP](https://coolify.io/docs/mcp/setup)，仅允许控制端并创建专用令牌。先用 `read`。启动需要 `deploy`，创建或编辑还需要 `write` 和相应用户权限。排除 `read:sensitive` 和 `*`。REST 可以保持关闭。填写 HTTPS 源地址，省略 `/mcp`、路径和末尾斜杠。保留现有访问保护。
2. 检查面板主机的专用 SSH 别名、固定主机密钥和 `sudo -n /usr/bin/python3 -IB -`。探针仅读取，但权限等同 root。不要为智能体添加此 sudo 规则。仅支持面板本机的 Docker 服务器 0。有多个目标时明确指定 UUID。可见性不足时停止。

绑定前以及每次恢复、修改地址或路由后，请确认 HTTPS 与 SSH 指向同一面板实例。操作期间保持单一路径，禁止负载均衡和故障切换。恢复的数据库可能沿用相同的 UUID 和令牌，自动检查无法区分此类实例。如有疑问，请在签名前停止。

Coolify 必须将本地服务器标记为可达且可用。写入前 Solo 检查同一团队中是否存在该服务器的 SSH 密钥记录。该检查不执行面板的 SSH 登录。签名前请在 Coolify 验证连接。如果任务状态为 `failed`，先解决原因并检查队列，再生成新计划。

```bash
bin/solo-vps mcp connect --panel https://panel.example.com
bin/solo-vps mcp inventory --server "$SERVER" --project "$PROJECT"
```

从第一条回复获取 `SERVER` 和 `PROJECT`，从第二条获取 `DESTINATION` 和 `ENVIRONMENT`。`IMAGE` 为已审核的引用，如 `ghcr.io/example/bot@sha256:` 后接 64 位小写十六进制数。主机 Docker 需有拉取权限。将 `XX` 和 `solo-panel` 换为实际国家代码和 SSH 别名，独立核对部署位置。`OWNER_PUB` 指向所有者单独的 Ed25519 公钥，私钥留在签名设备。

```bash
bin/solo-vps mcp bind --name support-bot --ssh solo-panel --owner-key "$OWNER_PUB" \
  --server "$SERVER" --project "$PROJECT" --environment "$ENVIRONMENT" \
  --destination "$DESTINATION" --region XX --image "$IMAGE" --exclusive
bin/solo-vps mcp secret
bin/solo-vps mcp status
```

`--exclusive` 表示所有者已排除其他消费者、数据迁移、并发部署及 CI 自动触发。在核验完成前保持此条件。绑定现有兼容应用时加 `--app "$APP"`。只在 `secret` 隐藏提示中输入 `BOT_TOKEN`。如需其他名称，绑定时设置 `--variable`。不会替换 Coolify 已有的值。

## 授权一次启动

以 `action=launch` 调用 `solo_plan` 或执行下列命令一次。新计划会替代之前的批准。将返回的 `operation` 赋给 `OP`。

```bash
bin/solo-vps mcp plan --action launch
bin/solo-vps mcp review "$OP"
```

检查目标、绑定、变量名、镜像摘要与来源、步骤、停机风险和恢复方案。通过私密渠道将原始 `~/.local/share/solo-vps/mcp/$OP.json` 传给签名设备。独立检查该文件，勿签署聊天摘要。`OWNER_KEY` 是设备上独立私钥的路径。仅将 `.sig` 传回控制端。

```bash
ssh-keygen -Y sign -f "$OWNER_KEY" -n solo-vps-mcp-application-v1 "$OP.json"
```

在计划生成后 10 分钟内将签名导入控制端。`solo_apply` 和 `solo_operation` 只接受 `operation`，对应终端命令如下。开始前可运行 `bin/solo-vps mcp revoke "$OP"` 撤销。`OPERATION_ACTIVE` 意味着撤销尚未确认。已提交的任务不会被取消。

```bash
bin/solo-vps mcp import-signature "$OP" "$OP.json.sig"
bin/solo-vps mcp apply "$OP"
bin/solo-vps mcp operation "$OP"
```

处于 `WATCH` 时只重复 `operation`。`RUNNING` 确认观察时任务已完成，只有一个新实例且镜像吻合。已保存的回执仅表示历史状态。用 `solo_status` 复查现状。若 `delivery=UNVERIFIED`，请向获准的接收者发送唯一的测试消息并核验回复。重复计划返回 `NO_CHANGE` 表示无需新操作。

### 更新、回滚及响应丢失

只有原面板绑定仍有效时才能确认 `RUNNING` 或 `STOPPED`。如果实例、令牌或权限变化引发 `CHECK_BINDING`，保留待处理记录，核对两个端点及队列后再按下述步骤人工复核。绑定现有应用只保存 UUID。回滚要求本配置曾确认该镜像为 `RUNNING`。出现 `NO_PREVIOUS_IMAGE` 时，请独立核验所需摘要并另建启动计划。

1. 请求 `plan --action stop`，单独签名并等到 `STOPPED`。期间服务会中断。用同一仓库的 `plan --image "$NEW_IMAGE"` 和新的签名更新。回滚时先停止运行版本，再选 `plan --action rollback`。更新失败后先核实上次可用的摘要。回滚仅切换镜像，无法还原应用状态或外部数据。
2. 响应丢失时以原 ID 调用 `solo_operation`。遇到 `RECONCILE_ONLY`，所有者在 Coolify 核查资源、变量、活动和队列，等待之前请求结束，必要时只停止该应用。请勿再次启动。
3. 在私密终端执行 `bin/solo-vps mcp close "$OP"`。核对 `$OP.close.json`，按相同方式签名，并在五分钟内执行 `bin/solo-vps mcp close "$OP" --signature "$OP.close.json.sig"`。`REVIEWED` 只关闭本地记录。重新执行 `status`。

若 `apply` 后出现 `CHECK_HOST_PROBE`、`CHECK_RUNTIME` 或 `CHECK_APPLICATION`，先核实实际状态。通过绑定及回执定位准确 UUID 并检查 Coolify 队列。实例已运行但未通过验证时，由所有者在 Coolify 停止它，确认容器已移除且无活动任务，再执行 `operation`。人工核对后用 `close` 处理未结束记录。若 UUID 不明确请勿停止任何实例。

## 可选的只读检查

```bash
bin/solo-vps mcp provider github --repo "$REPO" --repo-id "$REPO_ID" \
  --workflow "$WORKFLOW_ID" --run "$RUN_ID" --commit "$COMMIT" --branch "$BRANCH"
bin/solo-vps mcp connections --goal ci
bin/solo-vps mcp provider dns --hostname "$HOSTNAME_TO_CHECK" --expected "$ADDRESS"
bin/solo-vps mcp connections --goal website
```

GitHub Actions 使用 `owner/repo`、数字 ID、完整 SHA 及成功 `push` 的分支。私有访问添加 `--private`，仅授予该仓库的 Actions 读取权限。启动时重复已配置的检查。CI 匹配无法单独证明镜像来源。DNS 检查要求一个 A 或 AAAA 值。Cloudflare 请将 `provider dns` 换为 `provider cloudflare`，保留其余参数并添加 `--zone "$ZONE_ID"`，按需加 `--proxied`，使用单个区域的 DNS Read 令牌。这只核对配置记录，请另行检查 HTTPS。两条命令均将设置保存在本地。
