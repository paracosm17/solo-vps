# Deploy an application and enable CI/CD

After the [manual setup](../quick-start.md) or the [setup wizard](../setup.md), you have access to Coolify over HTTPS. Now create a small application and release it twice. Deploy the first image manually. Then merge a change on GitHub and watch the second version reach the VPS automatically. Finally, change a setting and check the application logs.

GitHub Actions checks the code and builds the image, GHCR stores it, and Coolify deploys the exact image. Choose **Docker Image** when creating the Coolify resource.

The **Your values for commands** form fills copyable commands with your IP address, administrator username and domains. Values stay in the current tab until it closes, and the form can clear them. With JavaScript disabled, the terminal prompts for values. Store passwords, keys and tokens separately.

## Before you begin

Your workstation needs Git, Python 3.12 or newer, and the full Solo VPS source at the same revision you installed on the server. If you already have it, open the directory containing `Makefile` and `scripts`. For a v1.0.0 installation, get a clean copy using Git:

```bash
git clone --branch v1.0.0 https://github.com/paracosm17/solo-vps.git solo-vps
```

If that directory already exists, choose an unused destination. You can also extract a reviewed source archive into a separate directory.

You need a GitHub account and working Git push authentication. Use a new public repository and a public image for the demonstration. Keep private code and real credentials out of both.

| Name | Value |
| --- | --- |
| `SERVER_IP` | Your VPS IPv4 address from server setup |
| `ADMIN_USER` | The value of `admin.user` from server setup |
| `APP_DOMAIN` | Your demonstration application's domain, for example `app.example.com` |
| `GITHUB_OWNER` | Your GitHub username or organization, in lowercase for the image name |
| `APPLICATION_REPOSITORY_URL` | The new repository URL copied from GitHub |

The application is named `solo-vps-demo`. Its directory will sit beside `solo-vps`, not inside it. The example does not need a database.

## 1. Create the GitHub repository

**In your browser, on GitHub:**

1. Select **+ → New repository**.
2. Set **Repository name** to `solo-vps-demo`.
3. Select **Public**.
4. Leave README, `.gitignore` and license initialization disabled.
5. Select **Create repository**.
6. Copy the empty repository's HTTPS or SSH URL, using the method for which you have working `git push` authentication.

Keep this tab open. Use a new empty repository: an older project's files and rules can block the initial push.

## 2. Create the application on your workstation

**On your workstation, open a terminal in the solo-vps directory:**

=== "Windows PowerShell"

    ```powershell
    python scripts/create_app.py ../solo-vps-demo
    ```

=== "Linux"

    ```bash
    python3 scripts/create_app.py ../solo-vps-demo
    ```

Wait for `Created application:` and the new directory path before continuing. If the destination exists, the helper does not overwrite it: choose a different unused name and use that name in subsequent steps.

**In the same workstation terminal, PowerShell or Linux:**

```bash
cd ../solo-vps-demo
git init -b main
```

Git needs an author name and email to make the commit. These commands prompt for any missing value and save it in the new repository.

=== "Windows PowerShell"

    ```powershell
    if (-not (git config user.name)) { git config --local user.name (Read-Host 'Git author name') }
    if (-not (git config user.email)) { git config --local user.email (Read-Host 'Git author email') }
    ```

=== "Linux"

    ```bash
    if ! git config user.name >/dev/null; then
      printf '%s' 'Git author name: '; read -r GIT_AUTHOR_NAME
      git config --local user.name "$GIT_AUTHOR_NAME"
    fi
    if ! git config user.email >/dev/null; then
      printf '%s' 'Git author email: '; read -r GIT_AUTHOR_EMAIL
      git config --local user.email "$GIT_AUTHOR_EMAIL"
    fi
    ```

**In the same terminal:**

```bash
git add .
git commit -m "Create demo application"
```

Your separate repository now contains the application, Dockerfile and complete workflow at `.github/workflows/app.yml`.

## 3. Push the application and wait for its first image

**On your workstation, in solo-vps-demo:**

=== "Windows PowerShell"

    ```powershell
    $ApplicationRepositoryUrl = Read-Host 'New application repository URL'
    git remote add origin $ApplicationRepositoryUrl
    git push -u origin main
    ```

=== "Linux"

    ```bash
    printf '%s' 'New application repository URL: '; read -r APPLICATION_REPOSITORY_URL
    git remote add origin "$APPLICATION_REPOSITORY_URL"
    git push -u origin main
    ```

If `origin` already exists from an earlier attempt, check it with `git remote -v`. Continue only when it points to your new application repository.

**On GitHub, in solo-vps-demo → Actions:**

1. Open the **Hello app CI** run for the first commit.
2. Wait for green **Application tests**, **Application migration preflight**, **Publish main image** and **Verify published image by digest** jobs.
3. In the run summary, copy **Published immutable image**. Its format is:

```text
ghcr.io/<github-owner>/solo-vps-demo@sha256:<64-hex-digest>
```

This identifies the exact image you built. Keep it for the next step. **Build pull request image** and **Deploy immutable image to Coolify** are expected to be skipped here. Do not create `SOLO_VPS_DEPLOY_ENABLED` yet.

**On GitHub, open the repository owner's profile → Packages:**

1. Open `solo-vps-demo`, then **Package settings**.
2. Under **Danger Zone → Change visibility**, select **Public** and confirm the visibility change for this demonstration package.

If the package is already Public, leave it as it is. Repository and package visibility are separate settings.

## 4. Prepare the application domain

**In your domain's DNS panel**, create:

| Type | Name | Value |
| --- | --- | --- |
| A | `app` | VPS IPv4 address |

The example is `app.example.com`. With Cloudflare, select **DNS only**. Add an AAAA record only when working IPv6 is configured.

## 5. Create the application in Coolify

1. Open **Projects** and create a project called `solo-vps-demo`.
2. In its `production` environment, select **New Resource → Docker Image**. Choose the existing server named after `server.hostname` or the custom name you set in Coolify.
3. In **Image name**, enter the part of the published reference before `@`, such as `ghcr.io/<github-owner>/solo-vps-demo`. Substitute the lowercase owner name. Select **Create application**.

In **application → Configuration → General**, set:

| Field | Value |
| --- | --- |
| **Name** | `solo-vps-demo` |
| **Image** | The published reference before `@` |
| **Tag** | The `sha256:…` part of the reference, with the colon replaced by a hyphen to give `sha256-…` |
| **Container → Custom Docker options** | Leave empty |

Use all 64 characters of the digest after `sha256-`. Some builds label the image fields **Docker Image** and **Docker Image Tag or Hash**. Select **Save**.

On **General → Internal access**, select **Edit networking**. If the port settings are already on **General**, use those fields directly. Set **Ports exposes** to `8080`, leave **Port mappings** empty and select **Save**. Coolify routes HTTPS requests through its proxy to port 8080 inside the container.

In the application’s settings, open **Domains → Add domain**. Choose **Protocol → https**, enter your hostname such as `app.example.com` in **Domain**, and select **Save**. If your build shows a **Domains** field on **General**, enter the full URL `https://app.example.com` there and save.

Leave the additional Coolify **Health Check** disabled. The image already checks `/healthz` through its Dockerfile.

## 6. Deploy the first image

**In the Coolify application:**

1. Select **Deploy**.
2. Open **Deployments** and the current deployment log.
3. Wait for successful completion and **Running / Healthy**.

**In your browser**, open your domain:

- `https://app.example.com/` — JSON containing `version: "1"` and `message: "Hello from Solo VPS"`;
- `https://app.example.com/healthz` — `{"status":"ok"}`.

Open the application's **Logs** in Coolify: these HTTP requests should appear there.

Continue after the first deployment succeeds. CI needs a working application to update.

## 7. Create a dedicated SSH key for CI {#ci-key}

**On your workstation, in a new terminal:**

GitHub Actions will use this key. Your personal administrator key is not needed for CI. If you already created this CI key, skip `ssh-keygen` and use the existing key. Do not confirm overwriting it.

=== "Windows PowerShell"

    ```powershell
    $SshDir = Join-Path $HOME '.ssh'
    $CiKey = Join-Path $SshDir 'solo-vps-demo-ci'
    New-Item -ItemType Directory -Force -Path $SshDir | Out-Null
    ssh-keygen -t ed25519 -f $CiKey -C 'solo-vps-demo CI'
    ```

    Press **Enter** at both passphrase prompts to leave it empty: CI runs without interactive input.

    Transfer only the public part to the VPS:

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    $AdminUser = Read-Host 'Linux administrator username'
    scp "$CiKey.pub" "${AdminUser}@${ServerIp}:/home/${AdminUser}/.ssh/solo-vps-demo-ci.pub"
    ```

=== "Linux"

    ```bash
    mkdir -p ~/.ssh
    chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -f ~/.ssh/solo-vps-demo-ci -C 'solo-vps-demo CI'
    ```

    Press **Enter** at both passphrase prompts to leave it empty: CI runs without interactive input.

    Transfer only the public part to the VPS:

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    printf '%s' 'Linux administrator username: '; read -r ADMIN_USER
    scp ~/.ssh/solo-vps-demo-ci.pub "${ADMIN_USER}@${SERVER_IP}:/home/${ADMIN_USER}/.ssh/solo-vps-demo-ci.pub"
    ```

The private file without `.pub` stays on your workstation.

## 8. Create the restricted CI user on the VPS

**On your workstation, connect to the VPS:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    $AdminUser = Read-Host 'Linux administrator username'
    ssh "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    printf '%s' 'Linux administrator username: '; read -r ADMIN_USER
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

**In this SSH session on the VPS as the administrator:**

```bash
cd ~/solo-vps
nano ~/.local/share/solo-vps/config/config.yml
```

Add this at the end, with no indentation before `ci_deploy`:

```yaml
ci_deploy:
  ssh_public_key_file: ~/.ssh/solo-vps-demo-ci.pub
```

If that section already exists, edit its field instead of adding a duplicate. A commented example beginning with `#` is not an active setting. Preserve the rest of the file. In nano, save with **Ctrl+O → Enter → Ctrl+X**.

**On the VPS as the administrator, in the same directory:**

```bash
printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
make plan-ci-deploy-transport CI_DEPLOY_SERVER_HOST="$SERVER_IP" CI_DEPLOY_PUBLIC_KEY_FILE="$HOME/.ssh/solo-vps-demo-ci.pub"
```

Check the plan shows your `server_host`, user `solo-vps-ci`, and API address `127.0.0.1:8000`. Then apply it:

```bash
CI_DEPLOY_TRANSPORT_CONFIRM=I_HAVE_REVIEWED_THE_RESTRICTED_CI_SSH_TRANSPORT make ci-deploy-transport
```

Expect `failed=0`, `unreachable=0` and a message confirming the CI identity is restricted to forwarding to `127.0.0.1:8000`. Verification is included in the command.

The new `solo-vps-ci` user has no shell, sudo or Docker access. It lets CI contact the Coolify API through an SSH tunnel. Your configured administrator remains the normal human access.

## 9. Prepare two public values for GitHub

**In the open, trusted SSH session on the VPS as the administrator:**

Prepare two values for step 11. Leave the output in this terminal or save each value with its name in a note: in a few minutes, you will paste them into GitHub in the same order.

**First — `SOLO_VPS_DEPLOY_SSH_FINGERPRINT`, the CI key's fingerprint:**

```bash
ssh-keygen -lf ~/.ssh/solo-vps-demo-ci.pub -E sha256 | awk '{print $2}'
```

The command prints only the ready-to-use `SHA256:...` value. Copy it **in full, including `SHA256:`**. The prefix is required; the characters after the colon alone will not work. The separate `256` in the full `ssh-keygen` output is the key length; this command already removes it.

**Second — `SOLO_VPS_SSH_KNOWN_HOSTS`, the server's own key line:**

**On the VPS in your trusted SSH session (not in workstation WSL):**

```bash
printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
awk -v host="$SERVER_IP" '{print host " " $1 " " $2}' /etc/ssh/ssh_host_ed25519_key.pub
```

Copy the entire single line `IP ssh-ed25519 ...`. Use `SOLO_VPS_SSH_KNOWN_HOSTS` for this value, with no trailing newline. Its IP must match `SOLO_VPS_DEPLOY_HOST`.

The first value checks the key CI uses to connect. The second lets CI recognize your server. Both are public; the private server key is not needed.

## 10. Create one Coolify API token

**In Coolify as the team owner or administrator:**

1. In **Settings → Configuration → Advanced**, under **API and MCP**, set **API access** to **Enabled**.
2. In the team that owns the application, open **Keys & Tokens → API Tokens** and select **New token**.
3. Enter `solo-vps-demo CI` in **Description** and select **30 days** under **Expires in**.
4. Open **Selected permissions**. If **Root** is selected, clear it first. Select **Read**, **Write** and **Deploy** and leave the other permissions cleared. Under **Resources**, choose **All resources in the team** for this walkthrough. The token grants access within that Coolify team.
5. Select **Create token**. Coolify shows the value once. Save it in your password manager as `COOLIFY_API_TOKEN`.

On the application page, copy the part of the URL after `/application/` and before the next `/` or `?`. Use that application UUID for `COOLIFY_RESOURCE_UUID`. The project and server IDs appear elsewhere in the URL.

## 11. Fill in the GitHub production environment {#github-production}

**On GitHub, in the solo-vps-demo repository:**

1. Open **Settings → Environments**.
2. Select **New environment**, enter `production`, then **Configure environment**. If it exists already, open it.
3. Under **Environment secrets → Add Secret**, create these two secrets:

| Name | Secret |
| --- | --- |
| `SOLO_VPS_DEPLOY_SSH_KEY` | The entire private CI key, including the `BEGIN OPENSSH PRIVATE KEY` and `END OPENSSH PRIVATE KEY` lines |
| `COOLIFY_API_TOKEN` | The combined `read`, `write`, `deploy` token |

To copy the private **CI key**, run **on your workstation**:

If you previously created the key in a different directory, use its actual path: set `$CiKey` in PowerShell or change the path passed to `cat` on Linux. Do not create another key.

=== "Windows PowerShell"

    ```powershell
    $CiKey = Join-Path (Join-Path $HOME '.ssh') 'solo-vps-demo-ci'
    Get-Content -Raw -LiteralPath $CiKey | Set-Clipboard
    ```

    Paste the clipboard into `SOLO_VPS_DEPLOY_SSH_KEY` and save the secret.

=== "Linux"

    ```bash
    cat ~/.ssh/solo-vps-demo-ci
    ```

    Copy the entire output into `SOLO_VPS_DEPLOY_SSH_KEY` and save the secret. This is a private key: do not send the output to a chat or store it in the repository.

**On the same GitHub → production page**, under **Environment variables → Add Variable**, create:

| Name | Value |
| --- | --- |
| `SOLO_VPS_DEPLOY_HOST` | The `SERVER_IP` value only, without a user, protocol or port |
| `SOLO_VPS_DEPLOY_SSH_FINGERPRINT` | First value from step 9: the complete CI-key fingerprint, **including `SHA256:`** |
| `SOLO_VPS_SSH_KNOWN_HOSTS` | Second value from step 9: the complete `IP ssh-ed25519 ...` line |
| `COOLIFY_RESOURCE_UUID` | The application UUID from step 10 |

You should now have **two secrets and four variables** in `production`.

## 12. Enable automatic deployment

**On GitHub, in the solo-vps-demo repository:**

1. Open **Settings → Secrets and variables → Actions → Variables**.
2. Select **New repository variable**.
3. Set **Name** to `SOLO_VPS_DEPLOY_ENABLED` and **Value** to `true`.
4. Select **Add variable**.

This one variable belongs **at repository level**, outside `production`: it enables the deploy job. Saving it does not trigger a deployment. The next application change will exercise it.

## 13. Release version two through a pull request

**On your workstation, in the solo-vps-demo terminal:**

```bash
git switch -c demo-version-2
```

Open `app.py` in your editor. Replace only this line:

```python
APP_VERSION: Final = "1"
```

with:

```python
APP_VERSION: Final = "2"
```

Save the file. **In the same workstation terminal:**

```bash
git add app.py
git commit -m "Show application version 2"
git push -u origin demo-version-2
```

**On GitHub:**

1. Open **Pull requests → New pull request**.
2. Select base `main`, compare `demo-version-2`, then **Create pull request**.
3. Wait for green tests, migration preflight and **Build pull request image**. A PR does not publish or deploy the application.
4. Select **Merge pull request → Confirm merge**.
5. Open **Actions** and the run for the new commit on `main`.
6. Wait for successful publication, digest verification and **Deploy immutable image to Coolify**. If your environment requires approval, approve the waiting deployment first.

**In your browser**, refresh `https://app.example.com/`. It should now show `version: "2"`. **Coolify → application → Deployments** will contain a new deployment.

CI/CD is working: the GitHub change passed checks and reached the VPS automatically. Do not run a manual Deploy for this application while its CI deploy job is running.

## 14. Change an environment variable

**In Coolify → application → Environment Variables:**

1. Select **Add** and choose **Production** if Coolify shows an environment selector.
2. Set **Name** to `APP_MESSAGE` and **Value** to `Hello from Coolify`.
3. Under **Runtime**, choose **Available in the container**. Under **Build time**, choose **Not available during build**.
4. Select **Add variable**.
5. After the CI deployment finishes, select **Redeploy** in Coolify and wait for the application to start.

Refresh `https://app.example.com/`. The version stays `2`, and the message becomes `Hello from Coolify`. No image rebuild or Git change is needed.

Add real application passwords and API tokens here in the same way, for runtime only. The demonstration `APP_MESSAGE` is not secret: the application deliberately returns it. Do not expose secrets in HTTP responses or logs, add them to `app.py` or the Dockerfile, or commit them to Git.

GitHub holds the two **deployment** secrets. Coolify holds the **running application's** variables and secrets.

## 15. Find logs and deployment results

**In your browser**, open the application's `/` and `/healthz` again.

**In Coolify → application → Logs**, find recent `GET /` and `GET /healthz` lines with status `200`. This is the running application's output.

| What happened | Where to look |
| --- | --- |
| Tests, build or automatic delivery failed | GitHub → repository → Actions → run → red job |
| Container did not start | Coolify → application → Deployments → latest deployment |
| Running application has an error | Coolify → application → Logs |
| An ENV value or secret needs changing | Coolify → application → Environment Variables |

## Confirm the result

The HTTPS application URL now serves version `2` with the message `Hello from Coolify`. GitHub Actions shows a successful release after the merge. Coolify shows the deployment and the application’s HTTP request logs.

- [Adapt the CI/CD template to your own application](../ci-ghcr.md)
- [Configure application variables and secrets](application-config-and-secrets.md)
- [Find the controls you use every day](operator-ui.md)
- [Set up outage notifications](external-uptime.md), [off-site backups](../backups-restic.md), [PostgreSQL backup and restore](../database-backups.md) or [log retention](observability.md)

## If a step does not finish

If Actions reports a `SOLO_VPS_DEPLOY_SSH_FINGERPRINT` error before connecting to the VPS, open **Settings → Environments → production → Environment variables**. Paste the complete CI-key fingerprint from step 9, including `SHA256:`. In the current `main` run, select **Re-run jobs → Re-run failed jobs**. If `main` has advanced, use the run for the newer commit. The freshness check skips deployment of an old commit.

| Symptom | What to check |
| --- | --- |
| Starter says the directory exists | Do not blindly enter it. Choose a new directory name and create the app again |
| Initial push is rejected | The URL should point to a new empty repository; check Git authentication and repository rules |
| Coolify cannot pull the image | The GHCR package must be Public; recheck **Image** and **Tag** after resource creation |
| Domain does not open | A record, no incorrect AAAA record, provider ports 80/443, Proxy Running and deployment log |
| Deploy job is skipped after merge | `SOLO_VPS_DEPLOY_ENABLED=true` belongs in repository variables; inspect the `main` run, not the PR |
| CI SSH verification fails | Secret must contain the private CI key; fingerprint identifies that key; known_hosts identifies the server at the same IP |
| API returns 401/403 | API Access, token expiry and `read`, `write`, `deploy` on `COOLIFY_API_TOKEN` |
| CI reports timeout or unknown status | Inspect Coolify Deployments first: the original deployment may still be running. Follow the [rollback guide](deployment-rollback.md) for further action |

Further details: [Coolify Docker Image deployment](https://coolify.io/docs/applications/), [Coolify API tokens](https://coolify.io/docs/api-reference/authorization), [GitHub environments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments).
