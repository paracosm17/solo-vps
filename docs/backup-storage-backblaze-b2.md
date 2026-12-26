# Use Backblaze B2 for off-site backups

Create a private B2 bucket and give Coolify and restic access to it. Backblaze B2 does not require a credit card to get started and includes the first 10 GB of storage. Check the current allowances for storage, downloads and API calls as your backups grow. [Backblaze pricing](https://www.backblaze.com/cloud-storage/pricing)

For your first setup, use [Chapter 6: off-site backups](operations/offsite-backups.md). It takes you from creating the bucket to restoring a test database and a restic snapshot.

## 1. Create a private bucket

**Where: Backblaze → B2 Cloud Storage → Buckets → Create a Bucket**

Use:

```text
Files in Bucket are: Private
Object Lock:          off for the first test
```

After creation copy the S3 **Endpoint**. It has the form:

```text
s3.<REGION>.backblazeb2.com
```

Clients use:

```text
https://s3.<REGION>.backblazeb2.com
```

`<REGION>` is the endpoint segment between `s3.` and `.backblazeb2.com`.

## 2. Create a bucket-scoped Application Key

**Where: B2 Cloud Storage → Application Keys → Add a New Application Key**

Choose:

```text
Allow Access to Bucket(s):   only the backup bucket
Type of Access:              Read and Write
Allow List All Bucket Names: enabled
File Name Prefix:            empty
```

`Allow List All Bucket Names` is required by some S3 integrations for bucket discovery/validation. Object access remains restricted to the selected bucket.

Save:

```text
keyID           -> AWS_ACCESS_KEY_ID
applicationKey  -> AWS_SECRET_ACCESS_KEY
```

The `applicationKey` is shown only once.

## 3. Put the endpoint and region in Solo VPS

Persistent configuration stores only non-secret repository coordinates:

```yaml
backup:
  repository:
    endpoint: https://s3.<REGION>.backblazeb2.com
    bucket: <backup-bucket>
    prefix: solo-vps
    region: <REGION>
```

Do not put storage credentials or the restic password in `config.yml`.

## 4. Add it to Coolify

Under **S3 Storages → Add** use:

```text
Endpoint:   https://s3.<REGION>.backblazeb2.com
Bucket:     <backup-bucket>
Region:     <REGION>
Access Key: keyID
Secret Key: applicationKey
```

Then select **Validate Connection & Continue**.

If you get `403`, first check `Read and Write`, the selected bucket and **Allow List All Bucket Names**.

## What this page does not prove

After Coolify accepts the connection, make an application PostgreSQL backup and open the bucket in B2 to find its object. Restore that exact object to an empty test database and check a known row. Then make a separate Coolify instance database backup. For restic, run the first snapshot and restore it into temporary storage before enabling its timer. Keep storage access, the restic password and the age identity recoverable away from your VPS. Chapter 6 walks through these checks. [Chapter 6](operations/offsite-backups.md)

## Alternatives

If Backblaze is unavailable for your account or region, use another S3-compatible provider. A ready alternative guide is available for [Cloudflare R2](backup-storage-cloudflare-r2.md).

## References

- Backblaze B2 pricing: <https://www.backblaze.com/cloud-storage/pricing>
- S3-compatible API: <https://www.backblaze.com/docs/cloud-storage-s3-compatible-api>
- Buckets: <https://www.backblaze.com/docs/cloud-storage-create-and-manage-buckets>
- Application Keys: <https://www.backblaze.com/docs/cloud-storage-create-and-manage-app-keys>
