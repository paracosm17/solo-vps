# Automatic security updates

Solo VPS enables Ubuntu’s `unattended-upgrades` during `make apply`. APT uses the Ubuntu release and security origins, including the relevant Ubuntu ESM security origins when available. The automatic policy excludes general `-updates`, `-proposed`, `-backports`, PPAs and third-party repositories. Docker and Coolify follow the separate [upgrade procedure](upgrades.md).

## Check the live policy

Run from the controller checkout:

```bash
make verify-updates
```

The check reads the effective APT policy and confirms that `apt-daily.timer` and `apt-daily-upgrade.timer` are active and enabled. Its report includes `reboot_required` and the update log directory, `/var/log/unattended-upgrades`. A passing check confirms configuration and timer state. Inspect the logs on the VPS if you need to know whether a particular update installed successfully.

Coolify’s **Automatic security updates** switch controls its own updater. Leave it off when Solo VPS manages the host with APT.

## Schedule a required reboot

The host keeps running when Ubuntu creates `/var/run/reboot-required`. Schedule the reboot for a time when you can reconnect and verify the server. Follow the checklist in [Incidents and maintenance](operations/incidents-and-maintenance.md), including an external application health check after reboot.

If verification reports extra APT origins or inactive timers, compare the effective configuration with `/etc/apt/apt.conf.d/99zz-solo-vps-unattended-upgrades` and inspect any local overrides. Keep Docker and Coolify version changes in the explicit lifecycle.
