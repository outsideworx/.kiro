# Authentication & Authorization

## Architecture

Two auth mechanisms coexist:

1. **OAuth2/OIDC** — Authelia as identity provider, Spring Security as client. Protects the admin portal (browser sessions).
2. **Token-based API auth** — Static tokens in headers. Protects `/api/**` endpoints called by the static sites.

```mermaid
flowchart LR
    Browser -->|HTTPS| Traefik
    Traefik -->|forward| OAuth2

    Site -->|"HTTP (ProxyPass)\ninternal"| TokenFilter

    subgraph Services
        OAuth2["OAuth2 login\n(Authelia)"] --> AdminPortal["Admin portal"]
        TokenFilter["AuthTokenFilter\n(X-Auth-Token + X-Caller-Id)"] --> API["API endpoints\n/api/**"]
    end

    Authelia["Authelia\n(OIDC provider)"]
    OAuth2 -->|"OAuth2 flow"| Authelia
```

## Authelia (OIDC Provider)

- Image: `authelia/authelia:4.37.5`
- Exposed at: `oauth.outsideworx.net`
- Config: `authelia.yaml.tpl` (prod template), `authelia-test.yaml` (test)
- Users: `authelia-users.yaml.tpl` (prod template), `authelia-test-users.yaml` (test)
- Access policy: `one_factor` (password only, no 2FA)
- Password reset: disabled
- Consent mode: `implicit` (no consent screen)
- Storage: local SQLite (`/tmp/authelia-storage.db`)
- Metrics: port 81

### OIDC Clients

| Client ID | Redirect URI | Consumer |
|-----------|-------------|----------|
| `grafana` | `https://grafana.outsideworx.net/login/generic_oauth` | Grafana |
| `services` | `https://services.outsideworx.net/login/oauth2/code/authelia` | Spring Boot app |
| `immich` | `https://immich.outsideworx.net/auth/login`, `https://immich.outsideworx.net/user-settings`, `app.immich:///oauth-callback` | Immich (see `immich` prompt) |
| `wg-easy` | `https://vpn.outsideworx.net/api/auth/oidc/callback`, `https://vpn.outsideworx.net/api/auth/oidc/link` | wg-easy (see `wg-easy` prompt) |

Each client's `secret` is the pbkdf2-sha512 digest of the plaintext the consumer sends: `GF_AUTH_GENERIC_OAUTH_CLIENT_SECRET` (grafana), `IMMICH_OAUTH_CLIENT_SECRET` (immich), `SPRING_SECURITY_OAUTH2_CLIENT_REGISTRATION_AUTHELIA_CLIENT_SECRET` (services), `WG_OAUTH_OIDC_CLIENT_SECRET` (wg-easy). In prod no digest is committed: the templates carry `${AUTHELIA_OIDC_<CLIENT>_HASH}` / `${AUTHELIA_USER_<USER>_HASH}` placeholders that `deploy.sh --secrets` fills from `.env` and stores as Swarm secrets (see `services-deployment.md`, "Authelia Templates").

Authelia 4.37 has no configuration template filters (`X_AUTHELIA_CONFIG_FILTERS`, `{{ secret "..." }}` arrived in 4.38). On 4.37 such an expression is taken literally as the client secret and every token exchange fails with `passwords don't match`, so the digests must be rendered into the file before deploy.

### Users

- `admin` — `info@outsideworx.net`, group `admins` (GrafanaAdmin role)
- Per-client users — email-based (e.g., `info@come-in-and-find-out.ch`), no groups

### Portal Routing Logic

The `IndexController` extracts the domain from the authenticated user's email (regex: `(?<=@)[^.]+(?=\\.)`), maps it to a view name (`clients/<domain>`), and dispatches to the matching `ModelVisitor` implementation. If no view matches, throws `AccessDeniedException`.

Example: `info@come-in-and-find-out.ch` → domain `come-in-and-find-out` → view `clients/come-in-and-find-out`

### Prod vs Test

| Aspect | Prod | Test |
|--------|------|------|
| Domain | `outsideworx.net` | `localhost` |
| Secrets | Environment variables; OIDC client and user digests rendered into the templates by `deploy.sh` | Hardcoded in YAML |
| Private key | Docker secret (`rsa_private_key`) | Inline in config |
| Redirect URIs | `https://services.outsideworx.net/...` | `http://localhost:8080/...` |

## Spring Security (OAuth2 Client)

### WebSecurity Configuration

```java
httpSecurity
    .authorizeHttpRequests(request -> request
        .requestMatchers(
            "/actuator/**", "/api/**", "/grafana",
            "/img/**", "/ntfy", "/robots.txt", "/sitemap.xml")
        .permitAll()
        .anyRequest().authenticated())
    .oauth2Login(Customizer.withDefaults())
    .logout(logout -> logout.logoutSuccessUrl(logoutUrl))
    .csrf(AbstractHttpConfigurer::disable)
```

- Public paths: `/actuator/**`, `/api/**`, `/grafana`, `/img/**`, `/ntfy`, `/robots.txt`, `/sitemap.xml`
- Everything else requires OAuth2 authentication
- CSRF disabled (API is stateless, admin uses redirects)
- Logout redirects to Authelia's logout endpoint with `rd` param back to services

### OAuth2 Client Config (application.yaml)

- Provider: `authelia`
- Grant type: `authorization_code`
- Scopes: `email, groups, openid, profile`
- User name attribute: `preferred_username`
- Internal URLs (service-to-service): `http://services-authelia/...` (network alias, no TLS within overlay network)
- External URLs (browser redirects): `https://oauth.outsideworx.net/...`

## Token-Based API Auth

### How It Works

Static sites proxy `/api/` requests to the services container. Apache injects two headers:
- `X-Auth-Token` — per-client secret token (from environment variable `TOKEN`)
- `X-Caller-Id` — site identifier (from environment variable `NAME`)

### Configuration

In `application.yaml`:
```yaml
app:
  clients:
    ciafo:
      caller: "come-in-and-find-out"
      origin: "https://come-in-and-find-out.ch"
    peeps:
      caller: "gaiapeeps"
      origin: "https://gaiapeeps.com"
    soup:
      caller: "soupart"
      origin: "https://soupart.net"
    worx:
      caller: "outsideworx"
      origin: "https://outsideworx.net"
```

Tokens are not present in `application.yaml`. Spring's relaxed binding maps the environment variable `APP_CLIENTS_CIAFO_TOKEN` to `app.clients.ciafo.token` automatically — underscores become dots, uppercase becomes lowercase. No explicit YAML entry is needed.

Each `origin` is the site's official domain, used for CORS on that client's API endpoints. If an official domain is discontinued and the `outsideworx.net/clients/<name>` mirror becomes the main entrypoint, the corresponding `origin` (and the `@CrossOrigin` it feeds) will need to be refactored to `https://outsideworx.net`, since API calls from the mirror originate from that host.

Mapped to `Properties.clients` (Map<String, Client>) where each `Client` has: `caller`, `origin`, `token`.

#### Token Resolution Flow

```mermaid
flowchart TD
    env[".env\nAPP_CLIENTS_CIAFO_TOKEN=value"]
    compose["compose.yaml environment:\nAPP_CLIENTS_CIAFO_TOKEN: $APP_CLIENTS_CIAFO_TOKEN"]
    container["Container env var:\nAPP_CLIENTS_CIAFO_TOKEN=value"]
    props["Properties.clients.get('ciafo').token"]

    env -->|"sourced by deploy.sh"| compose
    compose -->|"Swarm sets on container"| container
    container -->|"Spring relaxed binding\nAPP_CLIENTS_CIAFO_TOKEN → app.clients.ciafo.token"| props
```

Spring's relaxed binding automatically maps the environment variable `APP_CLIENTS_CIAFO_TOKEN` to the property path `app.clients.ciafo.token` — underscores become dots, uppercase becomes lowercase. No explicit YAML entry is needed; the `@ConfigurationProperties` class binds directly from the environment variable.

### AuthTokenFilter

- Extends `HttpFilter`, `@Component`, package-private
- Runs on every request; checks only if `notPreflightRequest && apiRequest`
- Validates: at least one configured client must match both `X-Caller-Id` and `X-Auth-Token`
- On failure: logs error, registers `bad_credentials` metric, throws `BadCredentialsException`
- On success: chains through (no principal set — API is stateless)

### FilterConditions

Reusable predicates in `configuration/utils/FilterConditions.java`:
- `apiRequest(request)` — URI starts with `/api`
- `cachedApiRequest(request)` — URI starts with `/api/cache`
- `notPreflightRequest(request)` — method is not `OPTIONS`
- `invalidCallerIdOrAuthToken(request)` — no configured client matches both headers

### CORS

- API controllers use `@CrossOrigin("${app.clients.<name>.origin}")` — restricts to the specific site's domain
- In test mode, origin is `"*"` (permissive)

## File Layout

```
services/
├── authelia.yaml.tpl            # Prod Authelia config template (rendered by deploy.sh)
├── authelia-test.yaml           # Test Authelia config
├── authelia-users.yaml.tpl      # Prod user database template (rendered by deploy.sh)
├── authelia-test-users.yaml     # Test user database
└── src/main/java/.../configuration/
    ├── WebSecurity.java         # SecurityFilterChain bean
    ├── AuthTokenFilter.java     # Token validation filter
    └── utils/
        ├── Properties.java      # Client config mapping
        └── FilterConditions.java # Request predicates
```

## Adding a New Client

See the `new-client` skill for the full step-by-step procedure (Authelia users, application config, env vars, Spring Boot code, site wiring).
