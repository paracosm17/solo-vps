# Mini 与 Agent Autopilot

一台公网 VPS 使用 **single**。如需为一个应用设置独立 HTTPS 入口，请选择 **Mini**。原有的 Coolify、数据库和文件留在应用服务器上。最少只需 **两台 VPS**。第三台备用入口可在激活前声明。

```text
client → HTTPS → HAProxy → WireGuard + TLS → Traefik → application
                  ingress                   prod · Coolify
operator → SSH ───────────────────────────→ 127.0.0.1:8000
```

**请安排维护窗口。** 激活会关闭直达源站的 TCP 80、443、6001、6002、8000 和 UDP 443。域名切换由所有者负责。原有路由和 HTTP 证书验证可能中断。仅使用专用源站。先验证[备份恢复](disaster-recovery.md)、独立的 SSH 面板访问、服务商控制台以及无需公网 HTTP 的证书续期。两个入口都是受信任的节点，能读取 Cookie 并访问源站的共享 Traefik，包括面板虚拟主机。公共 HAProxy 只转发应用。

**先检查兼容性。** 新向导可能启动更新的 Traefik。只有已经运行指定镜像的主机才能使用 Mini。其他版本请保持单机。结束所有旧版写入操作。禁止直接发布应用端口或增加额外的监听、地址、NAT 规则及代理。注册和每次部署前后都要检查所有路径。Mini 最多支持 256 个运行中的容器。代理必须且只能发布 80:80/tcp 和 443:443/tcp。Mini 检查当前 TCP 监听、Docker 端口发布和指定公网 HTTPS 路径。不会持续监控未来的发布或外部 NAT。SSH 只探测 `/api/health`，请另行测试浏览器登录。

## 准备节点

1. 每台节点使用 **Ubuntu 26.04、Ubuntu 24.04 或 Debian 13（amd64）**、仅 IPv4、SSH 22 和 UFW。新应用服务器先完成[向导](setup.md)。已通过向导验证的服务器可直接使用。两种格式均要求 Reviewed Coolify 4.7.10 和按摘要固定的 Traefik 3.7.16。版本不符时请停止，切勿降级 Stable。只允许一个完整应用域名，HTTPS 健康检查正文应固定、无敏感内容且不超过 64 KiB。对包含结尾换行的原文计算哈希。
2. 可信 Linux 控制端需具备 v2.4.1 源码、Python 3.12+、OpenSSH、项目 Ansible 环境及核实过的主机密钥。每台专用入口都执行下面两个阶段。ROOT 和 OPS 指向同一主机的两份单机清单的绝对路径，分别使用 root 和管理员身份及验证过的密钥。ADMIN 指向如下私有 YAML 文件。替换所有示例值，为人工登录使用独立密钥。

```yaml
admin:
  user: ops
  ssh_public_key_file: /private/automation.pub
  human_ssh_public_key: "ssh-ed25519 REPLACE_WITH_HUMAN_PUBLIC_KEY"
```



```bash
cd ansible
ansible-playbook -i "$ROOT" playbooks/ingress.yml -e "@$ADMIN" \
  -e solo_vps_ingress_stage=prepare \
  -e solo_vps_ingress_confirm=I_VERIFIED_DEDICATED_INGRESS_AND_CONSOLE
```

**先停在这里。** 核实服务商控制台并用人工密钥新开会话登录。使用自动化密钥验证 `sudo -n true`。保留原会话，确认后再禁用 root 登录。

```bash
ansible-playbook -i "$OPS" playbooks/ingress.yml -e "@$ADMIN" \
  -e solo_vps_ingress_stage=secure \
  -e solo_vps_ingress_confirm=I_VERIFIED_DEDICATED_INGRESS_AND_CONSOLE \
  -e solo_vps_ssh_hardening_confirm=I_HAVE_VERIFIED_PROVIDER_RECOVERY \
  -e solo_vps_ssh_human_login_confirm=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN
cd ..
```

入口使用系统提供的 HAProxy，不安装 Docker。版本系列须匹配主机。Ubuntu 24.04 使用 2.8，Ubuntu 26.04 使用 3.2，Debian 13 使用 3.0。下列条件需单独准备。

- 两端启用专用 wg-quick 接口，每端只有一个私有地址和一个对端。AllowedIPs 仅含对端 /32。使用独立密钥和非 443 的 UDP 端口，仅对对端开放。
- 在入口以 root 和 0600 权限安装 `/etc/solo-vps/ingress.pem`，包含证书链和独立私钥。仅允许一个与应用域名完全相同的 DNS SAN，有效期剩余一小时以上。将源站信任链放入 `/etc/solo-vps/origin-ca.pem`，控制端使用相同 CA 文件。预先通过私有链路验证应用 HTTPS。
- 通过独立 SSH 隧道确认面板可达。注册前检查安装和[异地备份](operations/offsite-backups.md)。

## 验证配置

在私有目录中使用绝对路径。所有本地输入文件包括 CA 文件都应归执行器所有，权限 0600，不使用链接。替换全部占位符。通过每台服务器的可信控制台读取 `/etc/ssh/ssh_host_ed25519_key.pub` 的第二列，即 base64 公钥。私钥保留在执行器上。

`"schema": 1` 示例将所有角色绑定到 Ubuntu 24.04 amd64。其他系统的新配置使用 `"schema": 2`。为每台主机（`prod`、`ingress` 和可选的 `standby.ingress`）添加 `"system": "debian-13-amd64"` 或匹配的 `ubuntu-26.04-amd64`、`ubuntu-24.04-amd64`。不要改动已注册的格式。注册前完成维护操作并核对最终回执。

```json
{
  "schema": 1,
  "policy": "DEDICATED_ORIGIN_SSH_PANEL_EXTERNAL_RENEWAL",
  "domain": "app.example.org", "panel": "panel.example.org",
  "path": "/ready", "marker": "<SHA256_HEX_LOWERCASE>",
  "interface": "wgsolo",
  "ca": "/private/ingress-ca.pem", "origin_ca": "/private/origin-ca.pem",
  "prod": {
    "host": "192.0.2.10", "port": 22, "probe_port": 443, "admin": "ops",
    "key": "/private/prod", "host_key": "<PROD_ED25519>", "address": "10.8.0.2"
  },
  "ingress": {
    "host": "192.0.2.11", "port": 22, "probe_port": 443, "admin": "ops",
    "key": "/private/edge", "host_key": "<EDGE_ED25519>", "address": "10.8.0.1"
  }
}
```

**可选备用入口。** 首次规划前在顶层加入 `standby` 字段。按上述步骤准备另一台专用入口，使用独立 CA 及第二个专用 WireGuard 接口。`peer` 为备用节点的 WireGuard 公钥。激活后不能通过编辑配置追加节点。

```json
{
  "standby": {
    "interface": "wgspare", "origin": "10.9.0.2",
    "peer": "<STANDBY_WIREGUARD_PUBLIC_KEY>", "ca": "/private/standby-ca.pem",
    "ingress": {
      "host": "192.0.2.12", "port": 22, "probe_port": 443, "admin": "ops",
      "key": "/private/standby", "host_key": "<STANDBY_ED25519>", "address": "10.9.0.1"
    }
  }
}
```

设置变量后的第一条命令只检查本地文件。第二条通过 SSH 只读检查节点。预期依次为 `OFFLINE` 和 `READY`。核实所有操作、目标及证书后再批准确切计划。手动激活与签名 Autopilot 二选一。

```bash
profile="$HOME/.config/solo-vps/mini.json"
bin/solo-vps autopilot --profile "$profile"
bin/solo-vps mini plan --profile "$profile"
```

### 手动激活

```bash
bin/solo-vps mini apply --profile "$profile" --approve-plan "$PLAN_ID"
bin/solo-vps mini status --profile "$profile"
bin/solo-vps mini plan --profile "$profile"
```

首次激活返回 `ACTIVE`，随后应为 `OK`、8/8、剩余变更为零。独立验证 HTTPS、面板隔离及 SSH 后再将 DNS 指向入口。源站防护启用至 DNS 切换期间可能中断。故障时保留唯一写入节点并修复已批准路径。没有自动回退或反向转换。切勿清空过滤规则、删除记录或用旧版本强制更新。

### Agent Autopilot

示例使用 Bash 和 jq。只签署已核实的请求。签名激活只能在原授权期内续作。授权过期或证书变更后须停止自动化，由可信操作员手动检查并继续 Mini 操作。切勿允许代理传入任意路径、参数或 shell 命令。

使用专用可信执行账户保存 SSH 密钥和私有配置。所有者离线保管签名私钥。将核实过的 Ed25519 公钥保存到执行账户的 `~/.config/solo-vps/autopilot/owner.pub`，目录权限 0700，文件权限 0600。持久本地文件系统需支持文件锁和 O_TMPFILE，时钟应准确。不受信任的代理只接收过滤后的 JSON 或通过固定入口调用。直接授予执行账户或任意 sudo 可绕过这些限制。

```bash
umask 077
set -C
permit="$HOME/.config/solo-vps/activation.json"
set -o pipefail
bin/solo-vps autopilot plan --profile "$profile" |
  jq -ec 'select(.reason_code=="READY") | .permit // error("no permit")' > "$permit"
```

通过可信渠道仅传递请求文件。核实动作、独立计划 ID、代次、操作和有效期。在所有者设备上指定请求副本路径并签署原始字节。将生成的 .sig 放回执行器原文件旁。每次授权使用新文件名，两个文件均设为私有。

```bash
ssh-keygen -Y sign -f "$OWNER_SIGNING_KEY" -n solo-vps-autopilot-v1 "$permit"
```

在 900 秒内由执行器运行。只重试凭据一致的操作。过期前已发送的请求可以完成，过期后禁止新操作。

```bash
chmod 600 "$permit" "$permit.sig"
bin/solo-vps autopilot run --profile "$profile" --permit "$permit"
bin/solo-vps autopilot status --profile "$profile"
```

## Automatic Recovery · 准备私有备用入口

由所有者或外部调度器在可信控制端触发一次恢复。没有内置守护进程。应用服务器、备用入口、执行器及记录必须可用。故障后也可以根据已验证的 8/8 成员记录请求签名。使用新文件名，按上文对备用操作单独签名。恢复命令在主入口连续三次 HTTPS 探测失败后才开始准备。

```bash
permit="$HOME/.config/solo-vps/standby.json"
bin/solo-vps autopilot replacement-plan --profile "$profile" |
  jq -ec 'select(.reason_code=="REPLACEMENT_PLAN") | .permit // error("no permit")' > "$permit"
```

单独获得所有者授权且执行器验证签名后，预期结果为 `REPLACEMENT_READY`。

```bash
chmod 600 "$permit" "$permit.sig"
bin/solo-vps autopilot recover --profile "$profile" --permit "$permit"
bin/solo-vps autopilot replacement-status --profile "$profile"
```

此结果证明 SSH 转发的私有 Unix 套接字可通过 TLS 工作，443 上没有监听。**公网流量保持原状。** 旧入口仍可能恢复。不会修改 DNS、接管服务商地址或恢复面板和数据库。保留两套系统。所有者需另行隔离旧入口、撤销权限、迁移访问地址并验证外部 HTTPS。切勿把公网流量直接指向该套接字。

## 安全续作

- 退出码 2 时停止并检查原因。`PROD_ONLY` 只代表部分证据。恢复连接后重新查询。用 `bin/solo-vps mini resume --profile "$profile" --operation "$OP"` 继续指定操作。遇到 `REAPPROVE_CERT` 时先审查，再用 `mini reapprove` 同时指定 `--operation` 和 `--approve-plan`。执行途中不要更换代码。
- 续期前保留有效证书和私钥。核实新证书链、域名和密钥，原子替换 PEM，运行 `sudo haproxy -c -f /etc/solo-vps/ingress.cfg`，然后运行 `sudo systemctl reload solo-ingress`。复核状态。失败时恢复旧证书对并重新验证。`CERT_NOT_LOADED` 表示运行中的服务仍提供其他证书。备用入口准备中断后若续期或授权过期，请为同一 intent 和 operation 重新签名。最终响应丢失时本地可能没有 .done，远程记录 3/3 与操作一致且重新验证成功就足够，不要重新开始。
- 输出为 JSON。FULL 执行全部步骤，RESUMED 完成余下步骤，RECHECK 复核，REPEAT 确认已完成授权，SIMULATED 仅离线检查。每个已注册节点在 `/etc/solo-vps/` 下有说明。POINTER_CONFLICT 表示保留了所有者原有文件。其他代理可能忽略说明。

独立 Ansible 任务中断时，请停止全部控制器并核对影响。在 ansible 目录中用第一条命令获取记录。通过服务商控制台确认重启后，仅可使用核实过的精确指纹解除子任务锁。向导父操作仍保留。

```bash
ansible-playbook -i "$OPS" playbooks/recover-play.yml --check
ansible-playbook -i "$OPS" playbooks/recover-play.yml \
  -e "solo_vps_play_receipt=$RECEIPT" \
  -e solo_vps_play_recovery_confirm=I_STOPPED_ALL_CONTROLLERS_AND_REVIEWED_EFFECTS
```
