# Immich (Photo Library)

## Overview

Self-hosted photo library, independent of the sites and of the Spring Boot app. It runs in the `services` stack as three services and signs users in through Authelia (OIDC), like Grafana and wg-easy.

| Service | Image | Role |
|---|---|---|
| `immich` | `ghcr.io/immich-app/immich-server:v2` | API + web UI on port 2283, routed by Traefik at `immich.outsideworx.net` |
| `immich-postgres` | `ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0` | Immich's own database (needs pgvector + VectorChord) |
| `immich-valkey` | `valkey/valkey:8-bookworm` | Job queue |

Machine learning is disabled (`IMMICH_MACHINE_LEARNING_ENABLED`), so there is no `immich-machine-learning` container.

The shared `postgres` is deliberately not used: it is `postgres:16.2` without the extensions, and it holds client data.

## Network

All three services join `edge` only (self-contained, no backend calls; Traefik and Prometheus both reach `edge`). The Immich database and Valkey are therefore reachable by every other `edge` container (wg-easy, the backend-free static sites); Valkey has no password. Hostnames use the `services_<service>` VIP form (`DB_HOSTNAME`, `REDIS_HOSTNAME`).

## Configuration

Settings come from a config file, `IMMICH_CONFIG_FILE=/etc/immich/config.json`, which makes them read-only in the admin UI. Anything equal to Immich's default is left out.

- Test: `immich-test.json`, bind-mounted, plaintext client secret `immich`.
- Prod: `immich.json.tpl`. `deploy.sh --secrets` fills `${IMMICH_OAUTH_CLIENT_SECRET}` with `envsubst` and stores the result as the Swarm secret `immich-<hash>` (hash of template + secret), mounted at `/etc/immich/config.json`. Same create-once rules as the Authelia secrets (see `services-deployment.md`).

Choices in the file: scheduled database dumps, trash and the GitHub version check are off; password login is off; OAuth auto-launches; new OAuth users get a 5 GiB default quota (`defaultStorageQuota`, GiB, OAuth-registered users only).

Defaults relied on (verified in `config.repository.ts`, v2.7.5): `DB_USERNAME=postgres`, `DB_DATABASE_NAME=immich`, port 2283. Test also uses the default password `postgres`; prod sets `IMMICH_DB_PASSWORD`.

## OIDC (Authelia)

Client `immich` in `authelia.yaml.tpl`, no `groups` scope, three redirect URIs (`/auth/login`, `/user-settings`, `app.immich:///oauth-callback` for the mobile app). Token endpoint auth is `client_secret_basic` (Authelia 4.37 default; Immich's own default is `client_secret_post`). The plaintext secret is `IMMICH_OAUTH_CLIENT_SECRET` in `.env`; it feeds both the Authelia hash and the rendered Immich config.

Behaviour to know:

- OAuth-registered users are never admins (Authelia 4.37 cannot send the `immich_role` claim). Create the admin through Immich's first-run sign-up with the same email as the Authelia user, so the OAuth login links to it. Promote others with `immich-admin grant-admin`.
- With password login off, the login form is gone: if Authelia is down there is no way in. To restore it set `passwordLogin.enabled` to `true` in the config (the file overrides the database setting) and redeploy.
- Auto-register is on (Immich default): every Authelia user can create an Immich account on first login.
- Test: `NODE_TLS_REJECT_UNAUTHORIZED=0` and `extra_hosts` let the container reach Authelia through Traefik's self-signed certificate. Prod uses `extra_hosts: oauth.outsideworx.net:host-gateway` like wg-easy.

## Prod vs Test

| Aspect | Prod (`compose.yaml`) | Test (`compose-test.yaml`) |
|---|---|---|
| Config file | Swarm secret `immich-<hash>` rendered from `immich.json.tpl` | `immich-test.json` bind mount |
| OIDC issuer / secret | `https://oauth.outsideworx.net` / `IMMICH_OAUTH_CLIENT_SECRET` | `https://oauth.localhost` / `immich` |
| TLS to Authelia | Normal validation | `NODE_TLS_REJECT_UNAUTHORIZED=0` (self-signed Traefik cert) |
| Database password | `IMMICH_DB_PASSWORD` | Immich default `postgres` |
| Volumes | `immich-postgres`, `immich-upload` (named) | None (ephemeral) |
| Network | `edge`, `services_<service>` hostnames | Default compose network, short names |
| Domain | `immich.outsideworx.net` | `immich.localhost` |

## Monitoring

`IMMICH_TELEMETRY_INCLUDE=all` turns metrics on. Every worker in the container opens its own metrics server whenever any telemetry group is enabled; there is no per-worker switch. We keep only the microservices worker (jobs, queues, database): `IMMICH_MICROSERVICES_METRICS_PORT=81` puts it on our usual metrics port and the job `immich` scrapes `immich:81` (`services_immich:81` in prod). The API worker still listens on its default 8081 inside the container but is never scraped, and `IMMICH_TELEMETRY_EXCLUDE=api` drops the HTTP request metrics so that endpoint is nearly empty. The healthcheck is `immich-healthcheck` (curls `/api/server/ping`); Promtail picks the logs up like any container.

## Portal link

The outsideworx admin portal shows an Immich logo ("Photos:") next to VPN. It links to `/immich`, the redirect registered from `app.services.immich.url` (`ViewControllers`); the static sites also redirect `/immich` to `services.outsideworx.net/immich`.

## Secrets and variables

| Variable | Purpose |
|---|---|
| `IMMICH_OAUTH_CLIENT_SECRET` | OIDC client secret (Authelia hash + rendered Immich config) |
| `IMMICH_DB_PASSWORD` | Password of `immich-postgres` (first volume init only) |
