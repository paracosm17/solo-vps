# Docker on the managed VPS

Solo VPS manages the host Docker packages, services and daemon settings. Coolify uses Docker to run applications and manage container networks. The supported host is Ubuntu 26.04 LTS or 24.04 LTS on amd64 or arm64, or Debian 13 on amd64. The current integration requires Docker Engine 29.x and the Docker Compose plugin at version 2.24.4 or later.

## What the host baseline installs

`make apply` uses the Docker repository for your system, Ubuntu or Debian for `docker-ce`, `docker-ce-cli`, `containerd.io`, `docker-buildx-plugin` and `docker-compose-plugin`. The fresh-host check refuses conflicting packages such as `docker.io`, `podman-docker`, or separately managed `containerd` or `runc`. Keep an existing runtime and its containers intact while planning a migration to a clean host.

The managed daemon configuration at `/etc/docker/daemon.json` is:

```json
{
  "live-restore": true,
  "log-driver": "local",
  "log-opts": {
    "max-size": "20m",
    "max-file": "5"
  }
}
```

New containers using the daemon’s default logging settings get bounded local logs. Use [retained application logs](operations/observability.md) when you need searchable history beyond the host’s local log files. Docker group membership gives root-equivalent access and is granted to the already privileged managed administrator.

## Check the running host

From the active controller checkout, run:

```bash
make verify-docker
make audit
```

The first command checks the Docker baseline, including the Engine/Compose versions and daemon settings. The audit inspects which container ports are actually published. Keep normal application ports internal to Docker and expose HTTP/HTTPS through the Coolify proxy. See [Firewall and public ports](firewall.md).

If verification rejects the installed major version, compare the version against the current [Upgrade guide](upgrades.md) before touching packages. If daemon settings differ, review the active `daemon.json` and the service configuration under the Solo VPS ownership boundary before reconciling the host.
