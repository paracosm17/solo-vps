# Release, configure and troubleshoot an application

Once you have [set up GitHub delivery](first-app.md), routine releases start in the application repository. Use GitHub Actions to follow the build and deployment, then use Coolify to check the running application.

## From a code change to a running version

<div class="solo-delivery-flow" role="list" aria-label="Six stages of releasing an application">
  <div role="listitem"><span>1</span><div><strong>Workstation · change the code</strong><p>Create a branch, commit your changes and push the branch.</p></div></div>
  <div role="listitem"><span>2</span><div><strong>GitHub · open a pull request</strong><p>Actions runs tests, migration preflight and a trial image build.</p></div></div>
  <div role="listitem"><span>3</span><div><strong>GitHub · merge into main</strong><p>Once checks pass, merge to start the release.</p></div></div>
  <div role="listitem"><span>4</span><div><strong>Actions → GHCR · publish the image</strong><p>GitHub Actions builds and publishes the image, then pulls that exact digest for verification.</p></div></div>
  <div role="listitem"><span>5</span><div><strong>Coolify · deploy the image</strong><p>CI sends the digest to Coolify. Coolify pulls the image and starts a container on the VPS.</p></div></div>
  <div role="listitem"><span>6</span><div><strong>Browser · check the result</strong><p>After Deploy succeeds, open the application and test the changed feature.</p></div></div>
</div>

A **digest** identifies the exact image contents. The Coolify deployment uses the digest checked by CI. A push directly to `main` can also trigger deployment when `SOLO_VPS_DEPLOY_ENABLED=true`.

## Release a change

On your workstation, in the application repository, save any uncommitted work before switching branches:

```bash
git switch main
git pull --ff-only
git switch -c change-homepage
```

Choose a new branch name for each change. Edit the files and run your tests. If you only edited `app.py` in the demo, commit and push it like this:

```bash
git add app.py
git commit -m "Update homepage"
git push -u origin change-homepage
```

On GitHub, open **Pull requests → New pull request**, using `main` as the base and your branch for comparison. Wait for the checks. If a check fails, open the failed job and push the fix to the same branch. After merging, open **Actions**, select the run for the new `main` commit and wait for **Deploy immutable image to Coolify** to finish. Check your application’s public URL.

## Change a runtime setting

In **Coolify → application → Environment Variables**, set the **Name** and **Value**. Choose **Runtime → Available in the container** and **Build time → Not available during build**. Save, wait for any active CI deployment to finish, then select **Redeploy**. Once startup succeeds, test the feature that reads the value.

In the demo, `APP_MESSAGE` changes the `message` field in the response. Values baked into frontend assets or other image files need to be changed in the build workflow and released in a new image. See [variables and secrets](application-config-and-secrets.md) for sensitive values and multiline settings.

Runtime database passwords and application tokens belong in Coolify. Deployment access belongs in **GitHub → Settings → Environments → production → Environment secrets**.

## Find the right log

| What you are checking | Where to look |
| --- | --- |
| Tests, image build, or deployment job | GitHub → Actions → run → job |
| Why a container did not start | Coolify → application → Deployments → deployment log |
| Current requests or errors from the application | Coolify → application → Logs |
| An older incident after log collection was configured | Grafana → Drilldown → Logs |

For an incident reported later, record the affected action, time and timezone, and the request ID if available. In Grafana select the application and an absolute time range around the report. Search by request ID or error text and check nearby entries. Compare the timestamp with **Coolify → Deployments** to identify the running version. Remove personal information and credentials before sharing excerpts. For setup and retention, see [application log history](observability.md).

## Respond to a failed release

| What you see | What to do |
| --- | --- |
| Failed PR check | Read the first failed job, fix the cause and push to the same branch. |
| Main image published, but Deploy stops before connecting | Correct the GitHub variable, SSH or API access error and rerun the failed job for the current `main`. |
| New container fails to start or turns unhealthy | Check the Deployments log and the rollback outcome in Actions. Wait for active operations before starting another deployment. |
| CI reported a timeout or lost contact | Check Coolify first. The original deployment may still be running. |
| Deployment succeeds but a feature breaks | Test the affected path and inspect the request logs. Revert or release a fix through your normal workflow. |
| An environment change breaks the app | Restore the previous value, select **Redeploy** and test the affected feature. |

If Actions reports `DEPLOY_FAILED_ROLLBACK_OK`, the previous image is healthy again. Check the public application and investigate the failed release. For `DEPLOY_FAILED_ROLLBACK_FAILED` or an unknown outcome, follow [deployment recovery](deployment-rollback.md). Restoring the image leaves database schema and data as they were at the time of recovery.

## Respond to an outage

1. Try the application domain from a different network. Record when the outage started.
2. If Coolify opens, check application status, **Deployments** and **Logs**. Compare the outage with recent releases or environment changes.
3. If Coolify is also unreachable, check VPS status in the provider panel. Use the provider console if SSH is unavailable and follow [server diagnostics](status-and-logs.md).
4. After restoring service, check the public URL and the external monitor’s recovery notification if configured.

For backups and monitoring, see [After basic setup](after-basic-setup.md). For planned reboots or version changes, see [incident and maintenance procedures](incidents-and-maintenance.md) and [Upgrades](../upgrades.md).
