# Private service transfer rehearsal

Use the [dedicated worker pair](NODES.md) after successful panel validation, worker enrollment and a sample deployment. Keep the synthetic accounts, application host marker, test API and tools on both disposable guests until these checks finish. Use the controller's existing private `LAB` with its `.own-lab` marker, two separate guest disks, temporary keys, `age` and a full checkout of the revision under test. Work in this directory. The fixture names `prod` and `edge` refer only to the panel guest and worker guest. No production connectivity, real domains or owner data are needed.

Check space and memory in the controller and both guests. Build the synthetic image once and transfer it in memory. Install the lab outbound block on both machines before creating application services. Its systemd dependency is only for these guests. Keep administrative SSH and the panel's private deployment path working.

```bash
set -eu
umask 077
df -h "$LAB"
du -sh "$LAB"
python3 -Bu v14_pair.py images isolate
python3 -Bu v14_checks.py fence
```

For each complete attempt use a fresh lowercase `V14_SET` of up to eight letters. Do not run simultaneous controllers or reuse a partially finished set. The driver requests synthetic resources using Coolify's local API. It changes only the web image, web command, slot and local pull policy in the template. The application serves a private test endpoint inside its container.

```bash
export V14_SET=sealed
python3 -Bu v14_pair.py copy init deploy config ready
python3 -Bu v14_checks.py seed initial outbound
python3 -Bu v14_pair.py plans
python3 -Bu v14_run.py backup first back fresh
python3 -Bu v14_fault.py before reboot release password finish reboot
python3 -Bu v14_reverse.py unhealthy fresh stage granted reclosed finish after-boot
python3 -Bu v14_approval.py prepare stage refused interrupted finish
```

`backup` restores the independent encrypted fixture in a temporary networkless database. `first` and `back` exercise the return. `fresh` allocates a new receiver. The fault driver kills the controller after real host effects. The publication test also exits the remote interpreter after replacing the destination receipt and injects a directory sync error in a new process. Reboot checks restart both guests in sequence. The reverse exercise uses a fresh service on the original host. It intentionally stops the handler with the database login and directory grant in place and again after re-fencing. After both guests reboot once more, a fourth independent transaction must commit and its file must be readable on the new writer. These injections do not model physical loss of a disk or controller.

The last service starts only after the previous receiver has accepted the fourth record. The driver waits for both the database health check and a working web container before checking the closed gate. It verifies that a directory sync error blocks an already approved activation, interrupts the return after granting access and checks a fifth record after the original service has reopened.

If interrupted, inspect both receipts, application state and the exact command that failed. Use a fresh plan. Never reset a gate for a retry. Preserve the guest resources until verification ends, then remove only the owned disposable pair with the cleanup procedure in [the lab guide](README.md). The entire lab directory is private, including transfer copies and decryption fixtures. Keep only redacted counts and outcomes.
