# Use Cloudflare R2 for off-site backups

> **Alternative provider.** Use this page to connect a private Cloudflare R2 bucket to restic. The main [off-site backup walkthrough](operations/offsite-backups.md) uses [Backblaze B2](backup-storage-backblaze-b2.md). R2 requires activation on your Cloudflare account before you can create its S3 credentials.

Choose a bucket outside the VPS. Keep using your current server for Coolify and the applications.

## 1. Create a private bucket

**Where: Cloudflare dashboard → R2**

Create one bucket dedicated to the Solo VPS backup repository. Keep it private.

A generic name is enough; do not copy a personal bucket name into public project files.

## 2. Create bucket-scoped credentials

In **Cloudflare → R2 object storage → Account Details → API Tokens**, select **Manage** and create an API token. Choose **Object Read & Write** and restrict it to the backup bucket. Copy the generated **Access Key ID** and **Secret Access Key** to your password manager before leaving the page. The latter is shown once. The restic setup asks for these two S3 values. [R2 authentication](https://developers.cloudflare.com/r2/api/tokens/)

## 3. Put only repository coordinates in Solo VPS config

R2's S3 endpoint has the form:

```text
https://<ACCOUNT_ID>.r2.cloudflarestorage.com
```

Configure the persistent Solo VPS file with **non-secret** metadata:

```yaml
backup:
  repository:
    endpoint: https://<ACCOUNT_ID>.r2.cloudflarestorage.com
    bucket: <backup-bucket>
    prefix: solo-vps
    region: auto
```

`region: auto` is the R2 S3-compatible value used by this provider example.

For a bucket restricted to a jurisdiction, use the endpoint for that jurisdiction shown in Cloudflare. Keep `region: auto`. Edit the existing `backup.repository` section and retain the other backup settings. [Jurisdiction-specific endpoints](https://developers.cloudflare.com/r2/api/tokens/)

## 4. Create encrypted backup credentials

Do not add S3 credentials or the restic password to `config.yml`.

Use the workstation flow from [restic off-site backups](backups-restic.md) to create the encrypted `backup.enc.yaml` bundle and deliver only runtime credentials to the VPS.

## 5. Continue with repository initialization

Back in the generic backup guide, run readiness, install the backup runtime, then choose **exactly one** repository ownership path:

- initialize a new empty restic repository; or
- adopt an existing repository after read-only verification.

## What this page does not prove

From the VPS, create a snapshot, check that the repository opens and restore the snapshot into a private temporary directory. The storage console can confirm that files arrived. The restore test confirms that restic can read and recover them with your credentials. [restic restore test](backups-restic.md)

## References

- Cloudflare R2 S3 API: <https://developers.cloudflare.com/r2/get-started/s3/>
- R2 authentication: <https://developers.cloudflare.com/r2/api/tokens/>
