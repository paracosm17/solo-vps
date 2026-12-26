# Recover from a failed application deployment

When GitHub Actions fails during deployment, open the failed **Deploy immutable image to Coolify** job and **Coolify → application → Deployments**. Inspect the latest deployment and application status before taking action. The operation may still be running on the VPS.

## Read the outcome in GitHub Actions

| Outcome | What to do |
| --- | --- |
| `DEPLOY_NOT_STARTED` | Coolify rejected the update. Read the reported error and confirm the previous version is still serving traffic before retrying. |
| `DEPLOY_FAILED_ROLLBACK_OK` | The candidate failed. The helper restored the previous image and confirmed it was healthy. Check the public application URL and investigate the candidate before releasing a fix. The GitHub job stays failed. |
| `DEPLOY_FAILED_ROLLBACK_FAILED` | Both the candidate and the recovery attempt failed. Check Deployments and the application logs. Once all operations finish, recover the previous image using the steps below. |
| `DEPLOY_STATE_UNKNOWN` or no outcome after a timeout | The original request may still be active. Check the deployment history and wait until you know which version is running before changing anything. This outcome does not trigger automatic rollback. |

Before changing the image, the helper requires `running:healthy` and records the previous image’s immutable digest. A mutable tag such as `latest` cannot provide that recovery point. The desired digest in Coolify shows what is configured. Check the deployment result and the application itself for evidence of what is running.

## Restore a known-good image

1. Wait for active Coolify deployments and the GitHub job to finish. Prevent a competing CI deployment while you recover.
2. Find `previous_image_ref` in the Actions error output. It has the form `name@sha256:…`. Use the full digest from that field.
3. In **Coolify → application → Configuration → General**, set **Image** to the part before `@` and **Tag** to `sha256-…`, converting the colon before the digest to a hyphen. Save, select **Deploy** and watch its result in **Deployments**.
4. Confirm **Running / Healthy** and test the public URL and the affected feature. Use the version endpoint if your application provides one.

If you need API recovery, the helper prints a `recovery_command` with the same previous image. Review it and run it from the Solo VPS checkout on the VPS, with a short-lived `COOLIFY_API_TOKEN` in the environment. The command uses the local API at `127.0.0.1:8000`. Keep the token off the command line and keep port 8000 private.

If the incident also affected Coolify or the host, run `make verify-coolify` and `make audit` from the Solo VPS directory on the VPS.

## Plan database changes before release

Container image rollback changes which application image is running. Database rollback, restoring application data and compensating for effects on external services or queues require their own procedures.

Use backward-compatible **expand/contract** migrations so the previous image can still run. For irreversible changes, prepare and test a database restore or a forward fix before deploying. The application owns its migrations. **Application migration preflight** runs a non-mutating check without production credentials.

See the [CI/CD reference](../ci-ghcr.md) and [PostgreSQL backup and restore](../database-backups.md).
