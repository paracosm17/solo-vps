# Harden SSH safely

After `make apply`, the managed administrator has key-based access while existing access is still available. The next stage enables key authentication and disables root, password and keyboard-interactive login.

## Confirm both access paths

1. Open a fresh workstation session as the configured `admin.user`. Run `sudo -n id -u` and expect `0` without a prompt.
2. Open or verify the provider’s console or rescue access. Keep the existing working SSH session open while applying the change.

See [Configure administrative access](admin-access.md) if the new login fails.

## Activate the policy

From the retained controller session, in the prepared Solo VPS checkout, run:

```bash
SSH_HARDENING_CONFIRM=I_HAVE_VERIFIED_PROVIDER_RECOVERY SSH_HARDENING_ADMIN_LOGIN_CONFIRM=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN make secure
```

For the same-VPS setup, this also prepares the administrator’s workspace. The hardening workflow validates the effective OpenSSH configuration before reloading SSH, then verifies the new policy through the managed identity.

## Reconnect before continuing

Open a new workstation connection as the administrator using the same address and key you just verified. Run `sudo -n id -u` again and expect `0`. In the same-VPS setup, continue in the administrator’s `~/solo-vps` checkout. After this proof the retained session can be closed. Continue with [Coolify installation](coolify-installation.md).

If verification fails, keep the working session. Read the failed check for syntax, effective configuration or connectivity. The managed file is `/etc/ssh/sshd_config.d/00-solo-vps-hardening.conf`. If access is lost, inspect it from the provider console or rescue environment and follow your provider’s access recovery procedure. Revalidate a fresh login before further platform changes.
