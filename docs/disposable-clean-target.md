# Disposable clean-target proof on amd64

**RU** · Подготовьте отдельный чистый сервер amd64 с Ubuntu 24.04, Ubuntu 26.04 или Debian 13 и доступ к консоли провайдера. Сверьте ключ хоста, кодовое имя системы, архитектуру ядра и пакетов. Для каждого прогона нужен свой сервер. При установленном UFW продолжайте только при `Status: inactive`. Результат охватывает исходную настройку, защиту SSH и повторный запуск с `changed=0`. Установку Coolify проверяйте отдельно.

**EN** · This **provider-neutral** integration harness covers CRIT-004 on fresh amd64 hosts. Provision a separate Ubuntu 24.04, Ubuntu 26.04 or Debian 13 VPS for each run. Secure access to the provider console. Verify the host key, distribution codename and both kernel and package architectures. If UFW is present, require `Status: inactive`. The sanitized evidence covers bootstrap, SSH hardening and a repeat with `changed=0`. Test Coolify separately. The harness leaves provisioning and removal to the operator.

**简体中文** · 每次测试请准备独立的全新 amd64 服务器，安装 Ubuntu 24.04、Ubuntu 26.04 或 Debian 13，并确认可使用服务商控制台。核对主机密钥、发行版代号、内核和软件包架构。若已安装 UFW，仅在 `Status: inactive` 时继续。验证范围包括基础配置、SSH 加固以及重复执行时的 `changed=0`。Coolify 安装需单独验证。

**RU** · Остановитесь при существующем каталоге Coolify, состоянии Solo VPS или Docker, текущем либо прежнем файле настройки SSH. Висячие ссылки на проверяемых путях тоже блокируют запуск. Отказ root требует ответа SSH об отклонении ключа. Потеря сети и смена ключа останавливают проверку.

**EN** · An existing Coolify directory, Solo VPS or Docker state, either SSH drop-in, or a dangling link at a checked path blocks the run. Root denial requires an SSH public key rejection. A lost connection or a changed key stops the test.

**简体中文** · 若已存在 Coolify 目录、Solo VPS 或 Docker 状态、新旧 SSH 配置片段，或检查的路径上有失效的符号链接，测试将停止。确认禁止 root 登录需要 SSH 明确拒绝公钥。网络中断或密钥变化均会使测试停止。

**When to run it:** use this harness when an operational change needs new clean-target evidence. Review the current gates in `ROADMAP.md` and the [release process](release-process.md) first. A temporary VPS can be reimaged and reused for restore, upgrade and clean-user scenarios; documentation-only changes do not require a new server.

The target is **one-shot**. Do not point this command at an existing production/staging host and do not reuse a target that already contains Docker, Coolify, an active UFW policy, the managed admin, or Solo VPS host state.

For private host testing, the [Solo VPS Test Lab](testing.md#solo-vps-test-lab) can supply a local KVM guest and a serial console. Keep the VM provenance with each result. Independent public DNS, external notification and provider recovery checks have separate release requirements.

## What the proof covers

The harness performs this controlled sequence from a separate Linux controller:

```text
explicit disposable marker + provider recovery acknowledgement
→ verify provider-console Ed25519 host-key fingerprint
→ verify Ubuntu 24.04 / noble, Ubuntu 26.04 / resolute or Debian 13 / trixie on native amd64
→ refuse the current controller and configured production target
→ controller QA check
→ bootstrap identity doctor
→ first bootstrap
→ managed-admin verify
→ exact ephemeral human-key admin login
→ proof-gated SSH hardening
→ verify-ssh
→ exact human-key admin reconnect
→ direct root SSH denial
→ security audit
→ second bootstrap
→ require changed=0 / failed=0
→ final verify + audit
→ sanitized evidence JSON
```

Coolify is not part of this core proof. Backup restore, observability credentials, application delivery and release-candidate Coolify replay remain separate integration layers. The purpose here is to make the critical host/bootstrap/SSH/idempotency path reproducible before adding a larger disposable platform test.

## Safety boundary

The harness has several independent refusal gates:

- exact destructive-test confirmation;
- exact provider-console/recovery acknowledgement before SSH hardening;
- a target marker at `/root/.solo-vps-disposable-clean-target` owned `root:root` with mode `0600`;
- the marker value must equal the run-specific target id supplied to the harness;
- target OS must be Ubuntu 24.04 LTS (noble), Ubuntu 26.04 LTS (resolute) or Debian 13 (trixie) with `x86_64` and `dpkg --print-architecture` reporting `amd64`;
- Docker, both Solo VPS SSH drop-ins, `/data/coolify`, management state, the managed admin and active UFW state must be absent;
- the target must not resolve to the current controller;
- if the normal external Solo VPS config exists, the target must not match its configured production host/IP;
- SSH uses a temporary `known_hosts` file with `StrictHostKeyChecking=yes` and requires the Ed25519 fingerprint copied from the provider console.

The proof does not disable SSH host-key checking and does not silently adopt an unknown server.

## Inputs that remain private

The bootstrap private key is read from an explicit controller path. The harness generates two additional temporary Ed25519 identities: one automation identity for Ansible after bootstrap and one exact human-login test identity. Their private halves live only in a temporary controller directory and are deleted when the process exits.

The generated evidence intentionally retains none of the following:

- target IP/hostname;
- disposable marker value;
- SSH host-key fingerprint;
- bootstrap or generated private-key paths/contents;
- generated public-key payloads;
- raw Ansible/SSH command logs.

On a failed command, a bounded sanitized tail is printed to the maintainer terminal for diagnosis. The harness leaves the disposable VPS intact on failure so provider-console recovery and targeted inspection remain possible.

## Prepare a fresh target

Create a fresh VPS with provider console or rescue access. The standard proof uses SSH port 22. Configure a temporary provider/bootstrap SSH public key during provisioning and keep its private half on the controller.

From the **provider console**, obtain the target Ed25519 host-key fingerprint:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
```

Record only the `SHA256:...` value.

Choose a non-secret run id on the controller, for example:

```bash
DISPOSABLE_TARGET_ID="clean-$(date -u +%Y%m%d%H%M%S)-$(python3 -c 'import secrets; print(secrets.token_hex(4))')"
printf '%s\n' "$DISPOSABLE_TARGET_ID"
```

Create the marker on the **disposable target** through the provider console:

```bash
install -m 0600 -o root -g root /dev/null /root/.solo-vps-disposable-clean-target
printf '%s\n' '<DISPOSABLE_TARGET_ID>' > /root/.solo-vps-disposable-clean-target
```

Do not create this marker on a maintained VPS.

## Run the source checks first

From the Linux controller that contains the Solo VPS source and its pinned QA toolchain:

```bash
make validate-disposable-clean-target
make test-disposable-clean-target
make qa-check
```

These commands do not contact or change a server.

## Run the controlled proof

The destructive proof target is intentionally absent from normal `make help`. Supply every target-specific value explicitly:

```bash
make prove-disposable-clean-target \
  DISPOSABLE_TARGET_HOST='<fresh-vps-host-or-ip>' \
  DISPOSABLE_TARGET_BOOTSTRAP_USER='root' \
  DISPOSABLE_TARGET_BOOTSTRAP_IDENTITY_FILE="$HOME/.ssh/solo-vps-disposable-provider" \
  DISPOSABLE_TARGET_HOST_KEY_SHA256='SHA256:<provider-console-fingerprint>' \
  DISPOSABLE_TARGET_ID='<DISPOSABLE_TARGET_ID>' \
  DISPOSABLE_TARGET_CONFIRM=I_HAVE_REVIEWED_THE_DISPOSABLE_CLEAN_TARGET \
  DISPOSABLE_TARGET_PROVIDER_RECOVERY_CONFIRM=I_HAVE_VERIFIED_DISPOSABLE_PROVIDER_RECOVERY
```

Use the provider's actual initial account instead of `root` when necessary; it must have passwordless non-interactive sudo. The proof still attempts a direct `root` SSH connection after hardening and requires it to fail.

A successful run ends with:

```text
PASS CRIT-004 disposable clean-target core proof
  target_address_retained: false
  generated_private_keys_retained: false
  raw_command_logs_retained: false
  second_bootstrap_changed: 0
  second_bootstrap_failed: 0
  sanitized_evidence: .../clean-target-evidence.json
```

The JSON is the public-safe evidence artifact. Review it before sharing it.

## Evidence location

By default the harness writes outside the source checkout:

```text
~/.local/share/solo-vps/evidence/disposable-clean-target/<target-id>/clean-target-evidence.json
```

An explicit `DISPOSABLE_TARGET_EVIDENCE_DIR` override may be used for a private CI artifact directory. The harness refuses an evidence path inside the Solo VPS source checkout.

The evidence records first/second bootstrap recaps, hardening/reconnect/root-denial/audit outcomes, source fingerprint and scope boundaries. It does not store raw logs.

## Failure handling

If the proof fails after mutation:

1. do not rerun the whole proof immediately;
2. keep the disposable VPS alive;
3. use provider console/rescue and the sanitized failure tail to identify the failed checkpoint;
4. preserve the target only long enough for diagnosis;
5. destroy it and provision a new supported target for the next clean run.

The clean-state gate intentionally rejects an already-mutated target. A second run on the same server is not clean-host evidence.

## Disposal

Solo VPS deliberately **does not create or destroy** provider resources. After a successful evidence review, **destroy the VPS** in the provider control plane and delete/revoke any temporary bootstrap key that existed only for this test.

Do not leave the disposable host running merely because the proof passed; it is not a maintained Solo VPS environment.
