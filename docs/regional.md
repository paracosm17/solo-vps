# One Coolify panel and multiple servers

Regional placement is experimental. The full lifecycle used a simulated panel (V2). SSH and application creation on Coolify 4.7.13 passed separate isolated trials (V3). End-to-end delivery on a production host remains unverified.

Start with a disposable application without data. The owner chooses regions and eligible servers. The agent reports observed capacity and proposes a plan. Each application change needs a separate owner signature. One trusted panel has administrative access to Docker at every site.

## 1. Prepare the hosts

Use a verified full Solo VPS v2.4.1 checkout on a trusted Linux computer. The default single VPS, [private workers](workers.md) and [TLS link](nat-link.md) retain their requirements. A regional profile connects prepared servers. Keep the standalone installer off existing hosts.

- One ingress owns public names and TLS. It has no Docker destination. Keep the panel and SSH outside public website routes. Test SNI, Host, certificate validity and rejection of other names before switching.

- One controller with Coolify 4.7.13 and local server 0. Restrict panel access, enable MCP and set SSH host key checking to `enforce`. Omit the controller from application policies to dedicate it to management, or explicitly allow a light workload.

- On each application host prepare Docker, the deployment or explicitly selected both role in Coolify and a unique management SSH key. Use a private IPv4 address for direct, or prepare the nat link below first. Keep panel and peer credentials off application hosts. Verify host keys independently, validate the server in Coolify itself and check Docker, capacity limits and recovery.

Solo MCP requires `deployment` by default. For an existing host that also builds other projects from Git, explicitly save `both` in Coolify and set `"server_role":"both"` on the `application` node in the catalog. Coolify may infer `both` from an unset field. That fallback and the `build` role fail verification.

Finish open operations with the original version before changing the catalog. Create a separate profile and bind again. Check `observation.server_role` and `source_build=false` in the new plan before signing. Solo MCP runs a prepared image pinned by digest. Verify isolation, source trust and capacity separately for Git builds. Keep other builds out of the operation window. Dedicated worker registration keeps the `deployment` role. Keep the role and host settings stable throughout the operation, including the interval between the last check and the panel request.

## 2. Reach a server behind NAT

The controller needs a reachable TCP SSH endpoint. A provider-mapped port works behind NAT. Give the panel a dedicated trusted bridge and stable IP. Assign a different bridge address, port and forwarding-only account to each peer. Keep tenants off the bridge. All addresses and IDs below are placeholders.

```json
{"gateway":"control.example.org","ssh_port":2222,"login":"solo-peer-east","listen":31001,"target":22,"bind":"10.42.0.1","panel_ip":"10.42.0.5","interface":"br-panel"}
```

Place `link.json` under a separate `D=/etc/solo-vps/east` on both hosts. Include public ED25519 keys `client.pub` for forwarding and `worker.pub` for the application host. Put one verified `solo-entry ssh-ed25519 BASE64` gateway entry in `known_hosts`. Only the sender holds the dedicated private `identity`, mode 0600. Restrict writes to the administrator and grant service users read access to their own files. Run commands as profile owner. Install verified root-controlled sources at `/opt/solo-vps`.

```sh
D=/etc/solo-vps/east
bin/solo-vps nat-link plan "$D"
bin/solo-vps nat-link policy "$D" --expect "$PIN"
bin/solo-vps nat-link key "$D" --expect "$PIN"
bin/solo-vps nat-link firewall "$D" --expect "$PIN"
bin/solo-vps nat-link relay-unit "$D" --expect "$PIN"
bin/solo-vps nat-link unit "$D" --expect "$PIN"
```

Compare the two plan digests and set `PIN`. Review the output before installation. On the controller apply the separate nft table first, then the Match block and public key at AuthorizedKeysFile. Check `sshd -t`, `sshd -T -C`, loopback-only PermitListen and refusal on another port. Retain recovery access. Start relay-unit as a separate `solo-relay` user on the controller and unit as `solo-peer-east` on the application host. Restore the rules before startup at boot. The commands only render files.

Require verified private reachability first. An early nft accept cannot override a later DROP. Keep UFW and its default deny. If needed, approve a separate INPUT exception limited to the exact interface, panel_ip source, bind destination and listen TCP port. Verify peer denial, repeat the audit and remove the exception on retirement. Compatibility of the exception with the standalone VPS audit remains unverified.

```sh
bin/solo-vps nat-link check "$D" --expect "$PIN"
```

Expect SSH_HOST_KEY_SEEN on the controller. Use bind and listen in Coolify. Test panel login, disconnect, systemd recovery and denial from another address. For removal stop both dedicated units, revoke the key, check that both listeners disappear and a fresh connection fails, then remove only your rules. Preserve administrative SSH.

## 3. Declare placement policy

Use a private 0700 directory and 0600 file outside Git. Substitute exact SSH aliases, host keys without comments, panel UUIDs, names and full Docker bridge network IDs. For key_sha256 hash the text of the Coolify PrivateKey fingerprint field with SHA-256. Keep panel credentials out.

```json
{
  "schema":"solo-vps.regional.v1","team":0,
  "nodes":{
    "edge":{"role":"ingress","region":"AA","host_key":"EDGE_PUBLIC"},
    "panel":{"role":"controller","region":"AA","host_key":"PANEL_PUBLIC",
      "server":"server01","destination":"local001",
      "networks":{"local001":{"name":"coolify","id":"LOCAL_ID"}}},
    "east":{"role":"application","region":"AA","host_key":"EAST_PUBLIC",
      "server":"server02","destination":"apps0001","key":"key00002","key_sha256":"FINGERPRINT_HASH",
      "networks":{"apps0001":{"name":"private-east","id":"EAST_ID"}},
      "transport":"nat","ip":"10.42.0.1","port":31001,"login":"root",
      "relay":{"login":"solo-peer-east","interface":"br-panel","panel_ip":"10.42.0.5"}}
  },
  "stores":{"archive":"AA"},
  "policies":{"demo-site":{"mode":"site","nodes":["east"],"regions":["AA"],
    "store":"archive","backup_regions":["AA"]}}
}
```

For a private direct route use transport=direct and omit relay. For multiple destinations add extra_destinations listing the remaining UUIDs and include all in networks. In each affected policy set destinations to a map of every eligible alias to one UUID. Keep networks distinct on each server. A poll app needs one secret. Use managed only for handoff mapping. The owner declares regions and stores. Independently confirm location, encryption, schedule and [restore](backups-restic.md) before accepting data. The report keeps backup_verified false.

## 4. Connect MCP

Verify SSH aliases and the whole client configuration, including proxies. Panel and Docker checks require trusted sudo for Python, equivalent to root. Ingress counters need only an ordinary user. Use a fresh state directory S per application. Enter the panel token at the terminal. The URL labels the panel. Regional MCP runs over pinned SSH inside the panel container. Supply a reviewed image such as registry.example.org/team/site@sha256 with the full digest.

```sh
umask 077
S="$HOME/.local/share/solo-vps/region-demo"
bin/solo-vps mcp --state "$S" cluster --file "$CATALOG"
bin/solo-vps mcp --state "$S" connect --panel https://panel.example.org --ssh-config "$CONFIG"
bin/solo-vps mcp --state "$S" cluster --live --workload demo-site
bin/solo-vps mcp --state "$S" bind --name demo-site --region AA --node east --ssh panel \
  --owner-key "$OWNER_PUB" --image "$IMAGE" --exclusive --project "$PROJECT" --environment "$ENVIRONMENT"
bin/solo-vps mcp --state "$S" config
bin/solo-vps mcp --state "$S" plan --action launch --region AA --node east
```

Ask the agent to call solo_start, solo_cluster and solo_plan. PARTIAL means at least one observation is unavailable or stale. Specify region and, on ambiguity, node. Moving a bound app requires migration. Follow the [MCP guide](mcp.md) with the same `--state` for signatures and observation. The private site must listen internally on 8080. Verify its response, prepare ingress TLS and only then attach a public route. Test image rollback. Recover database schemas and files separately.

## 5. Check a controller handoff

[Coolify server transfer](https://coolify.io/docs/core/infrastructure/servers/server-transfer) excludes localhost. Keep the old host as a future application server. Restore encrypted backups in isolation. Recreate destinations and disabled resources on a clean panel of the same version. Separately reconcile keys, projects, empty environments, Git sources, domains, services, volumes, schedules and jobs. Preserve id=0. Keep one writer per data group. Fence old triggers and writes, drain the queue and reconcile final changes. Capture before while the old panel is readable. Capture after with the complete target inventory and no temporary apps.

```sh
bin/solo-vps mcp --state "$S" handoff before --source east
bin/solo-vps mcp --state "$S" handoff after
bin/solo-vps mcp --state "$S" handoff verify
```

Snapshots before.json and after.json identify resources by project, environment, class and name. For every resource key record independently computed SHA-256 values of consistent original and restored exports in source-manifest.json and restore-manifest.json. Use 0600 files in S. In handoff.json replace KEY and the hashes below. Use `scripts.mcp_store.digest` for JSON digests. The files field is the digest of the source-manifest map. Set old_fenced and new_writes accurately. These are operator declarations.

```json
{"schema":"solo-vps.handoff.v1","before":"BEFORE_HASH","after":"AFTER_HASH",
 "catalog":"CATALOG_HASH","files":"MANIFEST_HASH","old_fenced":true,"new_writes":false,
 "placements":{"KEY":{"node":"east","policy":"demo-site","destination":"apps0001"}}}
```

After 15 minutes or a target correction repeat after and verify with `--round retry` and fresh after-retry.json, handoff-retry.json and restore-manifest-retry.json. The comparison covers inventory, selected version fields and placement, and rejects network merges or splits on a single target. INVENTORIES_MATCH grants no authority and changes no route. Before new writes, fence the target before returning to the source. After writes first reconcile databases, files and queues. Repeat restore, ingress and public response checks.

### Keep one pilot site during handoff

Before `before`, capture the complete target panel inventory on the workstation. Expect only the local server, one remote application host (`east`) and one site on that host. Save the returned SHA-256 separately. A prior raw `inventory` capture from that check with an independently saved checksum also works.

```sh
bin/solo-vps mcp --state "$S" handoff pilot
```

For final verification place the exact bytes of `inventory-pilot.json` in the private full profile directory (0600). Add a second remote application server, for example `west`, for the former host in the catalog. Run `before --source west` and `after` in the sequence above. Each panel keeps its own local server. A changed target panel instance stops verification.

Use every field from `handoff.json` in `preserve.json`, set the schema to `solo-vps.handoff.v2` and add the following top-level field. Substitute the separate file checksum, the sole key from `resources`, the node and its permitted `site` policy. Limit `placements` and both manifests to the resources being moved.

```json
{"pilot":{"sha256":"PILOT_SHA256","key":"SITE_KEY","node":"east","policy":"demo-site"}}
```

Set `PIN` to the saved checksum. For `--round retry` use `preserve-retry.json` and fresh round files. Keep the original inventories and the same checksum.

```sh
bin/solo-vps mcp --state "$S" handoff verify --pilot-sha256 "$PIN"
```

`INVENTORIES_MATCH_WITH_PILOT` reports resources being moved (`count`), one retained resource (`preserved`) and the total (`after_total`). It checks the site key, UUID, version fingerprint in `shape`, server, destination and network name. Any other addition stops verification. Check data, settings, site availability and write fences separately. The result grants no cutover authority. Verification without the flag still requires identical resource sets.

The pin covers one prior resource. The operator declares the site policy. Independently confirm the application class, its policy binding, the host SSH key and the original Docker network ID. A pilot file blocks verification without the PIN.
