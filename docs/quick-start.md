# Set up the VPS and Coolify

Use the steps on this page to control each stage of installation. You will finish with a verified host and a Coolify dashboard you can sign in to over HTTPS. For a guided terminal session, use the [setup wizard](setup.md). The experimental [agent skill](agents.md) is also available on all three amd64 systems.

Each step tells you where to work. Workstation commands cover Windows PowerShell and Linux/WSL. Make and Ansible run on the VPS.

The **Your values for commands** form fills copyable commands with your IP address, administrator username and domains. These values stay in the current tab until it closes. Clear them with the form button. Keep passwords, keys and tokens out of the form. With JavaScript disabled, the commands prompt for values in the terminal.

A new panel records CPU and RAM history by default. [Check the charts, pair a sensor and set up S3 backups](charts.md).

## Before you begin

- A fresh amd64 VPS running **Ubuntu 26.04 LTS** (recommended), **Ubuntu 24.04 LTS** or **Debian 13** with at least **2 vCPU, 2 GiB RAM and 30 GiB free disk**. Allow additional space for your applications and databases.
- Initial SSH access as `root` and access to the provider's recovery console. Allow inbound TCP **22, 80 and 443** in your provider's firewall.
- A workstation with `ssh` and `scp`, access to the Solo VPS source and access to your domain's DNS records.

| Value | What to use |
| --- | --- |
| `SERVER_IP` | Your VPS public IPv4 address |
| `ADMIN_USER` | The name for the new Linux administrator. It goes in `admin.user` |
| `COOLIFY_DOMAIN` | The Coolify dashboard hostname, for example `coolify.example.com` |

**Test results.** Installation, reboot and recovery on a fresh VM passed on all three amd64 systems. A separate public Debian 13 VPS run verified DNS, HTTPS, sign-in after reboot and a second pass of the Coolify installation stage with zero changes. [Measurements and limits](fit.md).

Check `systemctl --failed` on the VPS before installing. If a unit failed, keep your SSH session open and diagnose it from the provider console. [Handling `FAILED_HOST_UNITS`](setup.md#systems-22).

## 1. Connect to the fresh server

**On your workstation:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    ssh "root@$ServerIp"
    ```

=== "Linux"

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    ssh "root@${SERVER_IP}"
    ```

For the first connection, compare the SSH fingerprint with the provider console, accept the connection and enter the password supplied by the provider.

Run the next commands in your open SSH session on the VPS.

## 2. Install the prerequisites and get Solo VPS

**On the VPS as root:**

```bash
apt-get update && apt-get install -y --no-install-recommends make git nano ca-certificates
```

The first command refreshes package indexes; the second installs the tools needed to obtain and configure the project.

Use [Solo VPS v2.4.0](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.0). Choose Git or ZIP.

=== "Git"

    **On the VPS as root:**

    ```bash
    git clone --branch v2.4.0 https://github.com/smisla-net/solo-vps.git solo-vps &&
    cd solo-vps &&
    git rev-parse HEAD
    ```

    Compare all 40 characters on the last line with the commit SHA in the [release notes](https://github.com/smisla-net/solo-vps/releases/tag/v2.4.0). Stop if they differ. A detached HEAD notice is expected for a tag.

=== "ZIP"

    On the workstation save the [v2.4.0 source archive](https://github.com/smisla-net/solo-vps/archive/refs/tags/v2.4.0.zip) as `solo-vps.zip`. It contains a `solo-vps-2.4.0` directory. The separate `solo-vps-setup.zip` contains the agent skill, license texts and a source reference.

    **On the VPS as root:**

    ```bash
    apt-get install -y --no-install-recommends unzip &&
    mkdir -m 700 /root/solo-vps-upload
    ```

    Continue only if a new private upload directory was created. If it already exists, stop and review its contents. Transfer the archive once.

    **On your workstation, in the archive directory:**

    === "Windows PowerShell"

        ```powershell
        $ServerIp = Read-Host 'VPS IPv4 address'
        scp solo-vps.zip "root@${ServerIp}:/root/solo-vps-upload/solo-vps.zip"
        ```

    === "Linux"

        ```bash
        printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
        scp solo-vps.zip "root@${SERVER_IP}:/root/solo-vps-upload/solo-vps.zip"
        ```

    **Return to the VPS terminal as root:**

    ```bash
    test ! -e /root/solo-vps && test ! -L /root/solo-vps &&
    test ! -e /root/solo-vps-2.4.0 && test ! -L /root/solo-vps-2.4.0 &&
    unzip -q /root/solo-vps-upload/solo-vps.zip -d /root &&
    mv -T /root/solo-vps-2.4.0 /root/solo-vps &&
    cd /root/solo-vps && ls Makefile scripts ansible &&
    rm -- /root/solo-vps-upload/solo-vps.zip && rmdir /root/solo-vps-upload
    ```

    Stop on any error. Confirm you are in `/root/solo-vps` and can see `Makefile`, `scripts` and `ansible`.

## 3. Prepare the project and edit its configuration

**On the VPS as root, in solo-vps:**

```bash
make setup &&
nano ~/.local/share/solo-vps/config/config.yml
```

`make setup` installs the automation tools and creates the configuration. In the opened file, edit the `server` values and administrator name:

```yaml
server:
  host: YOUR_SERVER_IP
  hostname: solo-vps-01
  timezone: UTC

admin:
  user: YOUR_ADMIN_USER
```

These are fields to edit, not a replacement for the whole file. Preserve the other settings, including the SSH-key fields under `admin`.

`hostname` is the server's short name. You can keep `timezone` set to `UTC`.

Save with **Ctrl+O → Enter → Ctrl+X**.

## 4. Send your administrator public key {#human-admin-key}

This key lets you sign in from your workstation as the configured `admin.user`. The private key stays on your workstation.

**On your workstation, in a new terminal:**

=== "Windows PowerShell"

    Build the path to your usual `id_ed25519` key:

    ```powershell
    $SshDir = Join-Path $HOME '.ssh'
    $AdminKey = Join-Path $SshDir 'id_ed25519'
    ```

    If you do not have an SSH key yet, create it with the following commands. Set a passphrase for your personal key when prompted.

    ```powershell
    New-Item -ItemType Directory -Force -Path $SshDir | Out-Null
    ssh-keygen -t ed25519 -f $AdminKey -C 'Solo VPS admin'
    ```

    If the key already exists, use it without creating another one. Send its public part:

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    Get-Content -Raw -LiteralPath "$AdminKey.pub" | ssh "root@$ServerIp" 'cd ~/solo-vps && make human-admin-key-stdin'
    ```

=== "Linux"

    If you do not have `~/.ssh/id_ed25519` yet, create it. Set a passphrase for your personal key when prompted.

    ```bash
    mkdir -p ~/.ssh
    chmod 700 ~/.ssh
    ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -C 'Solo VPS admin'
    ```

    If the key already exists, use it without creating another one. Send its public part:

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    cat ~/.ssh/id_ed25519.pub | ssh "root@${SERVER_IP}" 'cd ~/solo-vps && make human-admin-key-stdin'
    ```

Expect `PASS human admin workstation key configuration` and `private_key_received: false`.

## 5. Configure the server

Keep the root terminal open and confirm you can open the provider's recovery console.

**In the retained VPS terminal as root:**

```bash
cd ~/solo-vps
make use-bootstrap SSH_USER=root &&
make prepare-access &&
make apply
```

`make use-bootstrap` selects the provider SSH user. `make prepare-access` trusts this VPS's own SSH host key and prepares its local automation key. `make apply` creates the administrator and configures the firewall, automatic security updates and Docker. Verification is included in the command.

Wait for `PASS Solo VPS host apply`.

## 6. Sign in as the administrator

**On your workstation, in another terminal:**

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

**In the new SSH session on the VPS:**

```bash
sudo -n id -u
```

Expect `0`. This confirms that the new administrator can execute sudo commands without a password. Keep this session open.

## 7. Secure SSH and switch to the administrator

After the successful administrator login and `0` result, you can disable password login and direct root login. The provider console must remain available.

**In the retained VPS terminal as root:**

```bash
cd ~/solo-vps
SSH_HARDENING_CONFIRM=I_HAVE_VERIFIED_PROVIDER_RECOVERY SSH_HARDENING_ADMIN_LOGIN_CONFIRM=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN make secure
```

Wait for `PASS Solo VPS SSH security transition`. The command also prepares the project copy for the configured administrator.

**On your workstation, in a new terminal:**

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

**In this new SSH session on the VPS:**

```bash
cd ~/solo-vps
```

Use this session for the remaining VPS commands.

## 8. Prepare DNS and install Coolify

**In your domain's DNS panel**, create:

| Type | Name | Value |
| --- | --- | --- |
| A | `coolify` | VPS IPv4 address |

The example is `coolify.example.com`. With Cloudflare, select **DNS only**. Add an AAAA record only when working IPv6 is configured.

Create the record before installing so DNS has time to propagate. Be ready to register: [Coolify allows ten minutes](https://coolify.io/docs/start-with-self-hosted) after startup to create the first account.

**On the VPS as the administrator, in solo-vps:**

```bash
make platform
```

This installs Coolify, prepares the local server and proxy, and verifies the bootstrap runtime. Full verification follows dashboard and Sentinel onboarding in step 10.

Wait for `PASS Solo VPS Coolify bootstrap`. Continue to registration as soon as it passes.

## 9. Register in Coolify

**On your workstation, in a separate terminal:**

=== "Windows PowerShell"

    ```powershell
    $ServerIp = Read-Host 'VPS IPv4 address'
    $AdminUser = Read-Host 'Linux administrator username'
    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 -L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "${AdminUser}@${ServerIp}"
    ```

=== "Linux"

    ```bash
    printf '%s' 'VPS IPv4 address: '; read -r SERVER_IP
    printf '%s' 'Linux administrator username: '; read -r ADMIN_USER
    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18000:127.0.0.1:8000 -L 127.0.0.1:6001:127.0.0.1:6001 -L 127.0.0.1:6002:127.0.0.1:6002 "${ADMIN_USER}@${SERVER_IP}"
    ```

Keep this terminal open. Waiting without a shell prompt is normal for the SSH tunnel. Local ports 18000, 6001 and 6002 must be free.

**In your browser:**

1. Open [http://127.0.0.1:18000](http://127.0.0.1:18000).
2. Create the first administrator account with a name, email and password.
3. On **Welcome to Coolify**, choose **Skip Setup**.
4. Open **Servers → `server.hostname`**.

Coolify creates its built-in local server; Solo VPS gives it the configured `server.hostname` display name. Existing custom UI names are preserved. Expect **Server is reachable and validated** and **Proxy Running**. Use this existing server; its SSH address remains `host.docker.internal`.

## 10. Set the dashboard domain

**In Coolify:**

1. Select **Settings** in the left sidebar.
2. Open **Configuration → General**.
3. Set **URL** to `https://coolify.example.com`, replacing the domain with yours.
4. Select **Save**.
5. Open that HTTPS address in a new tab and sign in.

These are instance settings. **Servers → `server.hostname` → IP Address/Domain** is the SSH connection address; it remains `host.docker.internal`.

If the server shows **Proxy changes not applied**, review the saved settings and select **Restart proxy**. Wait for **Proxy Running** before continuing. Keep the tunnel open until HTTPS sign-in and the final checks succeed.

**In Coolify → Servers → your server → Sentinel → Configuration**, confirm that **Coolify URL** matches the HTTPS dashboard URL. Keep **Debug logging** disabled. If Sentinel is disabled, select **Enable Sentinel**. To apply a changed URL, select **Sync**, or **Restart** when the agent is already running. Wait for **Sentinel In Sync**.

**On the VPS as the administrator, in solo-vps:**

```bash
make verify-coolify
make verify
make audit
```

The checks cover host and Coolify health, the pinned images and the HTTPS Sentinel endpoint. When they pass, close the tunnel with **Ctrl+C** in its terminal.

## What to do next

- [Deploy your first application from GitHub](operations/first-app.md) if you want automatic delivery. For a self-hosted service, open a project in Coolify and select **New Resource**. After deployment, check the service address, health and logs.
- [Choose backups and monitoring](operations/after-basic-setup.md) before storing important data.

## If setup stops

| What happened | What to check |
| --- | --- |
| The new SSH login or `sudo -n id -u` fails | Keep the root session open. Check `admin.user` and confirm that your SSH client uses the private key matching the public key you sent. Continue to step 7 only after the check returns `0`. |
| Coolify reports `Setup window closed` | Keep the tunnel and follow the [steps for a new instance with no accounts](setup.md#setup-registration-window). |
| The dashboard fails to open over HTTPS | Check the A record, provider ports 80/443, proxy status and the exact value of **Settings → Configuration → General → URL**. See [HTTPS setup and troubleshooting](operations/coolify-dashboard-domain.md). |
| Sentinel stays out of sync | Check **Coolify URL** and confirm that the VPS can reach that HTTPS address and trusts its certificate chain. Apply configuration with **Sync** or **Restart**. |
