# 断线前的操作执行到了哪一步？

如果可信工作站上保存了一份状态响应，代理可以离线解释该文件，无需服务器凭据或注册信息。解析器不会启动 SSH、Ansible、APT、Docker，也不会执行输入文件中的任何命令。

## 读取一份状态响应

使用已安装的 v2.4.0 客户端。若从已验证的源码树运行，请将下文的 `solo-vps` 换成 `bin/solo-vps`。把文件保存在私有目录中。只提供受支持的状态响应，不要传递日志、应用密钥、签名请求、签名或恢复归档。

```bash
solo-vps diagnose --brief --result - < status.json
```

输入应为单个 UTF-8 JSON 对象，大小不超过 65,536 字节。采集时请分开保存标准输出与错误输出。原命令即使以代码 2 退出，响应仍可能包含有用信息。省略 **`--result -`** 会启动原有的诊断流程，该流程可能读取注册信息并连接主机。

下面用一份虚构的私有恢复结果演示。

```bash
solo-vps diagnose --brief --result - <<'JSON'
{"schema":"solo-vps.rebuild.v1","operation":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","phase":"PRIVATE_VERIFIED","reason_code":"PRIVATE_VERIFIED","public_handoff":false,"rollback":false,"quarantine":true,"services":2,"source_fencing":"OWNER_ATTESTED","next_action":"REVIEW_EXTERNAL_HANDOFF","request_ok":true,"exit_code":0,"changes":0,"live_probe":true}
JSON
```

```json
{"schema":"solo-vps.receipt.v1","reason_code":"SNAPSHOT_ONLY","request_ok":true,"exit_code":0,"source_request_ok":true,"live_probe":false,"changes":0,"authority":"NONE","executable":false,"requires_owner":true,"source":"REBUILD","phase":"PRIVATE_VERIFIED","next_action":"VERIFY_PRIVATE_DATA","reader":"CONTROLLER_OWNER","read_argv":null,"public_handoff":false}
```

原响应表明两个服务通过了私有检查。是否切换公共流量仍由所有者决定。切换前，应另外检查恢复的数据及旧主机的隔离状态。

## 分别查看两项结果

`request_ok` 和退出码描述本次解析。识别成功时返回 `SNAPSHOT_ONLY`，退出码为 0。`source_request_ok` 表示原命令是否成功。`solo-vps.receipt.v1` 响应始终包含 `authority=NONE`。`reader` 指明谁可以获取新状态。当前账户或精简客户端可能无权访问，`read_argv` 始终为 `null`。

只有重新核对授权及其有效期时才会提示 `LOCAL_AGENT`。授权请求、中断的安装以及两份记录的核对都应交给主机管理员。保留代理原有的权限限制。

仅使用完整源码中以下四条状态命令的响应。计划、安装、备份或恢复命令本身的首次输出不在支持范围内。请让相应的操作员另行查询状态。

| 保存的状态 | 要检查的内容 |
| --- | --- |
| [维护](maintenance.md) · `maintenance status --json` | 分别检查操作锁、已安装版本与安装程序结果。即使版本一致，安装失败或结果未知时仍须处理 `REVIEW_INSTALLER`。 |
| [代理任务](delegation.md) · `autopilot maintenance status --json` | 对照主机记录与授权，确认有效期和原始操作。 |
| [应用迁移](portable.md) · `migrate status --state …` | 检查两端的写入权限。交接后，确认新写入端并保留其新增数据。 |
| [隔离恢复](rebuild.md) · `rebuild status --state … --json` | 部分导入需要人工检查。`PRIVATE_VERIFIED` 不代表可以切换公共流量。 |

`UNVERIFIED` 表示无法确认写入权限。即使丢失归档，仍须遵守 `FORWARD_ONLY`。如果取消后出现 `REVIEW_TEMPORARY_CLAIM`，请在下次写入前让管理员核对残留的预留片段。

每类命令只支持部分状态响应。计划、普通错误、未知格式或不完整文档可能返回 `CHECK_RECEIPT` 和退出码 2。请让负责的操作员获取原始状态，保留锁和记录。即使格式正确，数据也可能过期或被伪造。离线解析无法确认作者、实时健康状态或最近一次尝试的结果。
