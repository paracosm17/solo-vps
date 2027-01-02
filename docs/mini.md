# Mini and Agent Autopilot

Keep **single** for one public VPS. Choose **Mini** when one application needs a dedicated HTTPS entry point. The same Coolify instance, database and files stay on the application VPS. The minimum is **two servers**. A third, predeclared standby is optional.

```text
client → HTTPS → HAProxy → WireGuard + TLS → Traefik → application
                  ingress                   prod · Coolify
operator → SSH ───────────────────────────→ 127.0.0.1:8000
```

**Allow a maintenance window.** Activation closes direct inbound TCP 80, 443, 6001, 6002, 8000 and UDP 443 on the origin. DNS stays with you. Existing routes and HTTP validation can stop working. Use a dedicated origin. Before activation, verify backups with a [restore](disaster-recovery.md), independent SSH access to the panel, provider consoles and certificate renewal without public HTTP. Both ingress hosts are trusted. They can read cookies and reach the shared private Traefik listener, including the panel virtual host. Public HAProxy accepts only the application.

**Check eligibility first.** A fresh wizard can start a newer Traefik. Only a host already on the exact qualified image is eligible. Keep other versions on single. Stop all older plays and writers. Do not publish application ports, add host listeners, secondary addresses, NAT rules or other proxies. Check every route before and after enrollment and every deployment. Mini supports up to 256 running containers. The proxy must publish exactly 80:80/tcp and 443:443/tcp. Mini checks current TCP listeners and Docker publications, plus the configured external HTTPS path. It does not continuously enforce new publications or inspect upstream NAT. The automatic SSH probe reads `/api/health`. Test your own browser login separately.

## Prepare both nodes

1. Use **Ubuntu 26.04, Ubuntu 24.04 or Debian 13 on amd64** on each node, IPv4 only, SSH 22 and UFW. On a clean application server finish the [wizard](setup.md) first. An existing verified wizard installation uses the same path. Both schemas require Reviewed Coolify 4.7.10 and Traefik 3.7.16 pinned by digest. Stop on a mismatch. Do not downgrade a Stable installation. Keep one exact application name with a fixed, non-secret HTTPS health response of at most 64 KiB. Hash the exact body, including its final newline.
2. Use a trusted Linux checkout of v2.4.0, Python 3.12+, OpenSSH, the project Ansible environment and pinned host keys. On each dedicated entry VPS use the following two stages. Set ROOT and OPS to absolute inventory paths for the same single host with their respective SSH users and verified keys. Set ADMIN to a private YAML file containing the admin mapping below. Replace every example value. Use a separate human key.

```yaml
admin:
  user: ops
  ssh_public_key_file: /private/automation.pub
  human_ssh_public_key: "ssh-ed25519 REPLACE_WITH_HUMAN_PUBLIC_KEY"
```



```bash
cd ansible
ansible-playbook -i "$ROOT" playbooks/ingress.yml -e "@$ADMIN" \
  -e solo_vps_ingress_stage=prepare \
  -e solo_vps_ingress_confirm=I_VERIFIED_DEDICATED_INGRESS_AND_CONSOLE
```

**Stop here.** Verify the provider console and a new interactive login with the human key. Verify `sudo -n true` using the automation key too. Keep the first connection open. Only then disable root SSH.

```bash
ansible-playbook -i "$OPS" playbooks/ingress.yml -e "@$ADMIN" \
  -e solo_vps_ingress_stage=secure \
  -e solo_vps_ingress_confirm=I_VERIFIED_DEDICATED_INGRESS_AND_CONSOLE \
  -e solo_vps_ssh_hardening_confirm=I_HAVE_VERIFIED_PROVIDER_RECOVERY \
  -e solo_vps_ssh_human_login_confirm=I_HAVE_VERIFIED_WORKSTATION_ADMIN_LOGIN
cd ..
```

Use the system HAProxy package without Docker at the ingress. Match the package series to the host. Ubuntu 24.04 uses 2.8, Ubuntu 26.04 uses 3.2 and Debian 13 uses 3.0. Configure the following prerequisites separately.

- Enable a dedicated wg-quick interface on both ends. Each has one private address, one peer and exactly the other address as AllowedIPs /32. Use separate keys and a UDP port other than 443. Restrict it to the peer.
- Install a root-owned 0600 PEM chain and matching private key at `/etc/solo-vps/ingress.pem` on the entry point. Use a unique key and a single DNS SAN equal to the app name with more than one hour left. Put the origin trust chain at `/etc/solo-vps/origin-ca.pem`. Use the same CA file on the controller. Verify app HTTPS through the private route first.
- Keep the panel reachable via an independent SSH tunnel. Check the full installation and the [backup plan](operations/offsite-backups.md) before enrollment.

## Validate the profile

Use absolute paths in a private directory. The executor must own all local input files, including CA files, with mode 0600. Use a separate plain file for each, no links. Replace the placeholders. For each host, obtain the second field of `/etc/ssh/ssh_host_ed25519_key.pub` from its trusted console. It is the base64 public key. Keep private keys on the executor.

The `"schema": 1` example binds every role to Ubuntu 24.04 amd64. For a new profile with another OS, set `"schema": 2`. Add `"system": "debian-13-amd64"` or the matching value `ubuntu-26.04-amd64` or `ubuntu-24.04-amd64` to each machine (`prod`, `ingress` and optional `standby.ingress`). Keep enrolled schemas unchanged. Complete pending maintenance and verify final receipts before enrollment.

```json
{
  "schema": 1,
  "policy": "DEDICATED_ORIGIN_SSH_PANEL_EXTERNAL_RENEWAL",
  "domain": "app.example.org", "panel": "panel.example.org",
  "path": "/ready", "marker": "<SHA256_HEX_LOWERCASE>",
  "interface": "wgsolo",
  "ca": "/private/ingress-ca.pem", "origin_ca": "/private/origin-ca.pem",
  "prod": {
    "host": "192.0.2.10", "port": 22, "probe_port": 443, "admin": "ops",
    "key": "/private/prod", "host_key": "<PROD_ED25519>", "address": "10.8.0.2"
  },
  "ingress": {
    "host": "192.0.2.11", "port": 22, "probe_port": 443, "admin": "ops",
    "key": "/private/edge", "host_key": "<EDGE_ED25519>", "address": "10.8.0.1"
  }
}
```

**Optional standby.** Before the first plan, add `standby` at the top level. Use another dedicated VPS prepared as above, its own CA and a second private WireGuard interface. The `peer` is the public WireGuard key of the standby. Editing an enrolled profile cannot add it later.

```json
{
  "standby": {
    "interface": "wgspare", "origin": "10.9.0.2",
    "peer": "<STANDBY_WIREGUARD_PUBLIC_KEY>", "ca": "/private/standby-ca.pem",
    "ingress": {
      "host": "192.0.2.12", "port": 22, "probe_port": 443, "admin": "ops",
      "key": "/private/standby", "host_key": "<STANDBY_ED25519>", "address": "10.9.0.1"
    }
  }
}
```

The first command after the variable assignment checks local inputs only. The second opens read-only SSH sessions. Expect `OFFLINE`, then `READY`. Review every effect, target and certificate before approving the exact plan. Choose manual activation **or** signed Autopilot.

```bash
profile="$HOME/.config/solo-vps/mini.json"
bin/solo-vps autopilot --profile "$profile"
bin/solo-vps mini plan --profile "$profile"
```

### Manual activation

```bash
bin/solo-vps mini apply --profile "$profile" --approve-plan "$PLAN_ID"
bin/solo-vps mini status --profile "$profile"
bin/solo-vps mini plan --profile "$profile"
```

Expect `ACTIVE`, then `OK` with 8/8 steps and zero remaining changes. Verify HTTPS, panel isolation and SSH independently before pointing DNS to the entry point. Plan for interruption between origin protection and your DNS change. On failure keep the same application writer. Repair the approved path. There is no automatic undo or supported reverse conversion. Never flush the filter, delete a receipt or force an update with an older checkout.

### Agent Autopilot

Use Bash and jq. Sign only the specific request you reviewed. Signed activation can resume within its original permit. After activation expiry or a certificate change, stop automation and hand off to a trusted operator for manual Mini review and resume. Never give an agent a wrapper that accepts arbitrary paths, arguments or shell commands.

Use a dedicated trusted executor account. Only it holds SSH keys and the private profile. Keep the signing key offline with the owner. Install the owner’s verified Ed25519 public key as `~/.config/solo-vps/autopilot/owner.pub` on the executor with directory 0700 and file 0600. Use a persistent local filesystem supporting file locks and O_TMPFILE. Keep the clock correct. An untrusted agent may receive filtered JSON or invoke a fixed approved wrapper. Giving it the executor account or arbitrary sudo lets it bypass this policy.

```bash
umask 077
set -C
permit="$HOME/.config/solo-vps/activation.json"
set -o pipefail
bin/solo-vps autopilot plan --profile "$profile" |
  jq -ec 'select(.reason_code=="READY") | .permit // error("no permit")' > "$permit"
```

Send only this request to the owner over a trusted channel. Compare action, plan ID against an independent plan, generation, operation and expiry. Sign the exact bytes on the owner’s machine using the path to the copied request. Return the detached .sig alongside the original on the executor. Use fresh filenames for each approval. Keep both private.

```bash
ssh-keygen -Y sign -f "$OWNER_SIGNING_KEY" -n solo-vps-autopilot-v1 "$permit"
```

Run on the executor within 900 seconds. Retry only with matching receipts. A request admitted before expiry can finish. No further effects are admitted after expiry.

```bash
chmod 600 "$permit" "$permit.sig"
bin/solo-vps autopilot run --profile "$profile" --permit "$permit"
bin/solo-vps autopilot status --profile "$profile"
```

## Automatic Recovery · prepare a private standby

On the trusted controller, a supervisor or the owner can trigger a one-shot recovery. There is no built-in daemon. The application host, spare, executor and their records must survive. A fresh request can be signed during an outage using the verified 8/8 membership. Use the same signing procedure with a new filename and the replacement action. The recovery command checks for three failed HTTPS probes of the main route before starting.

```bash
permit="$HOME/.config/solo-vps/standby.json"
bin/solo-vps autopilot replacement-plan --profile "$profile" |
  jq -ec 'select(.reason_code=="REPLACEMENT_PLAN") | .permit // error("no permit")' > "$permit"
```

After separate owner approval and signature verification by the executor, the expected outcome is `REPLACEMENT_READY`.

```bash
chmod 600 "$permit" "$permit.sig"
bin/solo-vps autopilot recover --profile "$profile" --permit "$permit"
bin/solo-vps autopilot replacement-status --profile "$profile"
```

This proves private TLS through an SSH-forwarded Unix socket with no listener on 443. **Traffic is unchanged.** The old ingress remains unfenced. No DNS change, provider takeover, panel or database restore occurs. Preserve both systems. A separate operator procedure must fence and revoke the old ingress, move the endpoint and verify external HTTPS. Never send live traffic to this private socket.

## Continue safely

- Exit 2 means stop and inspect the reason. `PROD_ONLY` gives partial evidence. Restore connectivity and repeat status. For Mini, resume the exact pending operation with `bin/solo-vps mini resume --profile "$profile" --operation "$OP"`. With `REAPPROVE_CERT`, first review and run `mini reapprove` with both `--operation` and `--approve-plan`. Do not change code mid-operation.
- For renewal keep the last good key pair. Validate the new chain, hostname and key, replace the PEM atomically, run `sudo haproxy -c -f /etc/solo-vps/ingress.cfg`, then `sudo systemctl reload solo-ingress`. Recheck status. On failure restore the saved pair and verify again. `CERT_NOT_LOADED` means the live server presents another leaf. After a paused replacement, request a new signature for the same intent and operation if the leaf or expiry changes. A lost final response can leave the executor without .done. A verified remote 3/3 with matching operation is sufficient. Do not start again.
- Each result is JSON. FULL applies all steps, RESUMED applies the remainder, RECHECK verifies, REPEAT confirms a completed permit and SIMULATED is offline. Inspect the role files under `/etc/solo-vps/` on each enrolled node. POINTER_CONFLICT preserves an existing home note. Other agents can ignore the guides.

For an interrupted standalone Ansible play, stop every controller and inspect effects. From the ansible directory read the receipt with the first command. After confirming a new boot through the recovery console, only the exact reviewed fingerprint can release the child claim. The guided parent operation stays reserved.

```bash
ansible-playbook -i "$OPS" playbooks/recover-play.yml --check
ansible-playbook -i "$OPS" playbooks/recover-play.yml \
  -e "solo_vps_play_receipt=$RECEIPT" \
  -e solo_vps_play_recovery_confirm=I_STOPPED_ALL_CONTROLLERS_AND_REVIEWED_EFFECTS
```
