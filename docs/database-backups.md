# Back up and restore PostgreSQL

Coolify schedules and writes logical backups for its PostgreSQL resources. First [restore a local copy](operations/postgresql-backups.md), then [restore the off-site copy](operations/offsite-backups.md). Use this page for archive inspection, a scripted restore exercise, and the Coolify API helper's limits.

## Responsibility boundary

Coolify owns the backup schedule and logical dumps. The **Coolify API operational layer** is designed to manage one explicitly owned schedule through loopback; it **does not run a second database dump scheduler**.

> **Backup API helper:** storage-identity adoption is not qualified for the current release. Use the [Coolify UI and direct restore procedure](operations/offsite-backups.md). The helper refuses responses that cannot prove the requested storage identity.

```text
Coolify
  → database lifecycle
  → pg_dump/custom-format backup
  → S3 upload and schedule

Solo VPS
  → desired schedule/retention policy
  → loopback-only API ownership and verification
  → archive inspection
  → disposable restore safety checks
  → application-relevant read-only verification query
```

## Default policy

The current starter policy is:

```text
frequency:            daily
S3 copy:              enabled
local copies:         2
S3 retention:         30 days
freshness threshold:  36 hours
```

These defaults are not proof that your real external object exists.

## Conditional Coolify API helper

The helper talks only to the private Coolify API (`127.0.0.1:8000`, or the reviewed local-forward endpoint). The API token is supplied through the environment and is not a command argument.

Start with a non-mutating plan:

```bash
read -r -p 'Coolify database resource UUID: ' DATABASE_UUID
read -r -p 'Coolify S3 storage UUID: ' STORAGE_UUID
read -r -p 'PostgreSQL database name: ' DATABASE_NAME
make database-backup-plan \
  DATABASE_BACKUP_DATABASE_UUID="$DATABASE_UUID" \
  DATABASE_BACKUP_S3_STORAGE_UUID="$STORAGE_UUID" \
  DATABASE_BACKUP_DATABASES="$DATABASE_NAME"
```

If the database already has a schedule, review/adopt it rather than creating a duplicate. Mutating configuration and trigger operations require the explicit confirmation expected by the Makefile.

The schedule UUID Solo VPS owns is stored in external controller state, not in Git.

## Trigger and verify a real backup

On the installed Coolify, open the database schedule, run **Backup Now** and wait for a successful execution with a positive archive size. Use **Backup Availability** to see whether Coolify reports an S3 copy. Then locate that object in the provider console and restore it in a fresh test database. [Off-site backup and restore](operations/offsite-backups.md)

The experimental API verifier checks schedule policy, execution status, archive size, freshness and reported S3 success. Its output includes `S3 object independently verified: no`. Use the provider and restore checks to verify the copy.

## PostgreSQL archive format

Coolify's documented PostgreSQL backup uses a custom-format archive with ownership/ACL restoration disabled. You can inspect a downloaded archive without restoring it:

```bash
make database-restore-inspect DATABASE_RESTORE_ARCHIVE=/path/to/database.dump
```

Archive inspection proves structure only.

## Disposable restore exercise

Restore into a database created specifically for the exercise. Its name must start with:

```text
solo_vps_restore_
```

The target must be empty. Credentials must come through a private `PGPASSFILE`; the helper rejects password command-line options and does not use `PGPASSWORD`.

A real proof has this shape:

```text
custom-format archive
→ prove target DB is empty
→ pg_restore
→ run one application-relevant read-only SELECT
→ compare the exact expected result
```

Run the exercise from a Linux or WSL checkout with compatible `psql` and `pg_restore` clients. Create the disposable target first, then check the connection on your isolated test instance. Supply its host, port and user explicitly if they differ from `127.0.0.1`, `5432` and `postgres`. The Make variables are `DATABASE_RESTORE_HOST`, `DATABASE_RESTORE_PORT` and `DATABASE_RESTORE_USER`. In the private password file, add the matching entry in PostgreSQL's `host:port:database:user:password` format and set permissions to `0600`.

The Make target is:

Use this example with the `solo_vps_backup_probe` table from Chapter 4. For a different backup, use a query and known result that check your own data.

```bash
read -r -p 'Path to the PostgreSQL dump: ' RESTORE_ARCHIVE
read -r -p 'Path to the private PostgreSQL password file: ' RESTORE_PGPASS
make database-restore-exercise \
  DATABASE_RESTORE_ARCHIVE="$RESTORE_ARCHIVE" \
  DATABASE_RESTORE_DATABASE=solo_vps_restore_example \
  DATABASE_RESTORE_PGPASS_FILE="$RESTORE_PGPASS" \
  DATABASE_RESTORE_VERIFY_QUERY='SELECT value FROM solo_vps_backup_probe WHERE id = 1' \
  DATABASE_RESTORE_EXPECT='before-backup' \
  DATABASE_RESTORE_CONFIRM=I_HAVE_VERIFIED_A_DISPOSABLE_POSTGRES_RESTORE_TARGET
```

Use a query that checks meaningful application data. After a successful exercise, record the tested archive's SHA-256 and verification time in the [move inventory](move.md).

## Coolify's own database is separate

A lost VPS also needs a **Coolify instance database backup** because that database contains dashboard/resource metadata. It is a separate recovery input from application PostgreSQL archives.

## Application migration boundary

`Application tests` and container-image rollback do not prove database recovery. The GitHub Actions template has a separate application-owned migration preflight; irreversible schema/data changes still require a backup/restore or forward-fix plan.

## Never do this

- raw-copy live PostgreSQL data directories as the restic database strategy;
- create a duplicate host-level database dump scheduler;
- put database/S3 passwords in public config;
- expose Coolify API publicly for backup automation;
- treat archive presence or `pg_restore --list` as a successful restore;
- restore proof data into a non-empty production database.
