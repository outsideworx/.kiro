# Services Deployment

## Overview

The services stack runs on Docker Swarm as a single-node cluster. It contains the Spring Boot app, PostgreSQL, monitoring, auth, and utility containers — on two shared overlay networks (`outsideworx` and `edge`; see `networking.md`).

## Infrastructure

- Single manager node (all constraints: `node.role == manager`)
- Overlay networks: `outsideworx` and `edge` (both external, attachable — see `networking.md` for which services join which)
- Docker secrets: `rsa_private_key` (RSA 4096-bit, used by Authelia for OIDC signing), `wg_metrics_token` (Prometheus bearer token for wg-easy — see the `wg-easy` prompt), `immich-<hash>` (rendered Immich config incl. its OIDC client secret — see the `immich` prompt)
- Stack name: `services`

## deploy.sh

The deployment script handles both initial setup and updates. `deploy.sh` itself only parses flags and dispatches; it `cd`s to its own directory and sources every `.ci/*.sh`, which only define functions and lists:

| File | Contents |
|------|----------|
| `.ci/authelia.sh` | `AUTHELIA_OIDC_CLIENTS` (`<CLIENT>:<secret variable>`), `AUTHELIA_USERS`, `hash_authelia`, `hash_into`, `render_clients`, `render_users` (see "Authelia Templates") |
| `.ci/configs.sh` | `CONFIGS` (`<NAME>:<file>` → `HASH_<NAME>`), `hash_configs` (also builds `utils.tar`) |
| `.ci/network.sh` | `setup_network` (`--network`) |
| `.ci/remote.sh` | `run_remote` (`--host`) |
| `.ci/secrets.sh` | `create_secrets` (`--secrets`), `check_secrets`, `ensure_secret`, `generate_wg_metrics_token`, `secret_exists`, `secret_names` |
| `.ci/stack.sh` | `deploy_stack` (ghcr login, pull, stack deploy) |
| `.ci/utils.sh` | `fail`, `hash_file`, `hash_template` |

### Flags

| Flag | Action |
|------|--------|
| `--host <user@server>` | Remote execution: copies `deploy.sh` and `.ci/` to `~/` on the target via `scp` and runs it there over `ssh`. Must be the first parameter and may only be followed by `--network` (e.g. `--host user@server --network <IP>`); any other combination is rejected, since `--secrets` must run on the Swarm manager it targets and the plain deployment needs the repo's config files and `.env` |
| `--network` | Initializes Swarm (`docker swarm init --advertise-addr <IP>`; skipped with a warning when no IP is given), creates each missing overlay network (`edge`, `outsideworx`; existing ones are left alone, so it is safe to re-run after a prune removed one), and loads the iptables kernel modules wg-easy needs (`/etc/modules-load.d/wg-easy.conf`) |
| `--secrets` | Sources `.env`; creates each missing secret via `ensure_secret` (existing ones are skipped): `wg_metrics_token` (printed once, to stderr, when newly created — must be entered in the wg-easy admin UI), the RSA 4096 `rsa_private_key`, and the rendered secrets `authelia-<hash>` / `authelia-users-<hash>` (see "Authelia Templates") and `immich-<hash>` (see the `immich` prompt). Re-run it after any change to one of those templates or its `.env` values |
| (no flag) | Deploys/updates the stack |

### Deployment Flow (no flag)

1. Sources `.env` file
2. `check_secrets`: verifies all five Swarm secrets exist (`authelia-<hash>`, `authelia-users-<hash>`, `immich-<hash>`, `rsa_private_key`, `wg_metrics_token`); aborts with `run ./deploy.sh --secrets first` otherwise (see "Authelia Templates"). A `trap` removes `utils.tar` on exit
3. Computes SHA256 hashes of config files (for Swarm config/secret naming)
4. Builds `utils.tar` from the `utils/` scripts (see "The `utils` Config Tarball") and hashes it
5. `docker login ghcr.io` (user `outsideworx`, password `$DISPATCH_TOKEN`), then `docker compose pull`
6. `docker stack deploy -c compose.yaml services --detach=false --resolve-image=always`

`deploy.sh` deploys in place from the repo directory — it does **not** copy files to a separate deploy directory. Everything the stack needs is either a Swarm config (file content injected from the repo, no host path dependency) or a named volume. This matters because the Docker daemon resolves bind-mount and config `file:` paths from its own filesystem view; the `utils` scripts are shipped as a config (not a bind mount) so the sidecar does not depend on the daemon sharing the repo's host path.

### Prerequisites

- Docker Swarm initialized (`--network` flag, requires IP address)
- Both overlay networks created if missing (`--network` flag)
- Secrets created (`--secrets` flag): `rsa_private_key`, `wg_metrics_token`, `authelia-<hash>`, `authelia-users-<hash>`, `immich-<hash>` (the last three must be re-created after changing a template or `.env` value)
- Host firewall: `2377/tcp` (Swarm manager traffic), `7946` (overlay node discovery), `4789/udp` (overlay traffic) and `51820/udp` (public wg-easy VPN tunnel) open
- `.env` file present in repo root with all required variables

### Post-Deploy (first time only)

- wg-easy: enable Prometheus metrics in the admin UI and set the password to the `wg_metrics_token` printed by `--secrets` (see the `wg-easy` prompt, "Initial Setup")

## Compose Structure (compose.yaml)

### Services

| Service | Image | Exposed | Notes |
|---------|-------|---------|-------|
| traefik | traefik | 80, 443 (host mode) | See traefik.md |
| authelia | authelia/authelia:4.37.5 | via Traefik | See auth.md |
| services | ghcr.io/outsideworx/services:latest | via Traefik | Spring Boot app |
| postgres | postgres | internal only | Named volume `postgres` |
| grafana | grafana/grafana | via Traefik | See monitoring.md |
| loki | grafana/loki | internal only | See monitoring.md |
| mcp-grafana | grafana/mcp-grafana | via Traefik (`grafana.outsideworx.net/mcp`) | Read-only MCP server for Claude; see monitoring.md |
| prometheus | prom/prometheus | internal only | See monitoring.md |
| promtail | grafana/promtail | internal only | Global deploy mode |
| ntfy | binwiederhier/ntfy | via Traefik | See monitoring.md |
| postgres-exporter | quay.io/prometheuscommunity/postgres-exporter | internal only | |
| immich | ghcr.io/immich-app/immich-server | via Traefik (`immich.outsideworx.net`) | Photo library; see the `immich` prompt |
| immich-postgres | ghcr.io/immich-app/postgres | internal only | Immich's own database (VectorChord); named volume `immich-postgres` |
| immich-valkey | valkey/valkey | internal only | Immich job queue |
| utils | python (slim) | internal only | See python-utils.md |
| wg-easy | ghcr.io/wg-easy/wg-easy | via Traefik (admin UI) + host-mode UDP 51820 (VPN) | See the `wg-easy` prompt |

### Network

Most services join the `outsideworx` external overlay network. `traefik` and `prometheus` join both `outsideworx` and `edge`. No other service-specific networks. See `networking.md` for the full per-service breakdown and rationale.

### Secrets

```yaml
secrets:
  authelia:
    external: true
    name: authelia-${HASH_AUTHELIA}
  authelia_users:
    external: true
    name: authelia-users-${HASH_AUTHELIA_USERS}
  immich:
    external: true
    name: immich-${HASH_IMMICH}
  rsa_private_key:
    external: true
  wg_metrics_token:
    external: true
```

`authelia` and `authelia_users` are external secrets created by `deploy.sh --secrets` from the files it renders (mounted at `/config/configuration.yml` and `/config/users.yaml`); they are secrets rather than configs because they carry password digests. `rsa_private_key` is used only by `authelia`. `wg_metrics_token` is used only by `prometheus` (bearer auth for scraping wg-easy — see the `wg-easy` prompt). `immich` is rendered from `immich.json.tpl` (`.ci/immich.sh`: `hash_immich`, `render_immich`) and mounted at `/etc/immich/config.json`; see the `immich` prompt.

### Configs

Swarm configs inject configuration files into containers. Each config is named with a SHA256 hash suffix (e.g., `grafana-a1b2c3d4`) computed by `deploy.sh`. This forces Swarm to detect changes and recreate the config on redeploy — Swarm treats configs as immutable, so a new name means a new config.

```yaml
configs:
  grafana:
    file: ./grafana.ini
    name: grafana-${HASH_GRAFANA}
```

Config files: `grafana.ini`, `logo.png`, `loki.yaml`, `ntfy.yaml`, `prometheus.yaml`, `promtail.yaml`, plus `utils.tar` (generated — see below).

#### Authelia Templates

`authelia.yaml.tpl` and `authelia-users.yaml.tpl` are committed. Nothing rendered is ever written to disk: the render functions print to stdout and `ensure_secret` pipes the result straight into `docker secret create`. On `deploy.sh --secrets`, for each of the two secrets that does not exist yet:

1. `render_clients` hashes every OIDC client secret with pbkdf2 (`GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET`, `IMMICH_OAUTH_CLIENT_SECRET`, `SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_AUTHELIA_CLIENT_SECRET`, `WG_OAUTH_OIDC_CLIENT_SECRET` → `AUTHELIA_OIDC_<CLIENT>_HASH`) and `render_users` hashes every user password with argon2 (`AUTHELIA_USER_<USER>_PASSWORD` → `AUTHELIA_USER_<USER>_HASH`). Both go through `hash_into`, which uses a transient `authelia/authelia:4.37.5 authelia crypto hash generate` container
2. Fills the placeholders with `envsubst`, restricted to an explicit variable list so other `$` text in the templates is left alone
3. `ensure_secret` creates the secret with `docker secret create`, named via `hash_authelia`/`hash_template`: SHA256 of the template plus the plaintext values. The rendered output cannot be hashed directly, because each render salts the digests anew

Swarm secrets are immutable, so a name is only ever created once: an existing `authelia-<hash>` is skipped (same hash means same inputs), never re-rendered or updated. Updating it from a fresh render would fail with `only updates to Labels are allowed`. A plain deploy only runs `check_secrets`, which fails if any of the five secrets (`authelia-<hash>`, `authelia-users-<hash>`, `immich-<hash>`, `rsa_private_key`, `wg_metrics_token`) is missing. `check_secrets` calls `hash_authelia` itself, in the main shell, so `HASH_AUTHELIA`/`HASH_AUTHELIA_USERS` are exported for `docker stack deploy`; never compute them only inside `$(...)` (e.g. `secret_names`), because a subshell's exports are lost and compose resolves the name to `authelia-`. Old secrets are not removed automatically

The digests are rendered at deploy time because Authelia 4.37 has no configuration template filters (see `auth.md`). A missing or empty variable aborts `--secrets` with `Error: <VAR> is not set in .env`.

#### The `utils` Config Tarball

The Python sidecar's scripts are **not** bind-mounted from the host. The whole `utils/` folder is packed into a single tar archive and injected as one Swarm config named `utils`:

```yaml
configs:
  utils:
    file: ./utils.tar
    name: utils-${HASH_UTILS}
```

`deploy.sh` builds `utils.tar` deterministically before computing its hash (so the hash — and therefore the Swarm config — only changes when script content changes):

```bash
tar --sort=name --mtime='@0' --owner=0 --group=0 --numeric-owner \
    -cf utils.tar -C utils .
export HASH_UTILS=$(sha256sum utils.tar | cut -c1-8)
```

The `utils` service mounts the tar at `/etc/utils.tar` and extracts it at startup before running the scripts:

```yaml
command: >-
  bash -c '
    mkdir -p /etc/utils;
    tar -xf /etc/utils.tar -C /etc/utils;
    cd /etc/utils;
    pip install -r requirements.txt -q &&
    for script in *.py; do
      [[ "$$script" == *.draft.py ]] && continue;
      python "$$script" &
    done;
    wait'
configs:
  - source: utils
    target: /etc/utils.tar
```

Why a tarball and not one config per file: Swarm configs are single files, and the sidecar needs a directory tree (`cache.py`, the `commons/` package, `requirements.txt`, and any future files/drafts). A tar is one config that carries the whole tree, so adding a new script needs no new config entry. This replaced the former `./utils:/etc/utils` bind mount, which required the Docker daemon to share the repo's host filesystem — it does not in all environments, so the bind source could appear missing and the `utils` task would be rejected with `invalid mount config ... bind source path does not exist`.

`utils.tar` is a generated build artifact (gitignored); it is regenerated on every `deploy.sh` run and removed again by the `EXIT` trap.

#### Adding a New Config

1. Add the config entry to `compose.yaml` under `configs:` with `name: <name>-${HASH_<NAME>}`
2. Add `<NAME>:<file>` to the `CONFIGS` list in `.ci/configs.sh` (alphabetical), which exports `HASH_<NAME>` (the file is hashed in place in the repo — there is no copy step)
3. Mount it in the service via `configs:` with `source` and `target`

Adding a new `utils` script needs none of the above — just drop the `.py` file into `utils/` (and import it as usual); the tarball config picks it up automatically.

### Volumes

Named Docker volumes for persistent data. Survive stack removal and redeployment.

```yaml
volumes:
  cache:
  grafana:
  immich-cache:
  immich-postgres:
  immich-upload:
  letsencrypt:
  loki:
  ntfy:
  postgres:
  prometheus:
  promtail:
  wireguard:
```

The `cache` named volume holds the images the `utils` container syncs from PostgreSQL. It is exposed to the sites stack as the external volume `services_cache` (Swarm prefixes the stack name), which `come-in-and-find-out` and `soupart` mount read-only. The `wireguard` volume holds wg-easy's config/peers (see the `wg-easy` prompt).

Host bind mounts:
- `/var/run/docker.sock` → traefik (service discovery) and promtail (container log discovery)

## .env File (services)

All variables required for the services stack:

| Variable | Used by | Purpose |
|----------|---------|---------|
| `APP_CLIENTS_CIAFO_TOKEN` | services | API auth token for come-in-and-find-out |
| `APP_CLIENTS_PEEPS_TOKEN` | services | API auth token for gaiapeeps |
| `APP_CLIENTS_SOUP_TOKEN` | services | API auth token for soupart |
| `APP_CLIENTS_THEGREEN_SECRET` | sites (outsideworx) | Client secret for cookie-based access control (see `sites-wip.md`) |
| `APP_CLIENTS_WORX_TOKEN` | services | API auth token for outsideworx |
| `AUTHELIA_IDENTITY_PROVIDERS_OIDC_HMAC_SECRET` | authelia | OIDC HMAC signing secret |
| `AUTHELIA_JWT_SECRET` | authelia | JWT signing secret |
| `AUTHELIA_SESSION_SECRET` | authelia | Session encryption secret |
| `AUTHELIA_STORAGE_ENCRYPTION_KEY` | authelia | Storage encryption key |
| `AUTHELIA_USER_CIAFO_PASSWORD` | deploy.sh | Plaintext password of `info@come-in-and-find-out.ch`, argon2-hashed into `authelia-users.yaml` |
| `AUTHELIA_USER_GAIAPEEPS_PASSWORD` | deploy.sh | Plaintext password of `info@gaiapeeps.com`, argon2-hashed into `authelia-users.yaml` |
| `AUTHELIA_USER_OUTSIDEWORX_PASSWORD` | deploy.sh | Plaintext password of `info@outsideworx.net`, argon2-hashed into `authelia-users.yaml` |
| `AUTHELIA_USER_SOUPART_PASSWORD` | deploy.sh | Plaintext password of `info@soupart.net`, argon2-hashed into `authelia-users.yaml` |
| `DISPATCH_TOKEN` | deploy.sh | GitHub PAT; used for the `docker login ghcr.io` before `docker compose pull` (not used by running services) |
| `GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET` | grafana, deploy.sh | Grafana's OIDC client secret (pbkdf2-hashed into `authelia.yaml`) |
| `GF_SECURITY_ADMIN_PASSWORD` | grafana | Grafana admin password |
| `GF_SECURITY_ADMIN_USER` | grafana | Grafana admin username |
| `GRAFANA_MCP_CLIENT_TOKEN` | traefik (mcp-grafana router label) | Client API key: the `X-Auth-Token` header value the MCP client must send (hex; see monitoring.md) |
| `GRAFANA_MCP_TOKEN` | mcp-grafana | Token of the Viewer-role Grafana service account (→ `GRAFANA_SERVICE_ACCOUNT_TOKEN`; see monitoring.md) |
| `MAILERSEND_SDK_TOKEN` | services | MailerSend API token for email |
| `NTFY_ADMIN_TOKEN` | — | ntfy admin token (reference only) |
| `NTFY_WEB_PUSH_PRIVATE_KEY` | ntfy | Web push VAPID private key |
| `NTFY_WEB_PUSH_PUBLIC_KEY` | ntfy | Web push VAPID public key |
| `SPRING_DATASOURCE_PASSWORD` | services, postgres, postgres-exporter | PostgreSQL password |
| `SPRING_DATASOURCE_USERNAME` | services, postgres, postgres-exporter | PostgreSQL username (also DB name) |
| `SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_AUTHELIA_CLIENT_SECRET` | services, deploy.sh | OIDC client secret for Spring Security (pbkdf2-hashed into `authelia.yaml`) |
| `IMMICH_DB_PASSWORD` | immich, immich-postgres | Password of Immich's own Postgres (`DB_PASSWORD` / `POSTGRES_PASSWORD`). Only read on first volume init; changing it later needs a manual `ALTER USER` |
| `IMMICH_OAUTH_CLIENT_SECRET` | deploy.sh | Immich's OIDC client secret: pbkdf2-hashed into `authelia.yaml` and rendered in plaintext into the `immich-<hash>` secret (see the `immich` prompt) |
| `WG_OAUTH_OIDC_CLIENT_SECRET` | wg-easy, deploy.sh | Authelia OIDC client secret for wg-easy (pbkdf2-hashed into `authelia.yaml`; see the `wg-easy` prompt) |

## Prod vs Test

| Aspect | Prod (compose.yaml + Swarm) | Test (compose-test.yaml + Compose) |
|--------|----------------------------|-------------------------------------|
| Orchestrator | Docker Swarm (`docker stack deploy`) | Docker Compose (`docker compose up`) |
| Network | External overlays `outsideworx` + `edge` | Default compose network |
| Secrets | Docker secrets (all external; the Authelia ones are rendered and created by `deploy.sh --secrets`) | Not used (inline in config) |
| Placement | `constraints: node.role == manager` | Not applicable |
| Deploy mode | Swarm services with replicas | Plain containers |
| Volumes | Named Docker volumes + host bind mount (`/var/run/docker.sock`) | Ephemeral / local bind mounts |
| PostgreSQL auth | Username/password from `.env` | Trust auth (`POSTGRES_HOST_AUTH_METHOD: trust`) |
| Services image | `ghcr.io/outsideworx/services:latest` | Not in compose (runs on host via IDE) |
| Docker socket | `/var/run/docker.sock` | `/var/run/docker.sock` |

## CI/CD (GitHub Actions)

1. **Verify** — `mvn verify` on every push
2. **Build** — On successful verify of `main`: `mvn package -DskipTests`, Docker build + push to GHCR
3. **Deploy** — Manual trigger (`workflow_dispatch`): checks out repo, writes `.env` from secret, runs `deploy.sh` directly on the host

## File Layout

```
services/
├── .ci/                    # Functions sourced by deploy.sh (authelia, configs, network, remote, secrets, stack, utils)
├── .env                    # Environment variables (not committed in prod)
├── .github/workflows/
│   ├── verify.yaml         # mvn verify on push
│   ├── build.yaml          # Docker build on main
│   └── deploy.yaml         # SSH deploy (manual)
├── authelia-test-users.yaml # Test user database
├── authelia-test.yaml      # Test Authelia config
├── authelia-users.yaml.tpl # Prod user database template (rendered by deploy.sh)
├── authelia.yaml.tpl       # Prod Authelia config template (rendered by deploy.sh)
├── compose.yaml            # Prod stack definition
├── compose-test.yaml       # Local dev stack
├── deploy.sh               # Deployment entry point (flag dispatch)
├── Dockerfile              # Spring Boot app image
├── grafana.ini             # Prod Grafana config
├── grafana-test.ini        # Test Grafana config
├── loki.yaml               # Prod Loki config
├── loki-test.yaml          # Test Loki config
├── logo.png                # Authelia branding
├── ntfy.yaml               # Prod ntfy config
├── ntfy-test.yaml          # Test ntfy config
├── pom.xml                 # Maven build
├── prometheus.yaml         # Prod Prometheus config
├── prometheus-test.yaml    # Test Prometheus config
├── promtail.yaml           # Prod Promtail config
├── promtail-test.yaml      # Test Promtail config
└── utils/                  # Python sidecar scripts
```
