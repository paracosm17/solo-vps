# Configure administrative access

The managed administrator is the account you use for day-to-day maintenance. Solo VPS authorizes two distinct public keys for that account: the controller’s automation key and your workstation’s login key. Keep your workstation’s private key on the workstation.

## Add your workstation public key

Run `make setup` and configure `server.host` and `admin.user` in the active configuration before importing the key. Use `make paths` to locate that configuration. If you still need a workstation key, follow the key-generation step in [Quick Start](quick-start.md).

For the same-VPS setup, run the command from your workstation. When prompted, enter the provider’s bootstrap login and your VPS address, followed by the path to your existing OpenSSH public key (the `.pub` file).

=== "Linux / macOS"

    ```bash
    read -r -p 'Provider login: ' BOOTSTRAP_USER
    read -r -p 'VPS address: ' SERVER_IP
    read -r -p 'Public-key file (full path): ' PUBLIC_KEY
    ssh "${BOOTSTRAP_USER}@${SERVER_IP}" 'cd ~/solo-vps && make human-admin-key-stdin' < "$PUBLIC_KEY"
    ```

=== "Windows PowerShell"

    ```powershell
    $BootstrapUser = Read-Host 'Provider login'
    $ServerIp = Read-Host 'VPS address'
    $PublicKey = Read-Host 'Public-key file (full path)'
    Get-Content -Raw -LiteralPath $PublicKey | ssh "${BootstrapUser}@${ServerIp}" "cd ~/solo-vps && make human-admin-key-stdin"
    ```

If the Linux controller is a separate machine and already has the public key file, run this in its checkout:

```bash
read -r -p 'Public-key file (full path): ' PUBLIC_KEY
make human-admin-key-file HUMAN_SSH_PUBLIC_KEY_FILE="$PUBLIC_KEY"
```

The helper accepts one OpenSSH public-key line, rejects private keys, and updates `admin.human_ssh_public_key` in the active configuration atomically.

## Verify the new login

After `make apply`, the configured account has a home directory and Bash shell, belongs to the `sudo` group, and can run sudo without a password through a validated file in `/etc/sudoers.d/`. Solo VPS sets `0700` on the account’s `.ssh` directory and `0600` on `authorized_keys`. It adds both public keys and preserves existing access during this phase.

Keep the provider session open. In a fresh workstation terminal, connect using the value of `admin.user`. If SSH offers the wrong identity by default, pass your workstation key with `ssh -i`.

=== "Linux / macOS"

    ```bash
    read -r -p 'Configured administrator: ' ADMIN_USER
    read -r -p 'VPS address: ' SERVER_IP
    ssh "${ADMIN_USER}@${SERVER_IP}"
    ```

=== "Windows PowerShell"

    ```powershell
    $AdminUser = Read-Host 'Configured administrator'
    $ServerIp = Read-Host 'VPS address'
    ssh "${AdminUser}@${ServerIp}"
    ```

In that new SSH session, run:

```bash
sudo -n id -u
```

Expect `0` without a password prompt. Also confirm access to the provider console or rescue mode. Continue with [SSH hardening](ssh-hardening.md) only after both checks succeed.

## If the new login fails

Keep the working provider or recovery session. Check that you used the configured administrator and the private key that matches the imported public key. If you imported the wrong public key, import the correct one through the working access path, then rerun `make apply` in the active controller checkout and test a fresh login again. Use the project configuration to reapply the entries that Solo VPS installs in `authorized_keys`. If an unwanted old key remains authorized, remove it only after confirming that your current key works.
