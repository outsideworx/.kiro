## Infrastructure Wiring

This is the authoritative source for registering a new site in compose, Prometheus, and the build pipeline. Other skills delegate here.

### Sites Compose (prod + test)

Add a service entry to `sites/compose.yaml`:

```yaml
<site-name>:
  <<: [*healthcheck, *networks]       # *networks = outsideworx; drop it and use `networks: edge:` for backend-free sites (see below)
  deploy:
    <<: [*placement, *update_config]
    labels:
      - traefik.enable=true
      - traefik.http.routers.<site-name>.entrypoints=websecure
      - traefik.http.routers.<site-name>.middlewares=compress,www-redirect
      - traefik.http.routers.<site-name>.rule=Host(`<domain>`) || Host(`www.<domain>`)
      - traefik.http.routers.<site-name>.tls.certresolver=letsencrypt
      - traefik.http.services.<site-name>.loadbalancer.healthcheck.interval=1m
      - traefik.http.services.<site-name>.loadbalancer.healthcheck.path=/metrics
      - traefik.http.services.<site-name>.loadbalancer.server.port=80
  environment:                        # omit for sites without an API token
    TOKEN: $APP_CLIENTS_<CLIENT>_TOKEN
  image: ghcr.io/outsideworx/<site-name>:latest
```

The file defines the YAML anchors `*healthcheck` (wget `/metrics`), `*networks`, `*placement` and `*update_config` at the top (`x-...` keys); reuse them rather than spelling the blocks out. Services are listed alphabetically. Copy the nearest existing site (`igli` for a backend-free site, `soupart` for one with a token and cache mount) and adjust names, so the result matches the live file.

Add the corresponding entry to `sites/compose-test.yaml`: `<<: [*healthcheck, *networks]` (there `*networks` is `services_default`), `build: {args: {NAME: <site-name>}, dockerfile: Dockerfile.test}`, `container_name`, and service-level `labels` with a `*.localhost` host, `tls=true` and health check interval `5s`. No `deploy:` block and no `image:`.

Sites without API access omit the `TOKEN` environment variable.

#### Network: `outsideworx` vs `edge`

A static site joins `outsideworx` only if it needs to reach the Spring Boot backend — i.e. it has an API token (`TOKEN` env var) or mounts `services_cache`. A site with neither (no `TOKEN`, no cache mount) joins `edge` instead — see `networking.md` for the full rationale. Traefik reaches sites on either network because it joins both.

```yaml
# Site with API access or cache mount
<site-name>:
  <<: [*healthcheck, *networks]

# Site with no backend dependency (note: only *healthcheck is merged)
<site-name>:
  <<: *healthcheck
  networks:
    edge:
```

Test compose (`compose-test.yaml`) does not distinguish — all sites join the single external `services_default` network there.

#### npm App Variant

A dynamic npm app uses a different service shape — it is not an Apache static site (the current example is `tunde-divat`):

```yaml
<site-name>:
  deploy:
    labels:
      - traefik.enable=true
      - traefik.http.routers.<site-name>.entrypoints=websecure
      - traefik.http.routers.<site-name>.middlewares=compress
      - traefik.http.routers.<site-name>.rule=Host(`<domain>`)
      - traefik.http.routers.<site-name>.tls.certresolver=letsencrypt
      - traefik.http.services.<site-name>.loadbalancer.healthcheck.interval=1m
      - traefik.http.services.<site-name>.loadbalancer.healthcheck.path=/metrics
      - traefik.http.services.<site-name>.loadbalancer.server.port=80
  environment:
    AI_PROVIDER: $<SITE_NAME>_AI_PROVIDER
    CORS_ORIGIN: https://<domain>
    DATABASE_URL: file:/data/<site-name>.db
    OPENAI_API_KEY: $<SITE_NAME>_OPENAI_API_KEY
    SEED_ADMIN_PASSWORD: $<SITE_NAME>_SEED_ADMIN_PASSWORD
    SEED_ADMIN_USERNAME: $<SITE_NAME>_SEED_ADMIN_USERNAME
    SEED_INVITE_CODE: $<SITE_NAME>_SEED_INVITE_CODE
    SESSION_SECRET: $<SITE_NAME>_SESSION_SECRET
    UPLOAD_DIR: /data/uploads
  image: ghcr.io/outsideworx/<site-name>:latest
  networks:
    edge:
  volumes:
    - <site-name>:/data
```

The named volume must also be declared under the top-level `volumes:` key (a bare `<site-name>:` entry) alongside `services_cache`.

Differences from a static site: no `NAME`/`TOKEN` env vars, no `www-redirect` middleware (single host rule; only `compress`), a named volume for the SQLite DB + uploads (declared under top-level `volumes:`), and a `/metrics` health check endpoint. There is **no `ports:` mapping** — Traefik routes to the container on port 80, and the Express server listens on port 80 (`API_PORT=80` is baked into `Dockerfile.npm`, not set in compose). Set `CORS_ORIGIN` to the exact public origin the SPA is served from (the real domain, e.g. `https://<domain>`) — a mismatch blocks the app's own API calls. For the test-compose counterpart, use `Dockerfile.npm.test`, hardcoded seed/session values, `AI_PROVIDER=openai`, `OPENAI_API_KEY=""`, a `*.localhost` `CORS_ORIGIN`, `tls=true`, and healthcheck interval `5s`.

**Network**: an npm app joins `edge` (self-contained, no backend calls). The network is mandatory — without a `networks:` key the service only joins the implicit `sites_default` overlay, Traefik cannot reach it, and the domain serves `503 no available server`.

**Update order**: an npm app with a SQLite volume does **not** merge `*update_config`. It uses the Swarm defaults (`order: stop-first`, `failure_action: pause`), so two tasks never run migrations/seed against the same database file during a rollout (`deploy: <<: *placement` only).

### Build Pipeline

In `sites/.github/workflows/build.yaml`, add the site to `strategy.matrix.include` in the `build-sites` job (alphabetical by `name`):

```yaml
- name: <site-name>
```

For a dynamic **npm app**, add the `type` so the npm Dockerfile is selected:

```yaml
- name: <site-name>
  type: npm
```

There is no `repository_dispatch.types` list to edit — all site repos share the single `build-sites` event type, and the `build` (dispatch) job reads `client_payload.name`/`client_payload.type`.

### Prometheus Scrape Targets

For generic scrape target rules, see the `monitoring` prompt. Site-specific naming conventions:

- `prometheus.yaml` (prod): add `"sites_<site-name>"` to targets
- `prometheus-test.yaml` (test): add `"<site-name>"` to targets

npm apps are added to the `sites` job like static sites. Their `/metrics` route must return `up 1` with `Content-Type: text/plain; version=0.0.4` (set it explicitly — Express defaults string bodies to `text/html`, which Prometheus 3.x rejects). The same endpoint serves the Traefik/Docker health check.

### Cache Volume (image-serving clients only)

If the client has image columns synced to disk by `cache.py`, mount the cache directory:

Prod (`sites/compose.yaml`):

```yaml
volumes:
  - services_cache:/usr/local/apache2/htdocs/cache:ro
```

Test (`sites/compose-test.yaml`):

```yaml
volumes:
  - services_cache:/usr/local/apache2/htdocs/cache:ro
```

In both prod and test, `services_cache` is a shared external named volume (declared `external: true`) populated by the services stack's `utils` container. The whole volume is mounted read-only at `/htdocs/cache` — there is no per-client subdirectory bind mount anymore.
