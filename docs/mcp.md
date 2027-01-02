# Launch a bot with Solo MCP

**[One Coolify panel, separate ingress and multiple application servers](regional.md)** · Call `solo_cluster` for CPU, RAM and disk readings. Give `solo_plan` a region or node. The profile checks the destination, Docker network and declared backup region. A private SSH link reaches servers behind NAT. A single VPS remains the default.

Ask your agent to check what the bot needs and show a plan for a single instance if it uses long polling. Start with a verified full Solo VPS v2.4.0 checkout on Linux or WSL, system Python 3.12+ and a client that can launch a local MCP server over stdio.

```bash
bin/solo-vps mcp start --goal poll
bin/solo-vps mcp config
```

With no profile the first command returns `CONNECT_COOLIFY` and `authority=NONE`. The second prints a secret-free `mcpServers` entry with absolute paths. Add it to a trusted client, restart the client, call `solo_start` and check for seven tools. Clients with separate fields need `command` and the `args` array. Use the controller CLI for HTTP-only clients. Keep stdio private.

## Choose connections by task

Call `solo_connections` with a `goal`. An agent can use a plugin already authorized in your client. Confirm ownership and scope with the provider. Solo cannot install or restrict third-party plugins.

| Goal | What to connect |
| --- | --- |
| `setup` | [Console, SSH and panel DNS](setup.md). Enable Coolify MCP after setup. |
| `poll` | Reviewed image, outbound network, Coolify and one secret. No incoming port or bot hostname required. |
| `private-repo` / `ci` | Check the panel’s GitHub App first. Choose one repo and one trigger for the [build](ci-ghcr.md). |
| `website` / `webhook` | Manual or provider DNS, HTTPS and a [site check](operations/first-app.md). Verify webhook signatures. |
| `backup` / `nat-link` | Follow the separate [restore](backups-restic.md) or [private link](nat-link.md) procedure. |

The default profile supports writes for `poll`. A regional profile adds `site` for a private application on port 8080. Check DNS and public HTTPS separately. Start with `solo_start` and use `solo_status` for a fresh observation.

## Connect the panel and select the target

Writes are for one active standalone application host. Before `bind` and every signature verify the role and exclude another launch, quarantine and recovery. Server 0 identifies topology. Region and absence of migrations are owner declarations. Exclude Mini, workers and standby nodes.

Run owner commands in a trusted controller terminal. `~/.local/share/solo-vps/mcp` stores tokens and the variable value in plaintext with modes 0700/0600. Keep it outside Git. For another bot use a separate absolute path with `mcp --state /path/to/private/profile` in every command including `config`. The process can access tokens and administrative SSH. Deny the model shell access under that identity, file access and signing keys. Use only credential-free discovery with an untrusted client.

1. Enable [Coolify MCP](https://coolify.io/docs/mcp/setup) on 4.7.10 or 4.7.13, allow only the controller and create a dedicated token. Start with `read`. Launch needs `deploy`, creation or editing also needs `write` and matching user rights. Exclude `read:sensitive` and `*`. REST can stay off. Supply the HTTPS origin without `/mcp`, paths or trailing slash. Keep access protections enabled.
2. Check a dedicated SSH alias with pinned host key and `sudo -n /usr/bin/python3 -IB -` on the panel host. The probe only reads data, but the privilege is root-equivalent. Never grant this sudo rule to an agent. The target must be the panel’s local Docker server 0. Select UUIDs explicitly if several targets exist. Stop on incomplete visibility.

Before binding and after any restore or routing change, verify that HTTPS and SSH reach the same panel instance. Keep a single route with no balancing or failover throughout the operation. A restored database can share UUIDs and the token. Automated checks cannot distinguish such instances. Stop before signing if uncertain.

Coolify must mark the local server reachable and usable. Before a write Solo checks for the server’s SSH key record in the same team. That check does not exercise the panel’s SSH login. Verify connectivity in Coolify before signing. If a job ends in `failed`, correct the cause and review the queue before creating another plan.

```bash
bin/solo-vps mcp connect --panel https://panel.example.com
bin/solo-vps mcp inventory --server "$SERVER" --project "$PROJECT"
```

Take `SERVER` and `PROJECT` from the first reply, `DESTINATION` and `ENVIRONMENT` from the second. Set `IMAGE` to a reviewed reference like `ghcr.io/example/bot@sha256:` followed by 64 lowercase hex digits. Docker on the host needs pull access. Replace `XX` with the actual country code and `solo-panel` with your SSH alias. Verify placement independently. `OWNER_PUB` points to the owner’s separate Ed25519 public key. Keep the private key on the signing device.

```bash
bin/solo-vps mcp bind --name support-bot --ssh solo-panel --owner-key "$OWNER_PUB" \
  --server "$SERVER" --project "$PROJECT" --environment "$ENVIRONMENT" \
  --destination "$DESTINATION" --region XX --image "$IMAGE" --exclusive
bin/solo-vps mcp secret
bin/solo-vps mcp status
```

`--exclusive` confirms the owner ruled out other consumers, migrations, competing deployments and CI triggers. Maintain this condition through verification. Add `--app "$APP"` for an existing compatible application. Enter `BOT_TOKEN` only at the hidden `secret` prompt. Set `--variable` at binding for a different name. An existing value in Coolify stays unchanged.

## Authorize one launch

Call `solo_plan` with `action=launch` or run the command below once. A new plan supersedes any previous approval. Set `OP` to the returned `operation`.

```bash
bin/solo-vps mcp plan --action launch
bin/solo-vps mcp review "$OP"
```

Review the target, binding, variable name, digest and provenance, steps, downtime and recovery. Privately transfer the original `~/.local/share/solo-vps/mcp/$OP.json` to the signing device. Review this exact file independently of chat. `OWNER_KEY` is the path to the separate private key on that device. Return only `.sig` to the controller.

```bash
ssh-keygen -Y sign -f "$OWNER_KEY" -n solo-vps-mcp-application-v1 "$OP.json"
```

Import the signature on the controller within 10 minutes of planning. `solo_apply` and `solo_operation` accept just `operation`. The equivalent terminal commands follow. To revoke before execution run `bin/solo-vps mcp revoke "$OP"`. `OPERATION_ACTIVE` means revocation is unconfirmed. Revocation does not cancel submitted work.

```bash
bin/solo-vps mcp import-signature "$OP" "$OP.json.sig"
bin/solo-vps mcp apply "$OP"
bin/solo-vps mcp operation "$OP"
```

While `WATCH` persists repeat only `operation`. `RUNNING` confirms a finished job, one new instance and its image at observation time. A saved receipt is historical. Repeat `solo_status` for current state. With `delivery=UNVERIFIED`, send a unique test message to an approved recipient and check the reply. A repeat plan reporting `NO_CHANGE` adds no work.

### Update, rollback and lost replies

Finishing as `RUNNING` or `STOPPED` requires the original panel binding. If an instance, token or permission change causes `CHECK_BINDING`, leave the record open. Verify both endpoints and the queue, then use manual review below. Binding an existing application saves only its UUID. Rollback requires an image previously confirmed as `RUNNING` in this profile. On `NO_PREVIOUS_IMAGE`, independently verify the desired digest and prepare a separate launch plan.

1. Request `plan --action stop`, sign separately and wait for `STOPPED`. Expect downtime. Then use `plan --image "$NEW_IMAGE"` within the same repository and a new signature. To return, stop the running version and choose `plan --action rollback`. After an unsuccessful update verify the last working digest first. Image rollback cannot restore application state or external data.
2. On lost replies call `solo_operation` with the original ID. For `RECONCILE_ONLY` the owner checks the resource, variable, activity and queue in Coolify, waits for outstanding requests to settle and stops that specific application if needed. Avoid a second launch.
3. Run `bin/solo-vps mcp close "$OP"` in a private terminal. Review `$OP.close.json`, sign it the same way and within five minutes run `bin/solo-vps mcp close "$OP" --signature "$OP.close.json.sig"`. `REVIEWED` closes the local record without changing the panel. Start with fresh `status`.

On `CHECK_HOST_PROBE`, `CHECK_RUNTIME` or `CHECK_APPLICATION` after `apply`, establish actual state first. Identify the exact UUID from the binding and receipt. Inspect the Coolify queue. If an instance runs but verification fails, the owner stops it via Coolify, confirms container removal and no active jobs, then repeats `operation`. Use `close` for an unresolved record after manual review. If the UUID is ambiguous, stop nothing.

## Optional read-only checks

```bash
bin/solo-vps mcp provider github --repo "$REPO" --repo-id "$REPO_ID" \
  --workflow "$WORKFLOW_ID" --run "$RUN_ID" --commit "$COMMIT" --branch "$BRANCH"
bin/solo-vps mcp connections --goal ci
bin/solo-vps mcp provider dns --hostname "$HOSTNAME_TO_CHECK" --expected "$ADDRESS"
bin/solo-vps mcp connections --goal website
```

For GitHub Actions supply `owner/repo`, numeric IDs, full SHA and the branch of a successful `push`. Add `--private` and an Actions read token scoped to that repo for private access. A configured check repeats at launch. Matching CI alone cannot establish image provenance. DNS checks expect one A or AAAA value. For Cloudflare use `provider cloudflare` instead of `provider dns` with the same arguments, `--zone "$ZONE_ID"`, optional `--proxied` and a DNS Read token for one zone. This checks the configured record. Check HTTPS separately. Both commands save settings locally.
