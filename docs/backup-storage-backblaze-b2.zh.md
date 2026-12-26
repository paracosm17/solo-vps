# 使用 Backblaze B2 保存异地备份

创建一个私有 B2 存储桶，并授权 Coolify 和 restic 访问。开通 Backblaze B2 无需信用卡，前 10 GB 存储免费。备份增多后，请查看最新的存储、下载和 API 调用额度。 [Backblaze 价格](https://www.backblaze.com/cloud-storage/pricing)

首次配置请按[第 6 章：异地备份](operations/offsite-backups.md)操作。这一章从创建存储桶开始，带你恢复测试数据库和 restic 快照。

## 1. 创建私有存储桶

**位置：Backblaze → B2 Cloud Storage → Buckets → Create a Bucket**

使用以下设置。

```text
Files in Bucket are: Private
Object Lock:          首次测试时关闭
```

创建后，复制 S3 的 **Endpoint**。地址格式如下。

```text
s3.<REGION>.backblazeb2.com
```

客户端使用以下完整地址。

```text
https://s3.<REGION>.backblazeb2.com
```

`<REGION>` 是地址中 `s3.` 和 `.backblazeb2.com` 之间的部分。

## 2. 创建仅适用于该存储桶的应用密钥

**位置：B2 Cloud Storage → Application Keys → Add a New Application Key**

使用以下设置。

```text
Allow Access to Bucket(s):   仅选择备份存储桶
Type of Access:              Read and Write
Allow List All Bucket Names: 启用
File Name Prefix:            留空
```

部分 S3 客户端需要启用 `Allow List All Bucket Names` 才能发现或验证存储桶。读取和写入对象的权限仍仅限所选存储桶。

保存以下值。

```text
keyID           -> AWS_ACCESS_KEY_ID
applicationKey  -> AWS_SECRET_ACCESS_KEY
```

`applicationKey` 只显示一次。

## 3. 在 Solo VPS 中填写端点和区域

持久配置仅保存仓库地址等非敏感信息。

```yaml
backup:
  repository:
    endpoint: https://s3.<REGION>.backblazeb2.com
    bucket: <backup-bucket>
    prefix: solo-vps
    region: <REGION>
```

请将存储凭据和 restic 密码保存在 `config.yml` 之外。

## 4. 添加到 Coolify

打开 **S3 Storages → Add**，填写以下字段。

```text
Endpoint:   https://s3.<REGION>.backblazeb2.com
Bucket:     <backup-bucket>
Region:     <REGION>
Access Key: keyID
Secret Key: applicationKey
```

点击 **Validate Connection & Continue**。

遇到 `403` 时，先核对 `Read and Write` 权限、所选存储桶和 **Allow List All Bucket Names** 设置。

## 验证备份和恢复

Coolify 通过连接验证后，备份应用的 PostgreSQL 数据库，再到 B2 存储桶找到对应对象。将这个对象恢复到空的测试数据库，并查询一条已知记录。随后为 Coolify 实例数据库单独备份。对于 restic，先创建快照并在临时目录中验证恢复，再启用定时器。确保即使 VPS 丢失，也能取得存储凭据、restic 密码和 age 私钥。 [第 6 章的验证步骤](operations/offsite-backups.md)

## 其他服务商

如果你的账户或地区无法使用 Backblaze，请选用其他兼容 S3 的服务。 [配置 Cloudflare R2](backup-storage-cloudflare-r2.md)

## 参考资料

- Backblaze B2 价格：<https://www.backblaze.com/cloud-storage/pricing>
- S3 兼容 API：<https://www.backblaze.com/docs/cloud-storage-s3-compatible-api>
- 存储桶：<https://www.backblaze.com/docs/cloud-storage-create-and-manage-buckets>
- 应用密钥：<https://www.backblaze.com/docs/cloud-storage-create-and-manage-app-keys>
