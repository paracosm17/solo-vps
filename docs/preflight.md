# Check the controller and VPS before changing them

Run `make doctor` from the Solo VPS checkout on your controller. For a same-VPS setup, use the session and checkout prepared for the current stage of [Quick Start](quick-start.md).

```bash
make doctor
```

The command checks the local tools, keys, configuration and single-target inventory. It then connects over SSH, gathers facts, and checks whether the current login is root or can run `sudo -n` as root. A successful run reports the target address, OS version, architecture, Python version and current login. Read the capability report for optional features you intend to use.

## Before the first run

Use a clean Ubuntu 26.04 LTS (recommended) or Ubuntu 24.04 LTS VPS on amd64 or arm64, or Debian 13 on amd64. Choose amd64 for agent setup. The Linux controller needs GNU Make and Git to download and prepare the source. Follow Quick Start to install prerequisites, run `make setup`, fill in the persistent configuration and import the workstation public key. The controller uses Python 3.12 or later. The target also needs a working OpenSSH server and Python for Ansible to gather its facts.

On the first run, the inventory should select the provider account. For the same-VPS command lineage, Quick Start shows `make use-bootstrap` and `make prepare-access` before `make apply`. A successful `make apply` switches the inventory to the configured administrator. Verify a fresh workstation login before enforcing SSH hardening.

## If the check fails

| First error | Where to look |
| --- | --- |
| Missing configuration, inventory, or public key | Run `make paths` in the active checkout. Check the files under the reported state directory and the fields in the active configuration. |
| SSH timeout or permission denied | Compare the inventory login and address with the current phase. Verify the controller’s SSH route, host key trust and identity. Use the provider console if the server is unreachable. |
| Missing facts or insufficient privilege | Confirm Python is present on the target. For a non-root account, test `sudo -n id -u` in a session as the inventory user and expect `0`. |
| Unsupported OS version or architecture | Use a supported VPS image. |
| Coolify capacity or runtime compatibility | After host setup and a hardened admin reconnect, use `make coolify-readiness` for the exact CPU, memory, disk, Docker, Compose and port checks. The first `make platform` also runs readiness. |

Use [Persistent state layout](state-layout.md) to locate the files and [Command reference](command-reference.md) to select the stage-specific command.
