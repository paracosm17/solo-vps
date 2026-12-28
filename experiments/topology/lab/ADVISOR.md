# Compare a controller and a deployment worker

This exercise uses [the delegated job lab](DELEGATION.md) after privilege withdrawal. It requires the same private Linux controller and synthetic databases, KVM, QMP, the four loopback ports 28220, 28221, 28440 and 28441, and the [worker tooling](NODES.md). The guests have 6144 and 2304 MiB of RAM. Keep enough additional headroom for QEMU and the controller. Work from this directory on the candidate checkout. Verify the path, ownership and creation marker of `$LAB` each time. Never use real data, panel access, worker addresses or a public route.

The provisioner on this disposable controller was v1.6.0. Rehearse two known Stable responses only. Both updates run against the guest with independent copies outside it. The feed adapter supplies the two version choices. No tag is downgraded. Never substitute a moving release for this fixture.

```bash
set -eu
umask 077
df -h "$LAB"
du -sh "$LAB"
free -h
python3 -Bu - <<'PY'
import pair as p
import v11_history as history
p.BASE = history.LEGACY = "946328835aa679201f3e7e78720eb9c066c86303"
p.fixture("probe", "heartbeat")
p.invoke("prod", "sudo -n test ! -e /etc/sudoers.d/solo-agent-lab")
history.patch("4.7.11")
history.patch("4.7.13")
PY
```

Make the synthetic panel the only controller. First test a native form and the failure of a read against a stopped panel. The owner fixture supplies the effective SSH setting on an empty registration before adding a new worker. It uses the private environment of the disposable panel and its three ordinary Compose files. It checks the image, rendered setting and running Laravel configuration. The product does not change the global policy or add an override. A later test of ordinary administration replaces the panel container on purpose. Verify the policy again before using the placement projection.

```bash
python3 -Bu nodes_pair.py copy note outage
python3 -Bu v18_strict.py configure
python3 -Bu - <<'PY'
import pair
pair.start("edge", pair.lab.image(pair.HOME, "24.04")[0])
PY
python3 -Bu v13_worker.py init prepare secure
python3 -Bu v13_network.py keys login source
python3 -Bu v13_accept.py legacy worker workload
python3 -Bu v18_strict.py recreate
python3 -Bu v13_network.py login
python3 -Bu v13_accept.py test
python3 -Bu v18_advisor.py
```

After creating a round the driver accepts each clock check only if it completes within 12 seconds and the guest clock has reached the start of that round. A final SSH timeout can take longer. It leaves the original timestamps intact. If a reading is too old or in the future, check clock synchronization and start a fresh round. Do not reuse earlier samples.

The driver checks every tracked file under `scripts/` and the launcher against the copy used by the panel reader before and after the comparison. Guest samples use an archive of the same controller checkout. The previous bootstrap and maintenance executors remain separate. The timing budget covers TLS, sending and receiving together after delivery of the test certificate. This does not time initial TCP, SSH or DNS setup.

The supplier of each host sample and the consumer of the report must agree on the round and the observed host. The test confirms the real single-controller status and the one separately enrolled worker. It measures one declared filesystem per guest at the Docker and containerd data directories. It checks refusal for a symlink and the volatile `/run` mount. It times requests to a synthetic TLS responder over an established pinned SSH channel. The certificate is supplied through that channel. SSH setup and certificate delivery precede timing. It checks a common interval for both series, then changes synthetic budgets, availability and inputs. The tariffs, workload requirements, future capacity and owner readiness are artificial. This does not measure a production route or the response time of a real end user. A successful estimate does not authorize a transfer.

Check `du -sh "$LAB"`, free space and available memory. Preserve the marked pair only for the next scheduled reliability test. Otherwise stop it with `python3 -Bu pair.py destroy`, confirm QEMU and the loopback listeners are gone and remove this run's private resources according to the [cleanup guide](README.md).
