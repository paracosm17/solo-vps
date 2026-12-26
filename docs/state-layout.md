# Files and installation state

A fresh clone gives you the project files. To manage an existing VPS you also need its configuration, inventory and operation records. Application data lives on the VPS itself.

## Find your files

On the Linux controller, open the project as the account used for setup. During the first installation the VPS itself may be the controller. Run the following before switching directories or users.

```bash
make paths
```

Check `source`, `data`, `config`, `inventory` and `state`. Each user has a different home directory. If a path looks wrong, check the current account and environment before running `make init` or registering a server.

## Default Linux layout

The example assumes a checkout at `~/solo-vps` and no environment overrides. The default data root is `$XDG_DATA_HOME/solo-vps` or `~/.local/share/solo-vps`. You can override it with `SOLO_VPS_DATA_DIR`. Some directories appear only after you enable the corresponding feature.

```text
~/.local/share/solo-vps/
├── config/
│   ├── config.yml
│   └── hosts.yml
├── toolchain/
├── sops/
├── secrets/
│   ├── backup.enc.yaml
│   ├── metrics.enc.yaml
│   └── observability.enc.yaml
├── evidence/
│   └── disposable-clean-target/
└── state/
    ├── cli/
    └── database-backups/
```

- `config/` holds installation settings and the Ansible inventory. Keep both outside Git.
- `toolchain/` contains the local tools. `sops/` records policy and public recipients. `secrets/` contains encrypted bundles. Keep the [private age key](secrets-sops-age.md) separately.
- `evidence/disposable-clean-target/` belongs to the optional maintainer test environment.
- `state/database-backups/` holds small ownership records for Solo VPS-managed Coolify backup schedules. Solo VPS does not store database or S3 credentials there.

## CLI state

Under `$SOLO_VPS_STATE_DIR/cli/`, `installation.json` identifies the registered release and points to its source, configuration, inventory and Ansible environment. The launcher bundle in `~/.local/lib/solo-vps-cli/` can be newer. See [registration](command-reference.md).

The CLI directory is private (`0700`) and its files use `0600`. `reports/latest` points to the last completed report. `reports/.metadata/` holds the corresponding structured results and integrity information. If the first report was interrupted, identical registration inputs can finish publishing it locally.

If `operation-journal.json` exists, preserve it. An unsupported newer journal format blocks planning. Inspect [the last operation](operations/status-and-logs.md) before trying another change.

## Files on the VPS

| Path | Purpose |
| --- | --- |
| `/data/coolify/` | Files used by the panel and its services |
| `/etc/solo-vps/backup/` | Backup settings and credentials accessible only to root |
| `/run/solo-vps-docker-api/` | Socket for the optional log collector |
| `/etc/tmpfiles.d/solo-vps-observability.conf` | Rules that recreate the socket directory at boot |

## Change the checkout safely

1. Keep the original checkout and back up the controller state. Preserve the wizard’s original files and any unfinished operation records.
2. Follow the [upgrade guide](upgrades.md) to prepare a separate, verified release. Compare `make paths` from both directories under the same account.
3. Check the controller and run `make doctor` before a host change. If paths or versions differ unexpectedly, stop and resolve the discrepancy.

Reverting the source directory leaves running containers and databases unchanged. For a lost VPS use the [recovery guide](disaster-recovery.md).
