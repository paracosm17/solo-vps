# Configure application variables and secrets

Use **Coolify → application → Environment Variables** for values the running container needs, such as `DATABASE_URL` or an API token. If the form offers an environment selector, choose **Production** for the running application.

## Apply a runtime setting

1. Select **Add** or open the existing variable. Fill in **Name** and **Value**.
2. Under **Runtime**, select **Available in the container**. Under **Build time**, select **Not available during build**.
3. Select **Add variable** or **Save**. Once any active CI deployment finishes, select **Redeploy**.
4. After startup, test the feature that uses the variable or check the application logs for errors. Keep the value itself out of logs and HTTP responses.

For a value containing `$` that must be passed unchanged, select **Interpolation → Literal (keep $ characters as-is)**. For a value spanning multiple lines, select **Value type → Multiline**.

## Store a JSON document in one variable

If your application expects JSON, set `APP_CONFIG_JSON` with **Value type → Multiline**. Paste valid JSON and have the application read and parse the variable at startup. For example:

```json
{
  "notifications": {
    "channel": "operations",
    "enabled": true
  }
}
```

Use separate variables for values you need to rotate or override independently. For instance, a database URL and an SMTP password usually change at different times.

## Protect sensitive values

Access to the Coolify application determines who can change its variables. Lock a sensitive value with **Lock** when you want Coolify to allow replacement without allowing the saved value to be copied back from the UI or API. Keep the original in your password manager for recovery or rotation.

**Shared variables** are useful when multiple resources deliberately use the same value. Set the scope to the resources that need it. A secret used by one application can stay in that application.

If software expects a file, configure it or its startup script to read the variable and create the file at runtime with permissions that limit access to the application user.

## Choose where the value belongs

| Used by | Where to set it |
| --- | --- |
| A running application on the VPS | Coolify → application → Environment Variables |
| GitHub publication and deployment jobs | GitHub Actions secrets of the appropriate scope, such as the `production` environment |
| A build running in GitHub Actions | The build workflow. For private dependencies, pass **Docker Build Secrets** through BuildKit |
| Host automation for encrypted off-site backups or log shipping | [SOPS + age](../secrets-sops-age.md) |

For builds performed by Coolify, **Build time** controls the **Build Variable** setting. Use BuildKit secret mounts for sensitive inputs when the build supports them. A build argument can leave its value in metadata, logs or image layers. With the recommended prebuilt **Docker Image** workflow, GitHub builds the image. A value compiled into the image needs a new build and deployment.

SOPS + age keeps encrypted infrastructure files under operator control. It is not equivalent to Vault.

See [Coolify’s environment variable reference](https://coolify.io/docs/applications/configuration/environment-variables) for the full set of controls and [shared variable scopes](https://coolify.io/docs/core/team/shared-variables).
