# 使用 Cloudflare R2 保存异地备份

> **备选服务商。** 本页介绍如何将私有 Cloudflare R2 存储桶连接到 restic。[异地备份主指南](operations/offsite-backups.md)使用 [Backblaze B2](backup-storage-backblaze-b2.md)。在创建 S3 凭据之前，先在 Cloudflare 账户中开通 R2。

选择 VPS 之外的存储桶。Coolify 和应用继续在现有服务器上运行。

## 1. 创建私有存储桶

**位置：Cloudflare dashboard → R2**

创建一个专门存放 Solo VPS 备份仓库的私有存储桶。

使用通用名称即可。不要把实际存储桶名称写进公开的项目文件。

## 2. 创建仅适用于该存储桶的凭据

打开 **Cloudflare → R2 object storage → Account Details → API Tokens**，点击 **Manage** 并创建 API 令牌。选择 **Object Read & Write**，将权限限制在备份存储桶内。离开页面之前，将生成的 **Access Key ID** 和 **Secret Access Key** 保存到密码管理器。后者只显示一次。配置 restic 时要用到这两个 S3 值。 [R2 身份验证](https://developers.cloudflare.com/r2/api/tokens/)

## 3. 在 Solo VPS 配置中填写仓库地址

R2 的 S3 端点格式如下。

```text
https://<ACCOUNT_ID>.r2.cloudflarestorage.com
```

在 Solo VPS 的持久配置文件中填写以下**非敏感**信息。

```yaml
backup:
  repository:
    endpoint: https://<ACCOUNT_ID>.r2.cloudflarestorage.com
    bucket: <backup-bucket>
    prefix: solo-vps
    region: auto
```

本示例的 R2 S3 区域值为 `region: auto`。

如果存储桶限定在某个司法辖区，请使用 Cloudflare 显示的相应端点，并保留 `region: auto`。编辑已有的 `backup.repository` 小节，保留其他备份设置。 [各司法辖区的端点](https://developers.cloudflare.com/r2/api/tokens/)

## 4. 生成加密的备份凭据文件

请将 S3 凭据和 restic 密码保存在 `config.yml` 之外。

按照 [restic 异地备份指南](backups-restic.md)在工作电脑上创建加密的 `backup.enc.yaml`，并仅向 VPS 下发运行所需的凭据。

## 5. 配置 restic 仓库

回到备份指南，运行就绪检查并安装备份服务。然后**只选择以下一种操作**。

- 初始化新的空 restic 仓库。
- 对现有仓库执行只读验证，然后将其接入 Solo VPS。

## 验证快照能否恢复

在 VPS 上创建快照，确认仓库可以打开，再将快照恢复到私有临时目录。存储控制台可以确认文件已上传。恢复测试可以确认 restic 能使用你的凭据读回文件。 [restic 恢复测试](backups-restic.md)

## 参考资料

- Cloudflare R2 的 S3 API：<https://developers.cloudflare.com/r2/get-started/s3/>
- R2 身份验证：<https://developers.cloudflare.com/r2/api/tokens/>
