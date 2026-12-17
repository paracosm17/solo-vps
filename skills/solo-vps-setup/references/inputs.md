# Private input file

Fill the file locally, outside all repositories and the skill, on a trusted Linux filesystem. Use your own regular file with mode `0600` or `0400`. Keep it out of sync folders. In WSL use the Linux home directory. One literal `KEY=value` per line. No quotes, variable expansion, trailing comments, duplicate keys or commands. Punctuation, including `#` and `=`, is literal inside values.

| Field | What to supply |
| --- | --- |
| `VPS_IP` | Directly assigned public IPv4 on a new Ubuntu 24.04 amd64 VPS with at least two CPUs, 2 GiB RAM and 30 GiB free on the root filesystem. Allow TCP 22, 80 and 443. |
| `VPS_HOST_KEY_SHA256` | In the independent provider console, run `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`. Copy only the second field, beginning with `SHA256:`. Never trust a network scan alone. |
| `VPS_USER`, `VPS_PASSWORD` or `VPS_KEY_FILE` | Bootstrap as root using exactly one login method. For keys use an absolute path to a private key available without a passphrase. |
| `ADMIN_USER`, `ADMIN_KEY_FILE` | A new administrator, default `ops`, and an absolute path to a dedicated local Ed25519 private key available without a passphrase. Protect all key files with mode `0600` or `0400`. Only the public key is installed on the server. Keep a protected backup for future access. |
| `RECOVERY_CONSOLE` | Set `confirmed` after verifying that the provider console works without SSH. |
| `DASHBOARD_DOMAIN` | Lowercase subdomain such as `panel.example.org`. Point one DNS-only A record to this VPS. No AAAA or proxy. Keep local ports 18000, 6001 and 6002 free. |
| `COOLIFY_EMAIL`, `COOLIFY_PASSWORD` | First owner's email and a unique password of 12–72 UTF-8 bytes with upper- and lowercase letters, a digit and a symbol. Keep the password in a password manager. |
| `CLOUDFLARE_ZONE_ID`, `CLOUDFLARE_TOKEN` | Optional. For a missing name only, provide both a zone ID and short-lived DNS read/write permission restricted to that zone. The helper can add a record. It never overwrites or deletes one. |

The file stays on the workstation. SSH authenticates to the pinned host. The owner credentials go to Coolify through the private tunnel and verified HTTPS. An optional DNS token goes only to Cloudflare. Use an exclusive setup window on an empty server. Keep other local users away from the loopback registration tunnel. A lost connection during a write requires manual review.
