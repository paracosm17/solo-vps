# 服务器清单

如果使用全新的专用主机，请先[准备部署节点](workers.md)。注册时填写该配置中的私有部署端口。如果主机已符合前提条件，请继续本页的操作。

在 Linux 上使用 **v1.9.0 完整源码**。安装版 CLI 返回 `FULL_SOURCE`。此实验功能将准备好的应用主机注册到同一个 Coolify 4.7.13 团队。面板在一台控制器上运行。分组仅表示部署位置。网络隔离、调度和可用性由基础设施负责人管理。[观察流程](existing.md)保持独立。

## 离线查看

在控制器上使用专用操作账户。先确认目录为空或属于当前安装。

```bash
umask 077
d="$HOME/.local/share/solo-nodes"
mkdir -p -m 700 "$d"
bin/solo-vps nodes demo
```

在该目录中创建权限为 0600 的 `registry.json`。从独立清单填写团队数字 ID 和 Coolify 内置服务器 UUID。在各主机的独立控制台执行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 核对指纹。别名以小写英文字母开头，只使用小写字母、数字和连字符。

```json
{
  "schema": "solo-vps.inventory.v1",
  "team": 0,
  "controller_uuid": "<local-server-uuid>",
  "nodes": [
    {"name":"front","cluster":"blue","role":"ingress","host_fingerprint":"SHA256:<edge-pin>"},
    {"name":"primary","cluster":"blue","role":"controller","host_fingerprint":"SHA256:<local-pin>"},
    {"name":"future","cluster":"green","role":"planned"}
  ]
}
```

执行 `bin/solo-vps nodes list --state "$d"` 查看本地声明。结果为 `UNCHECKED` 时尚未查询面板。可以把已审核的输出交给代理，无需共享目录权限。输出包含别名和分组。

- `controller` 运行面板，也可以承载应用。
- `ingress` 只出现在清单中。要在首页标明入口，请先保存内置服务器的原始描述，在 Servers 的描述字段增加简短说明，然后检查 Dashboard 和 Servers。回退前核对并恢复原文。入口不会成为部署目标。
- `planned` 用于预留别名，命令不会购买主机。
- `worker` 是独立应用主机。每台主机有独立的地址、SSH 主机密钥及 Coolify 登录凭据。用不同的 `cluster` 表示多个分组。一台主机只属于一个分组。

## 注册已准备好的主机

仅 `demo` 和 `list` 可离线使用。其他命令要求受信任的操作员在面板主机上已有 Docker 访问权限。客户端通过本地 Docker 套接字确定运行中的 `coolify` 容器 ID，仅通过标准输入向该容器传递令牌。API 请求在容器内部访问 `127.0.0.1:8080`。Docker、容器和管理员均须可信。不要向代理授予这些权限。注册前确认 `SSH_HOST_KEY_CHECKING=enforce` 已生效。先在隔离环境验证此全局策略对现有主机的影响。CLI 不更改此策略。

1. 验证备份和恢复。为专用 Ubuntu 24.04 amd64 主机准备 Docker、Compose、git、curl 和 jq。确认面板到目标的私有路由、目录权限、端口限制、数据放置规则和独立救援入口。在 Coolify 中预先添加专用 SSH 密钥，只允许从面板网络以 root 身份访问该工作节点。管理人员使用独立密钥。
2. 启用 API 前，独立验证所有隧道和反向代理均禁止外部访问 API。Coolify 4.7.13 使用仅含 read 和 write 的短期令牌，不含敏感读取、deploy 或 delete。将令牌保存在权限为 0600 的 `$d/api-token`。始终使用同一个系统用户和目录。无法确认隔离时只用 `list`。
3. 将计划中的条目替换为以下模板，填写私网 IPv4 和不带注释的主机**公钥**。`prepared_until` 是所有者声明的准备有效期，填写未来 900 秒内的 Unix 时间戳。零会阻止创建。指定目标分组。

```json
{"name":"apps","cluster":"blue","role":"worker","ip":"10.23.0.5","port":22,"user":"root",
 "ssh_host_key":"ssh-ed25519 <public-host-key>","private_key_uuid":"<dedicated-key-uuid>",
 "prepared_until":0}
```

4. 暂停其他操作员、UI、CI 和维护任务的并发写入。核对清单中的地址和权限，将已审核的 `plan_id` 赋给 `plan`。令牌持有者具备写入权限。`--exclusive` 确认已协调变更窗口。计划阶段会访问面板并核对工作节点的 SSH 主机密钥。

```bash
bin/solo-vps nodes status --state "$d"
bin/solo-vps nodes plan --state "$d" --node apps
bin/solo-vps nodes apply --state "$d" --node apps --exclusive --approve-plan "$plan"
bin/solo-vps nodes status --state "$d"
```

请使用独立的空主机。验证后 Coolify 可能会启用 Sentinel 等后台管理服务。状态和重复操作只核对注册与面板报告的健康信息。变更后请单独核实全局 SSH 严格策略。

如需 Coolify 通过 SSH 验证主机，在 plan 和 apply **两条命令**中均加入 `--validate`。CLI 会先确认面板已保存正确的主机密钥。验证可能创建 Docker 网络及修改目录权限。注册使用 deployment 角色，不启用托管代理。`REGISTERED` 只确认记录存在。分配项目前检查 `reachable`、`usable`、Docker 版本并进行测试部署。单独安排网络、路由和备份。在线迁移需要确保同一时刻只有一个写入方。完成后撤销短期令牌并恢复原有 API 策略。

## 中断与回退

成员未变化时再次规划返回 `NO_OP`。若响应丢失，重新执行计划。`RECONCILE` 仅补全本地凭据。遇到 `OUTCOME_UNKNOWN` 禁止再次创建。若记录不存在，等待旧授权过期并独立证明原请求已结束、没有记录和排队任务。在独占窗口执行 `nodes absence-plan --state "$d" --node apps`，将得到的计划 ID 用于 `nodes resolve-absent --state "$d" --node apps --exclusive --confirmed-absent --approve-plan "$absence_plan"`。旧尝试将归档，再次注册需要新的准备声明。

将清单和操作凭据安全备份，令牌分开保管。发生冲突时暂停操作并与面板核对。CLI 不接管或删除外部服务器。回退时先确认没有资源和任务，与所有者在 Coolify 中移除服务器并撤销密钥。保留日志。授权过期后按上述流程确认缺席并归档，最后才移除本地清单条目。遇到 `CHECK_VALIDATION` 时服务器已注册。请在面板核对任务和就绪状态，重复操作不会再次发起验证。

将 `registry.json`、`registrations.json`、`dispatch-*.json` 和 `absent-*.json` 一起加密备份，排除 `api-token`。出现 `JOURNAL_MISSING` 或 `JOURNAL_INVALID` 时，停止操作，核对独立副本、面板和任务队列。不要创建空日志。无法在本地检测整个目录的丢失或回滚。原型的旧记录缺少发送凭证，无法自动迁移。格式上限为 128 条，实际部署仅验证过一台额外工作节点。
