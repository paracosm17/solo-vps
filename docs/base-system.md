# Configure the Ubuntu baseline

The base stage of `make apply` sets the Linux hostname and timezone, refreshes APT metadata when the cache is more than an hour old, and installs the host tools needed by Solo VPS. Application runtimes belong in application images. A distribution upgrade is a separate maintenance operation.

## Set the hostname and timezone

Use `make paths` in the controller checkout to locate the active configuration. Edit the existing `server` section, preserving the other fields:

```yaml
server:
  host: YOUR_SERVER_IP
  hostname: solo-vps-01
  timezone: UTC
```

Replace `YOUR_SERVER_IP` with the VPS address used for SSH. `server.hostname` is the Linux hostname and is also used when naming the local server in Coolify. `server.timezone` is an installed timezone name, such as `UTC`.

## Apply and check

Run from the active controller checkout:

```bash
make apply
```

The host stage checks the configured hostname, the timezone files, and that `ca-certificates`, `curl`, `git`, `jq`, `lsof`, `rsync`, `sudo`, `tzdata`, and `unzip` are installed. You can check the baseline again later with `make verify`.

If verification reports the wrong hostname, compare `hostnamectl --static` on the VPS with `server.hostname` in the active configuration. For timezone discrepancies, compare `/etc/timezone` and the target of `/etc/localtime` with the configured zone. Apply the intended values through the controller so future checks agree with the running server.
