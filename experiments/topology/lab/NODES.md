# One Coolify panel with a dedicated worker

This is a disposable KVM rehearsal. It uses two Ubuntu 24.04 amd64 guests. The guest called `edge` by the pair driver represents a **fresh application worker** here. It never runs the ingress profile. The ingress and second cluster in the example are declarations. No real provider, external DNS or application data are required.

## Reproduction

Follow the private directory, marker, QEMU and pinned cloud image prerequisites in [the pair guide](README.md). Use a clean lab, a full clone containing v1.1.0 and this experiment, and the directory containing `pair.py`. Do **only** the boot step from the old pair workflow. Do not run its `single`, edge or Mini steps. Keep `LAB` exported, `umask 077` and these guests inside the isolated controller. Package and image downloads require outbound access.

```bash
python3 -Bu pair.py boot
python3 -Bu - <<'PY'
import pair as p
import v11_history as history

for guest in p.NODES:
    p.pin(guest)
history.LEGACY = p.BASE = "2ae396338959c46ba1e5758d714e64ff4b87ef0b"
p.invoke("edge", """set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update -qq
apt-get install -y --no-install-recommends docker.io docker-compose-v2 git curl jq ca-certificates
systemctl is-active docker
docker compose version
""", root=True)
p.provision()
p.fixture("probe")
history.patch("4.7.11")
history.patch("4.7.13")
PY
python3 -Bu nodes_pair.py copy note outage strict setup test
python3 -Bu nodes_pair.py workload
python3 -Bu nodes_pair.py mismatch
python3 -Bu nodes_pair.py refresh test workload
```

The historical feed selects two real Stable targets. Checkpoints and nested PostgreSQL recovery precede promotion. The form exercise runs before API enablement, tests transactional preview, a saved description, and exact restoration through Livewire. The outage exercise temporarily stops the lab panel and confirms that a substitute host listener receives no connection. It uses a synthetic token and restarts the lab panel in a finalizer. The test-only override then recreates the lab panel with strict SSH checking. The fixture provisions a unique short-lived API token and a disposable dedicated key authorized from the private panel address. Use `refresh` after token expiry. Never copy these fixtures to a managed installation.

## Observations

The worker ran Docker 29.1.3 and Compose 2.40.3. The CLI at `b14fc7e` rejected ingress selection and incorrect approval. It registered one deployment worker, confirmed the stored host pin, requested validation without installation and saw the server transition from unusable to usable. A repeated apply and plan returned `NO_OP` and preserved the receipt inode and contents. The API listed exactly two servers. Coolify activated Sentinel on the worker.

A **separate** lab token with deploy rights created an application from the public nginx Alpine image. The worker served the expected HTTP body inside the container with no published port. The primary kept serving its canary and had no such container. The test did not transfer a live project, database, DNS record or route.

The negative test starts a temporary listener with a different host key on the isolated worker interface. It uses Coolify's own SSH connection helper in the panel container with an in-memory alternate port. It requires a host-key-specific refusal, a matching connection in the test listener's journal and no authenticated session. The stored port and trusted pin stay unchanged. This tests the connection helper, not every background job. Multiple groups, lost replies and local receipt retirement have synthetic coverage.

The [v1.2 acceptance record](../../../reviews/v1.2-acceptance.md) describes the second pair on the revised API transport, including the stopped-panel control and both deployments.

## Cleanup

Run `python3 -Bu pair.py destroy` even after a failure. Verify that both QEMU processes and the four loopback forwards are gone. Remove only the dedicated controller, its temporary keys, guest images, archives and diagnostic files. Never reuse the private controller directory or publish a lab dump.
