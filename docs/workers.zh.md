# 部署节点

用同一个 Coolify 面板管理多台应用服务器。此可选流程需要一台**全新的 amd64 服务器（Ubuntu 26.04、Ubuntu 24.04 或 Debian 13）**、独立的管理通道、现有的私有 IPv4 网络以及可信的 Linux 控制端。[服务器清单](nodes.md)记录各台机器所属的组。已有的网关、Mini 成员和应用服务器应保持原有用途。

## 生成计划之前

更改主机前确认已有 **Coolify 4.7.13**，并满足[注册条件](nodes.md)，包括 `SSH_HOST_KEY_CHECKING=enforce`。默认 Reviewed 安装的是 4.7.10，无法通过此集成注册节点。准备节点时不要切换更新通道或重启生产面板。

排除启动时重新加载或清空 nftables 的其他任务。如果系统 `nftables.service` 正在运行或已启用，Solo VPS 会拒绝操作并保留服务原状。首次登录使用独立的 Ed25519 密钥。主机的操作记录绑定首次登录密钥的公钥指纹，直至加固完成。保留原文件直到 `READY`。

在完整且经过核验的 v2.2.0 源码目录中操作。已安装的精简版命令会返回 `FULL_SOURCE`。确认可以通过服务商的独立控制台恢复访问，并保持控制台打开。确认机器专用且空闲，服务商的初始化已结束，没有其他管理员或自动任务会修改机器。计划通过固定主机密钥的 SSH 连接检查目标。可用 `nodes demo` 和 `nodes list` 离线查看清单。

- 首次使用密钥通过来宾系统的 22 端口以 root 登录。外部端口映射可使用不同的端口。保留密钥和控制台直至 `secure` 成功。使用标准 sshd 配置，不添加额外的 Include 或 Match 规则。
- 使用独立的物理或虚拟网卡直连面板所在的私有网络。网络隔离和来源地址的真实性由所有者负责。此配置不支持在节点上运行 VPN 端点、已有的防火墙、定制转发、应用公网端口或多用途主机。入站策略允许管理 SSH、指定的私有部署入口、响应流量、DHCP 和 ICMP。来自 Docker 网桥以外的新转发连接会被拒绝。
- 准备四把不同的 Ed25519 公钥。在独立控制台中核验主机密钥。个人私钥保留在自己的工作站，部署私钥仅放在 Coolify 中。部署密钥在此节点拥有 root 权限，禁止跨主机复用。

```bash
umask 077
make runtime-tools
w="$HOME/platform/blue/apps/solo-worker"
mkdir -m 700 -p "$w"
```

在可信控制端将初始 root 登录密钥放到 `$w/bootstrap`，独立的自动化登录密钥放到 `$w/admin`。两个文件均须由操作员持有，权限设为 0600，并且能在不使用 SSH 代理的批处理模式下登录。创建权限为 0600 的 `$w/worker.json`。将示例替换为已核验的值。公钥只含类型和密钥值，不含注释。每台机器使用独立目录，放在 Git 仓库、安装状态和源码目录之外。

```json
{
  "schema": "solo-vps.worker.v1",
  "name": "apps",
  "cluster": "blue",
  "role": "worker",
  "connect_host": "192.0.2.20",
  "connect_port": 22,
  "ip": "10.23.0.5",
  "peer": "10.23.0.4",
  "interface": "ens7",
  "port": 2222,
  "ssh_host_key": "ssh-ed25519 <verified-host-key>",
  "admin_key": "ssh-ed25519 <controller-public-key>",
  "human_key": "ssh-ed25519 <human-public-key>",
  "panel_key": "ssh-ed25519 <dedicated-coolify-public-key>"
}
```

**兼容性。** 示例 `solo-vps.worker.v1` 仅代表 Ubuntu 24.04 amd64。保留现有注册的原始格式。请使用原版本完成未结束的操作。

新节点请设置 `"schema": "solo-vps.worker.v2"`，在 `schema` 同级添加 `system`。Debian 使用 `"system": "debian-13-amd64"`，Ubuntu 使用 `ubuntu-26.04-amd64` 或 `ubuntu-24.04-amd64`。计划和成员绑定都包括这两个字段。系统不匹配时停止。替换节点时，请使用新名称、新密钥，并按下文退役原节点。

## 准备和加固

逐条执行命令。核验具体机器和操作后，将返回的 `plan_id` 赋给对应的变量。`--exclusive` 和 `--console` 表示已完成相关检查。计划编号本身不授予操作权限。

```bash
bin/solo-vps worker prepare-plan --state "$w"
bin/solo-vps worker prepare --state "$w" --exclusive --console --approve-plan "$prepare_id"
```

出现 `PREPARED` 后，从独立的个人工作站用个人密钥以 `ops` 登录，核对主机密钥，执行 `sudo -n true`。如果失败，保留 root 会话，先修复访问。下一步将禁止普通 root SSH 和密码登录，在启动 Docker 前启用入站过滤，然后开启私有部署服务。

```bash
bin/solo-vps worker secure-plan --state "$w"
bin/solo-vps worker secure --state "$w" --exclusive --console --login-verified --approve-plan "$secure_id"
bin/solo-vps worker status --state "$w"
```

`READY` 表示主机配置已通过检查。面板注册和备份状态仍为 `UNKNOWN`。从面板网络通过专用端口验证已固定主机密钥的部署登录。确认其他来源无法连接。在独占窗口内重启，再次核验。然后使用相同的私有 IP、端口、主机密钥、组、别名和 Coolify 专用密钥 UUID [注册该节点](nodes.md)。禁止外部访问面板 API。确认 `usable` 和 `reachable`，并实际部署应用。应用路由和异机备份需要单独安排。节点指南位于 `/etc/solo-vps/AGENTS.md` 和 `/etc/solo-vps/INFRA.md`。

## 维护窗口

暂停面板任务并等待已有部署连接结束。记录应用的健康状态。暂停会关闭专用 SSH 服务，重启后仍有效。Docker、应用写入和管理员登录继续工作。期间 Coolify 可能显示节点不可达。

```bash
bin/solo-vps worker pause-plan --state "$w"
bin/solo-vps worker pause --state "$w" --exclusive --console --jobs-paused --approve-plan "$pause_id"
bin/solo-vps worker status --state "$w"
```

维护后检查防护规则、管理员登录和应用状态。审核新计划。

```bash
bin/solo-vps worker unpause-plan --state "$w"
bin/solo-vps worker unpause --state "$w" --exclusive --console --jobs-paused --approve-plan "$unpause_id"
```

恢复定时任务前，再次核验面板和应用。

## 替换和退役

使用新别名、新主机身份和新部署密钥准备另一台服务器，确认面板中的位置。独立恢复备份，迁移工作负载，确认只有一个写入端并验证路由后再排空旧服务器。与所有者协调，在 Coolify 中移除旧服务器记录和密钥。保留回执并执行[确认记录已移除的流程](nodes.md)。切勿为通过检查而删除数据。

```bash
bin/solo-vps worker retire-plan --state "$w"
bin/solo-vps worker retire --state "$w" --exclusive --console --drained --approve-plan "$retire_id"
```

从 Coolify 移除记录后，应用或 Sentinel 仍可能在主机上运行。用已验证的管理员会话执行 `sudo docker ps -a`、`sudo docker volume ls` 和 `sudo ss -Hnt sport = :2222`，替换为实际部署端口。出现 `DEPLOY_SESSION_ACTIVE` 时，等待连接关闭或通过面板排空任务。清理任何残留资源前，与应用所有者确认备份并检查作业状态。检查通过后重新生成计划。

`WORKER_BUSY` 也可能来自已停止的容器或数据卷。单独检查 Sentinel 和残留任务。`RETIRED` 表示已移除专用部署密钥并停用部署服务。验证旧密钥在重启前后均失效，分别检查管理员登录和新部署。在所有者验收之前保持旧主机隔离。Solo VPS 不会购买或删除服务器。

## 操作中断

使用原来的源码和配置执行 `worker status`。如果管理员尚未准备好，通过独立控制台核验后重试 `prepare-plan`。`NO_OP` 保留已完成的回执。若返回 `OPERATION_PENDING` 或 `REBOOT_REQUIRED`，停止全部旧控制端，在控制台核对已发生的变更，并在批准的窗口内重启该专用节点。重新生成**同一阶段**的计划，只有返回 `RESUME` 才批准新的计划。若发现未知密钥、文件或状态不一致，请先调查。禁止删除操作保留记录。已退役的节点仍与 single 和 Mini 隔离。

遇到 `BOOTSTRAP_KEY`，在控制端恢复原始密钥文件。遇到 `SERVICE_DRIFT`，保持端口关闭，在控制台检查实际加载的 systemd 单元、覆盖配置和管理器状态。被修改的文件或额外的 drop-in 会阻止启用服务。

`secure` 中断后出现 `CHECK_DOCKER_INSTALL` 表示无法确认引擎为空。保留操作记录，在供应商一侧隔离节点并暂停面板任务。在控制台检查 `sudo dpkg --audit`、已批准的文件、`systemctl cat solo-worker-filter docker` 和当前 `sudo nft list table inet solo_worker`。管理员确认策略和 Docker 依赖后，才能完成已知的中断安装或重新启动已停止的 Docker。来源或数据不明时停止并按恢复流程处理。不要删除卷。引擎恢复正常且为空后，重启节点，用同一版本重新生成加固计划。
