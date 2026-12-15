# Hello app

A deliberately small application used to prove the Solo VPS deployment path.

## Contract

The container:

- listens on port `8080`;
- serves `GET /healthz`;
- returns a small JSON health response;
- does not need a database or persistent volume;
- is suitable for manual Coolify deployment and CI/GHCR smoke tests.

## Run the dependency-free tests

From the Solo VPS repository:

```bash
make test-example-app
make validate-example-app
```

## Exercise the container on a development workstation

From a Solo VPS development checkout, run `make smoke-example-app`. Use a local Linux Docker Engine with a system-wide Buildx plugin, a socket you can access and network access for the public BuildKit and Python images. The check uses a temporary Docker configuration without your registry login. It accepts a local Unix socket via `DOCKER_HOST` and rejects explicit non-default contexts.

Look for two successful starts and the final cleanup line. The same container runs as `65532:65532` with a read-only root filesystem. Each start must pass Docker health checks, loopback HTTP requests and a clean stop. The Dockerfile sets `app.py` to `0444` so a private checkout with `umask 077` also works.

On failure, use the printed run name to inspect any remaining test resources. The check removes its own container, image tag and temporary Buildx builder. A shared BuildKit image may stay cached. No image is published.

## Deploy it manually first

Use [Deploy your first application](../../docs/operations/first-app.md). The tutorial deploys this directory through Coolify before introducing CI/CD.

## Migration preflight

`migration_preflight.py` is the reference **Application migration preflight** hook. This sample has no database, so it reports no migration mutation and a `container-image-only` rollback scope.

A real stateful application must replace the hook with application-owned, non-mutating compatibility checks. Prefer expand/contract database changes; image rollback is not database rollback.

## Add CI/CD later

After the manual application path works, see [GitHub Actions + GHCR delivery](../../docs/ci-ghcr.md) and the [consumer workflow template](../../templates/github-actions/README.md).
