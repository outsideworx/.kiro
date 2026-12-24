# Monitoring Stack

## Components

| Service | Image | Port | Metrics Port |
|---------|-------|------|--------------|
| Prometheus | prom/prometheus | — | internal |
| Grafana | grafana/grafana | 80 | — |
| Loki | grafana/loki | 80 | — |
| mcp-grafana | grafana/mcp-grafana | 80 | 81 |
| Promtail | grafana/promtail | 80 | 80 |
| ntfy | binwiederhier/ntfy | 80 | 81 |

## Prometheus

- Config: `prometheus.yaml` (prod), `prometheus-test.yaml` (test)
- Scrape interval: 1m (prod), 5s (test)
- Retention: 365 days (`--storage.tsdb.retention.time=365d`)
- Data volume: named volume `prometheus` (mounted at `/prometheus`)
- Scrape targets: authelia:81, immich:8081 and immich:8082 (jobs `immich-api` / `immich-microservices`, enabled by `IMMICH_TELEMETRY_INCLUDE=all` — see the `immich` prompt), loki, mcp-grafana:81, ntfy:81, postgres-exporter, promtail, services-services:81 (path `/actuator/prometheus`), every site container (static sites and `tunde-divat`), traefik:81, wg-easy:51821 (path `/metrics/prometheus`, bearer-token auth — see the `wg-easy` prompt)
- In test mode, services target is `host.docker.internal:8081` (app runs on host)
- The `tunde-divat` npm app is scraped in the same `sites` job. Its `/metrics` is an Express route returning `up 1` with `Content-Type: text/plain; version=0.0.4` — the same health-only line as the static sites' `metrics.txt`, not application metrics. The explicit content type matters: Prometheus 3.x rejects scrapes served as `text/html`, which is what Express sends for a bare string (and why the target was previously removed).

## Grafana

- Config: `grafana.ini` (prod), `grafana-test.ini` (test)
- Exposed at: `grafana.outsideworx.net`
- Auth: Authelia OIDC (auto-login, no login form)
- Role mapping: `groups && contains(groups, 'admins') && 'GrafanaAdmin' || 'Viewer'`
- Data volume: named volume `grafana` (mounted at `/var/lib/grafana`)
- Runs as root (volume permissions)

## Loki

- Config: `loki.yaml` (prod), `loki-test.yaml` (test)
- Schema: v13, TSDB store, filesystem object store
- Retention: 365 days (prod), 7 days (test)
- Auth disabled (single-tenant)
- Data volume: named volume `loki` (mounted at `/loki`)
- Runs as root (volume permissions)

## Promtail

- Config: `promtail.yaml` (prod), `promtail-test.yaml` (test)
- Deploy mode: global (runs on every swarm node)
- Discovers containers via Docker socket
- Pushes to `http://services_loki/loki/api/v1/push` (prod) / `http://loki/loki/api/v1/push` (test)
- Positions file: `/promtail/positions.yaml` (prod only; `promtail-test.yaml` sets none)
- Pipeline stages:
  1. Extract log level via regex
  2. Normalize `ERR`/`err` → `ERROR`
  3. Strip timestamps, level keywords, and redundant whitespace from log lines
- Relabeling (prod — Swarm):
  - `job` = stack name (prefix before `_` in service name)
  - `app` = service name (suffix after `_`)
- Relabeling (test — Compose):
  - `job` = compose project name
  - `app` = container name (stripped leading `/`)

## mcp-grafana

A read-only MCP (Model Context Protocol) server in front of Grafana, used as a Claude custom connector (claude.ai, and from there the Claude mobile app). Claude's connectors call it from Anthropic's servers, not from the device, so it has to be public; a VPN-only endpoint would be unreachable.

- Image: `grafana/mcp-grafana:0.11.2`, no config file (flags and env only)
- Flags: `--address=0.0.0.0:80`, `--disable-write`, `--metrics`, `--metrics-address=:81`, `-t=streamable-http`
- Exposed at: `https://grafana.outsideworx.net/mcp`, a second Traefik router on the Grafana host with an exact `Path(`/mcp`)` match plus a `Header(`X-Auth-Token`, ...)` match on the client token (see `traefik.md`)
- Transport: streamable HTTP, a single endpoint. POST, GET (event stream) and DELETE all use `/mcp`; `/mcp/` and `/mcp/<anything>` return 404, so an exact match loses nothing
- Grafana access: `GRAFANA_URL: http://services_grafana`, authenticated with `GRAFANA_SERVICE_ACCOUNT_TOKEN` (`GRAFANA_MCP_TOKEN` in `.env`) of a Viewer-role Grafana service account
- Security: an API key checked by Traefik, not by `mcp-grafana`. The router rule requires the header `X-Auth-Token` to equal `GRAFANA_MCP_CLIENT_TOKEN` (hex, from `.env`); a request without it matches no router and gets Traefik's `404`. There is no Authelia and no rate limit. The key sits in the service labels (visible via `docker service inspect`) and is compared without constant-time protection, which is acceptable over TLS with a long random key. Behind the key, the Viewer token and `--disable-write` limit what a caller can do: a Viewer can query every datasource, i.e. all Prometheus metrics and all Loki logs (client IPs, request IDs). Rotate the key by changing `GRAFANA_MCP_CLIENT_TOKEN` in `.env`, updating the connector header and redeploying; revoke the service account token to cut Grafana access entirely
- Runs as the image's own user (uid 1000): Docker sets `net.ipv4.ip_unprivileged_port_start=0` in containers, so it can bind port 80 without root
- Health: `GET /healthz` on port 80 returns `ok`. The image has `bash` but no `wget`/`curl`, so the Docker healthcheck is a bash `/dev/tcp` probe that greps for `200 OK`. `/healthz` only proves the process is alive: it stays `ok` when Grafana is unreachable or the token is invalid
- Metrics: `/metrics` on port 81, scraped as job `mcp-grafana`. Until tool calls happen it only exposes `target_info` and Go runtime metrics
- OAuth discovery: MCP clients may probe `/.well-known/oauth-protected-resource` and `/.well-known/oauth-authorization-server` on the host. They do not match the `/mcp` router (and carry no key), so Grafana answers `302` to `/login`. With the key in place the connector does not need discovery to succeed, since it sends the header on `/mcp` directly (see `troubleshooting.md`)

| Aspect | Prod (`compose.yaml`) | Test (`compose-test.yaml`) |
|--------|-----------------------|----------------------------|
| URL | `https://grafana.outsideworx.net/mcp` | `https://grafana.localhost/mcp` |
| Grafana URL | `http://services_grafana` | `http://grafana` |
| Grafana auth | `GRAFANA_SERVICE_ACCOUNT_TOKEN` (Viewer service account) | `GRAFANA_USERNAME`/`GRAFANA_PASSWORD` = `admin`/`admin` (Grafana default; the test Grafana starts fresh, with no service account). Only `--disable-write` keeps it read-only |
| Client key | `X-Auth-Token` header must equal `GRAFANA_MCP_CLIENT_TOKEN` | None (router matches `Path` only) |
| Scrape target | `services_mcp-grafana:81` | `mcp-grafana:81` |

### Setup (prod)

> Steps 1–2 happen in the Grafana UI and cannot be checked from the repo.

1. In Grafana, create a service account with the Viewer role and generate a token for it.
2. Add it to `services/.env` as `GRAFANA_MCP_TOKEN`.
3. Generate the client key with `openssl rand -hex 32` and add it to `services/.env` as `GRAFANA_MCP_CLIENT_TOKEN`. Then run `deploy.sh` (manual approval).
4. In the MCP client, add the server with URL `https://grafana.outsideworx.net/mcp` and the HTTP header `X-Auth-Token: <GRAFANA_MCP_CLIENT_TOKEN>`.

## ntfy

- Config: `ntfy.yaml` (prod), `ntfy-test.yaml` (test)
- Exposed at: `ntfy.outsideworx.net`
- Auth: required login, deny-all default, user DB at `/etc/ntfy/data/user.db`
- Metrics on port 81
- Cache: 365 days, file-backed at `/etc/ntfy/data/cache.db`
- Web push enabled (prod), key pair via environment variables
- Data volume: named volume `ntfy` (mounted at `/etc/ntfy/data`, shared with utils container for DB access)

## Prod vs Test Differences

| Aspect | Prod (Swarm) | Test (Compose) |
|--------|--------------|----------------|
| Promtail refresh | 1m | 5s |
| Prometheus scrape | 1m | 5s |
| Promtail relabeling | Swarm service labels | Compose container names |
| Grafana root URL | `grafana.outsideworx.net` | `grafana.localhost` |
| ntfy auth | env-based keys | hardcoded test token |
| Services target | `services-services:81` | `host.docker.internal:8081` |
| mcp-grafana auth | Viewer service account token, `X-Auth-Token` client key | Grafana `admin`/`admin`, no client key |

## File Layout

```
services/
├── grafana.ini              # Prod Grafana config
├── grafana-test.ini         # Test Grafana config
├── loki.yaml                # Prod Loki config
├── loki-test.yaml           # Test Loki config
├── ntfy.yaml                # Prod ntfy config
├── ntfy-test.yaml           # Test ntfy config
├── prometheus.yaml          # Prod Prometheus config
├── prometheus-test.yaml     # Test Prometheus config
├── promtail.yaml            # Prod Promtail config
└── promtail-test.yaml       # Test Promtail config
```

## Adding a New Scrape Target

1. Add entry to `prometheus.yaml` under `scrape_configs`
2. Add corresponding entry to `prometheus-test.yaml` (adjust host if needed)
3. Ensure the service exposes a `/metrics` endpoint (or specify `metrics_path`)
4. The service must be reachable by Prometheus — either on the `outsideworx` overlay network, or on `edge` (Prometheus straddles both; see `networking.md`)
