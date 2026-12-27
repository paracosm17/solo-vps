# One Coolify panel with a dedicated worker

This is a disposable KVM rehearsal. It uses two Ubuntu 24.04 amd64 guests. The guest called `edge` by the pair driver represents a **fresh application worker** here. It never runs the ingress profile. The ingress and second cluster in the example are declarations. No real provider, external DNS or application data are required.

## Dedicated worker with v1.3

Use a private, empty `LAB` with `.own-lab` as described in [the pair guide](README.md). Use a mode 0700 parent, the pinned Ansible controller in its `tools` directory and a clean full source checkout. Run only on your own disposable guests. Use the lab shell with `umask 077` from this directory. Do not run the v1.2 preparation steps below in the same pair. The command `pair.py boot` verifies the Ubuntu image, starts the controller first and links two guests over a private socket.

```bash
set -eu
python3 -Bu pair.py boot
git bundle create "$LAB/controller.bundle" HEAD
trap 'rm -f "$LAB/controller.bundle"' EXIT
python3 -Bu - <<'PY'
import pair as p
import v11_history as history

for name in p.NODES:
    p.pin(name)
history.LEGACY = p.BASE = p.lab.output("git", "rev-parse", "HEAD", cwd=p.ROOT)
p.provision(bundle=p.HOME / "controller.bundle")
p.fixture("probe")
history.patch("4.7.11")
history.patch("4.7.13")
PY
python3 -Bu nodes_pair.py copy note outage strict
python3 -Bu v13_worker.py init prepare
python3 -Bu v13_fault.py interstage harden
python3 -Bu v13_network.py keys login active source volume publication
python3 -Bu v13_fault.py override before after ack
python3 -Bu v13_accept.py legacy worker workload
```

The test-only `interstage` control assumes the stock inactive, disabled nftables service. `harden` interrupts after the play, tests a stopped engine and resumes on a new boot. `override` tests refusal on a stopped listener with a changed systemd drop-in. The three following injections stop during pause. The two real speakers on the private link are the controller and the worker. During the test the controller holds disposable keys on the guest. It also owns its own fixture token. Neither credential is for a real machine.

Only proceed after the independent application and controller checks pass. In this exercise the sample application is stateless. `drain` deletes only the lab's synthetic application, server record and panel key via the API. It does not remove the provider host. Wait for the brief preparation allowance to expire before confirming absence. If the panel still has a server or resource, stop to investigate. `finish-drain` acts as the application owner and explicitly removes only the expected disposable containers after archival. No worker command does that. Reboot ends any remaining test sessions. `replace` requires retirement and destroys the old disposable guest. It archives the disposable credential for one negative test. If repeating a cycle on a lab that already has an archive, review the old fixture before explicitly running `clear-previous` while the current listener is available.

```bash
python3 -Bu v13_accept.py copy refresh drain
# Once the enrollment window has elapsed and the lab operator confirms absence
python3 -Bu v13_accept.py refresh absent finish-drain
python3 -Bu v13_worker.py reboot retire reboot
python3 -Bu v13_network.py denied
python3 -Bu v13_accept.py replace
python3 -Bu v13_worker.py new prepare secure
python3 -Bu v13_network.py keys login source
python3 -Bu v13_accept.py stale legacy replacement workload
```

For a separate 26.04 check use a new empty lab with both guest forwards free. Prepare the same HEAD bundle and use `python3 -Bu v13_single.py boot source prepare secure platform onboard verify replay baseline`. The address adapter is confined to the isolated VM. Always use [the cleanup procedure](#cleanup) for both labs. See the [record of the actual runs](../../../reviews/v1.3-acceptance.md) for differences between the independent tests.

## Reproduction for v1.2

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
