# Work-in-Progress Sites

## Overview

WIP sites are client projects not yet ready for their own domain. They live as git submodules of an existing site repo and are protected by a lightweight cookie-based secret. When ready, they graduate to a standalone compose service with their own domain. A site that is already deployed but must not be reachable by visitors yet can instead be hidden behind the `maintenance` redirect; the service keeps running (see "Maintenance Redirect" below).

## Submodule Integration

WIP sites are separate repos added as git submodules of the `outsideworx` repo. They share the `outsideworx` container — no separate compose entry.

### How It Works

```
outsideworx repo
├── .gitmodules              # Declares submodules
├── clients/
│   └── thegreen/            # Submodule → github.com/outsideworx/thegreen
└── index.html
```

At build time, the `fetcher` stage clones the outsideworx repo and initializes submodules:

```dockerfile
RUN git clone --depth 1 https://github.com/outsideworx/outsideworx.git /sites
RUN git -C /sites submodule update --init --depth 1
```

The submodule content ends up at `/usr/local/apache2/htdocs/clients/thegreen/` inside the container. Apache's `MultiViews` and `DirectoryIndex` directives on `htdocs/clients/` enable extensionless URL serving.

The site is accessible at `outsideworx.net/clients/thegreen/`.

### Current WIP Sites

| Name | Submodule Path | Protected Path | Repo |
|------|----------------|----------------|------|
| thegreen | `clients/thegreen/` | `/clients/thegreen/` | `outsideworx/thegreen` |

### Updating Submodule Content

`thegreen` now auto-refreshes like the other mirrored sites. On push to `thegreen/main`, its `build.yaml` sends an `update-submodule` `repository_dispatch` to the `outsideworx` repo (it sends **only** this dispatch — no `build-sites`, since `thegreen` has no standalone image; it is served solely from the `outsideworx` container). The `outsideworx` repo's `update-submodule` job then bumps the pointer, commits, and pushes — which re-fires the `outsideworx` site build and auto-deploys the mirror. See `github-actions.md`.

If you ever need to bump the pointer by hand (e.g. the dispatch path is unavailable):

```bash
cd outsideworx
git submodule update --remote clients/thegreen
git add clients/thegreen
git commit -m "Update thegreen submodule"
git push
```

The push triggers the outsideworx site rebuild via `repository_dispatch` either way.

### Graduating to Standalone

When a WIP site is ready for its own domain:

1. Remove the submodule from the outsideworx repo (`git rm clients/<name>`)
2. Add a new service entry in `sites/compose.yaml` and `sites/compose-test.yaml`
3. Add Traefik labels with the real domain
4. Add to the build matrix and dispatch types in `sites/.github/workflows/build.yaml`
5. Add to Prometheus scrape targets
6. Remove the `CLIENT_SECRET` environment variables (no longer needed)
7. Optionally follow the `new-client` skill if it also needs API access

## Maintenance Redirect (Under Construction)

This makes a site unavailable to visitors, it does **not** take it down: the service keeps running, stays on its network and stays healthy. Only Traefik's routing changes.

For a site that must stay deployed but not be reachable yet (currently `tunde-divat`), attach the `maintenance` Traefik middleware to its router instead of detaching the service from its networks:

```yaml
- traefik.http.routers.<name>.middlewares=compress,maintenance
```

Every request is redirected (302) to `https://outsideworx.net/maintenance_hu`, a self-contained Hungarian page (`maintenance_hu.html` in the `outsideworx` repo, `noindex`; English `maintenance.html` and German `maintenance_de.html` exist as siblings). The service stays on its network, so its health check and Prometheus target stay healthy. To go live, remove `maintenance` from the router's `middlewares` and deploy. The middleware is defined once on the `outsideworx` service labels (see `traefik.md`).

Rules and gotchas:

- **One target for all sites.** The redirect replacement is a fixed URL (currently the Hungarian page, because the only site using it is `tunde-divat`). It cannot pick a language or show the originating site's branding. For another audience, change the replacement in the middleware definition (affects every router using it) or define a second middleware (e.g. `maintenance-de`) pointing at the matching page.
- **Everything is redirected**, including deep links and `/api/` calls: the regex `^https://.*` matches any host and path and the replacement drops the path.
- **Cover every host.** The middleware only runs on requests the router matches. A host missing from the router rule (e.g. `www.<domain>` when the rule lists only `<domain>`) gets a Traefik 404 and no certificate from the resolver, not the maintenance page. List every host users might type in the rule. Do not add `www-redirect` next to `maintenance`: the maintenance regex already matches `www.` hosts, and chaining would add a second hop.
- **Deploy order.** The target pages live in the `outsideworx` image. Push `outsideworx` and let its image rebuild and deploy before (or together with) the `sites` change, otherwise visitors are redirected to a 404.
- **Test compose** does not define the middleware; the redirect is prod-only.
- **Pages** (`maintenance.html`, `maintenance_de.html`, `maintenance_hu.html`) are static, self-contained (inline CSS, same-origin logo) and `noindex`. Keep them free of external assets, since the site CSP is restrictive.

## Client Secret Access Control

A lightweight protection mechanism for WIP sites that need to share demo URLs with clients without exposing unfinished content to the public. Avoids the overhead of full OAuth2 — just "enter secret to view."

### How It Works

```mermaid
sequenceDiagram
    participant Browser
    participant Apache as Apache (secret.lua)

    Browser->>Apache: GET /clients/thegreen/page
    Apache->>Apache: LuaHookAccessChecker

    alt has cookie access_token=granted
        Apache->>Browser: 200 OK (pass through)
    else no cookie
        Apache->>Browser: 302 → /clients/thegreen/secret
        Browser->>Apache: GET /clients/thegreen/secret
        Apache->>Browser: 200 HTML form (password input)
        Browser->>Apache: POST /clients/thegreen/secret
        Apache->>Apache: Compare password to CLIENT_SECRET

        alt match
            Apache->>Browser: Set-Cookie: access_token=granted<br/>302 → /clients/thegreen/page
            Browser->>Apache: GET /clients/thegreen/page
            Apache->>Browser: 200 OK
        else mismatch
            Apache->>Browser: 200 HTML form (with error)
        end
    end
```

The template (`secret.lua.tpl`) has two placeholders: `{{CLIENT_SECRET}}` and `{{CLIENT_SECRET_PATH}}`.

- **Cookie attributes**: `HttpOnly` (no JS access), `SameSite=Strict` (no CSRF), `Path={CLIENT_SECRET_PATH}` (scoped to protected path)
- **No `Secure` flag**: works on HTTP in test mode
- **Session cookie**: no `Max-Age` or `Expires` — cleared when browser closes
- **No server-side state**: the cookie itself is the proof of access

At container startup, the entrypoint script (`docker-entrypoint.sh`) checks for `CLIENT_SECRET`:

1. If set: runs `sed` on `secret.lua.tpl` to inject `CLIENT_SECRET` and `CLIENT_SECRET_PATH`, producing `/usr/local/apache2/conf/secret.lua`
2. Generates `conf/extra/httpd-auth.conf` with:
   ```apache
   <Location "${CLIENT_SECRET_PATH}">
       LuaHookAccessChecker /usr/local/apache2/conf/secret.lua check_access
   </Location>
   ```
3. If not set: writes `# No auth` to `httpd-auth.conf` (no-op include)

Requires `mod_lua` (enabled in both Dockerfiles via `sed`).

### Configuration

Compose environment variables on the site service:

```yaml
environment:
  CLIENT_SECRET: $APP_CLIENTS_<CLIENT>_SECRET
  CLIENT_SECRET_PATH: "/path/to/protect/"
```

The path **must** end with `/`. All requests under that path require the secret.

### Adding Client Secret to Another Site

1. Add `CLIENT_SECRET` and `CLIENT_SECRET_PATH` to the site's environment in `compose.yaml`
2. Add the same in `compose-test.yaml` (hardcoded value for local dev)
3. Add `APP_CLIENTS_<CLIENT>_SECRET=<value>` to both `sites/.env` and `services/.env`
4. No Dockerfile changes needed — the entrypoint handles it automatically

### Prod vs Test

| Aspect | Prod | Test |
|--------|------|------|
| Secret value | From `.env` via `$APP_CLIENTS_<CLIENT>_SECRET` | Hardcoded in `compose-test.yaml` |
| Cookie `Secure` flag | Not set (works over both HTTP and HTTPS) | Not set |
| Path | Same in both | Same in both |
