# zs-config

[![Release](https://img.shields.io/github/v/release/mpreissner/zs-config)](https://github.com/mpreissner/zs-config/releases/latest)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

A self-hosted web application for Zscaler OneAPI — manage ZPA, ZIA, ZCC, ZDX, and ZIdentity across multiple tenants from one place, with an encrypted local cache for fast lookups, comparison, simulation, snapshots, templates, and scheduled sync.

---

## What's New — v4.0.1

> **v4.0.1 is the current release.** See the [changelog](CHANGELOG.md) for full details.

A maintenance release: fixes to cross-tenant clone, scheduled sync and template apply, custom PAC files included in clone, and the version shown on the login screen.

**4.0.0** highlights:

- **Policy & Traffic Path Simulator** — pick a destination, OS, app profile and location, and see how ZCC, ZPA and ZIA policy would treat the traffic, with a path diagram and expandable results per engine. It evaluates from the local cache; only URL category lookups go to ZIA.
- **Tenant comparison** — compare ZIA or ZPA configuration between two tenants and download the report.
- **Broader coverage** — more imported ZIA and ZPA resource types shown read-only, ZPA app segment bulk create from CSV, and wider ZCC and ZDX views.
- **Terminal interface deprecated** — the legacy TUI is unsupported. It was not removed in 4.0.0, but it will receive no new features and no fixes.
- **Extensible** — optional, admin-installed plugins add portable exports and migration tools; see [Plugins](#plugins).

Earlier releases:

- **3.6.4** — a security maintenance release. `python-jose` is replaced by PyJWT, dependencies are updated, and image builds now use digest-pinned base images and a hashed lockfile.
- **3.6.2** — a security maintenance release. Docker images now exclude the CA roots distrusted after the eMudhra key compromise, and certifi 2026.10.23 is required; redeploy to pick this up.
- **3.6.1** — a maintenance release. ZPA import reads every page, a failed fetch no longer marks a resource type deleted, and `zs-config` works inside the container.
- **3.6.0** — scheduled cross-tenant sync resolves every rule reference against the target, and a synced rule brings the objects it depends on.

Older releases are listed in the [changelog](CHANGELOG.md).

---

## Screenshots

<table>
<tr>
<td><img src="docs/screenshots/tenants.png" alt="Tenant dashboard" width="420"/></td>
<td><img src="docs/screenshots/scheduled-tasks.png" alt="Scheduled Tasks" width="420"/></td>
</tr>
<tr>
<td align="center"><em>Multi-tenant dashboard</em></td>
<td align="center"><em>Scheduled cross-tenant sync</em></td>
</tr>
<tr>
<td><img src="docs/screenshots/settings.png" alt="Admin settings" width="420"/></td>
<td><img src="docs/screenshots/login.png" alt="Login" width="420"/></td>
</tr>
<tr>
<td align="center"><em>Admin settings (session, IdP, SSL, clear data)</em></td>
<td align="center"><em>Sign in — password or hardware security key</em></td>
</tr>
</table>

---

## Deploy

Requires Docker with Compose v2. Download and run the deploy script — it handles cloning, secret generation, volumes, build, and startup automatically.

**Linux / macOS:**

```bash
curl -fsSL https://raw.githubusercontent.com/mpreissner/zs-config/main/deploy.sh -o deploy.sh
bash deploy.sh
```

**Windows 11 (PowerShell, run as Administrator):**

Open **PowerShell as Administrator** (Start → search "PowerShell" → right-click → Run as administrator), then run:

```powershell
Invoke-WebRequest -Uri https://raw.githubusercontent.com/mpreissner/zs-config/main/deploy.ps1 -OutFile deploy.ps1
powershell -ExecutionPolicy Bypass -File .\deploy.ps1
```

> Windows 11 blocks downloaded scripts by default. The `-ExecutionPolicy Bypass` flag overrides this for the current run only — it does not change your system policy.

On first run the script will automatically install Git and Docker Desktop if they are missing. A system restart may be required if Docker Desktop's WSL2 backend needs to be enabled; the script will prompt you and exit cleanly if so — just restart and run the second line again.

**Subsequent deploys** (pull latest and rebuild): re-run the second line from the repo directory.

Both scripts clone the repo if needed, generate a `JWT_SECRET`, create persistent Docker volumes, build the image, and run a health check.

On first boot the container seeds an `admin` account with a random temporary password:

```bash
docker compose logs | grep "Initial password"
```

You will be prompted to set a permanent password on first login.

**Subsequent deploys (Linux/macOS):** just run `./deploy.sh` again.

### HTTPS / SSL (optional)

SSL can be configured three ways:

**At deploy time** — `deploy.sh` prompts for a cert and key file path, copies them into `./certs/`, and writes `ZS_SSL_DOMAIN` to `.env`. The container starts directly in HTTPS mode on port 8443; HTTP on port 8000 redirects automatically. To rotate a cert, replace the files in `./certs/` and restart the container.

**Upload via the web UI** — go to Admin → Settings → SSL Certificate after first login. Upload a PEM or PFX bundle; the container restarts automatically.

**Let's Encrypt via the web UI** — choose the Let's Encrypt source in the same section to issue a publicly trusted certificate. Only the **dns-01** challenge is supported, since http-01 and tls-alpn-01 require Let's Encrypt to reach the instance inbound; an internal deployment cannot satisfy them. **Cloudflare** is the DNS provider — supply an API token scoped to edit DNS for the zone, and it is stored encrypted and never logged or returned. Issue against the staging directory first to check the setup without spending production rate limit. Renewal is checked daily and runs inside 30 days of expiry; a renewal keeps the same origin, so it does not invalidate registered passkeys.

For server deployments (non-localhost), set `BIND_ADDR=0.0.0.0` in `.env` so port 8443 is reachable from outside the host. `deploy.sh` prompts for this automatically.

### Behind a reverse proxy or ZPA Browser Access

The app can be published on 443 through a reverse proxy or ZPA Browser Access. Forward `X-Forwarded-Proto` so HSTS is emitted correctly, and set `ZS_PUBLIC_ORIGIN` in `.env` to the origin users actually type:

```
ZS_PUBLIC_ORIGIN=https://zs-config.example.com
```

That origin drives the HTTP→HTTPS redirect target and the WebAuthn origin. Without it the redirect follows the port the request arrived on, but the WebAuthn origin falls back to `https://<domain>:8443` — which will not match a browser that reached you on 443, so passkey registration and sign-in fail origin validation. Set it before enrolling security keys: the origin is re-read at every container start, and changing it invalidates existing passkey registrations.

The hostname in the redirect is always the certificate-validated domain from the database, never the `Host` header, so a proxy cannot turn it into an open redirect.

If a WAF sits in front of the proxy, allow `PUT`, `PATCH`, and `DELETE` (used by token revocation, group mapping, and SCIM updates) and the `application/scim+json` media type that RFC 7644 mandates. A blocked request never reaches the app, so it surfaces as a button that does nothing with no trace in the application log.

### Migrating from the legacy terminal app (v1.x)

If you have data in the old standalone terminal app, export your existing database and encryption key, then import via **Admin → Settings → Import Database**:

```bash
./scripts/export_tui_db.sh ~/zs-config-export
```

Upload `zscaler.db` and `secret.key` from that directory. All schema migrations are applied automatically.

---

## Web UI Features

All data is read from the local encrypted cache. Use **Import** in any product tab to refresh from the live API.

**ZIA — Internet Access**
Activation, URL Filtering, URL Categories, URL Lookup, Cloud App Instances, Tenancy Restrictions, Cloud App Rules, Advanced Settings, Allow/Deny Lists, Firewall Policy (with CSV export/sync), DNS Filter, IPS Rules, SSL Inspection, Forwarding Rules, Proxies/Proxy Gateways/Root Certificates, Users/Locations/Departments/Groups, DLP Engines/Dictionaries/Web Rules, **read-only views** of further imported areas (listed below), Config Snapshots (save, restore with preview, delete), **Apply Snapshot from Another Tenant** (delta or wipe-first, with preview, streaming progress, mid-push stop and rollback), **Policy Templates** (create portable baselines from snapshots; select a scoped subset of resources — down to individual settings keys — or take the whole snapshot; preview included/stripped resources; per-template sharing to users or groups; apply to any tenant), **Scheduled Tasks** (cron-driven sync by resource type or label; fan-out to multiple target tenants; Import tasks for cache refresh without mutation)

These ZIA areas are imported and shown read-only. They are included in tenant comparison, and are not pushed by snapshots, templates, or sync.

| Web UI group | Imported resources |
|---|---|
| Threat Protection | Advanced Threat Protection settings, security exceptions and malicious URLs; malware protection; sandbox and mobile threat settings |
| URL Filtering & Cloud App Controls | File type rules and custom file types, FTP control, browser isolation profiles, adaptive access profiles and rules, HTTP header profiles |
| Traffic Forwarding | ZPA gateways, dedicated IP gateways, extranets, DC exclusions, Virtual ZEN clusters and nodes |
| Network Security | IPv6 settings, groups and DNS64/NAT64 prefixes; DNS gateways, DNS application groups, time windows |
| Identity & Access | Authentication settings, authentication-exempted URLs, password expiry |
| DLP & CASB | CASB DLP and malware rules, email DLP rules, endpoint DLP rules, resources and applications, notification templates, ICAP servers, incident receivers, IDM profiles, EDM schemas, Web DLP options |
| Administration | Alerts, NSS servers, feeds and collectors, end user notifications, confirmation templates, remote assistance, intermediate CA certificates, integration partners, risk and email recipient profiles, subscriptions |

An area your tenant is not subscribed to, or has not configured, is labeled as unavailable. Credential-like values are redacted at import. Run an import after upgrading to populate these views.

**Policy & Traffic Path Simulator** — a tenant workspace tab that evaluates a destination against imported ZCC, ZPA and ZIA policy for a chosen OS, app profile and location, showing the path and the result of each policy engine. Runs from the local cache; URL categories are looked up live from ZIA and cached for 10 minutes.

**Tenant Comparison** — compare the imported ZIA or ZPA configuration of two tenants. Objects are matched by what they do, so renames and description edits are reported separately from functional differences. Download the report as HTML, or print it to PDF.

**ZPA — Private Access**
App Connectors, Service Edges, Application Segments (CSV template and bulk create), Segment Groups, Browser Access Certificates, PRA Portals, and read-only views of further imported areas (policy types, and 47 other resource types; an area your tenant lacks is labeled unavailable)

**ZDX — Digital Experience**
Device Search and detail (health, events, applications, web probes, cloud path, deep traces), User Lookup, Application Scores, Alerts, Software Inventory. Live data; how far back you can look depends on your ZDX subscription.

**ZCC — Client Connector**
All Devices (list/search/OTP), Trusted Networks, Forwarding Profiles, App Profiles, Application Profiles, Bypass App Services, IP and Process Apps, Company Info, Admin Users and Roles, Device Cleanup, Group Entitlements, Fail Open, Web Privacy, Config Snapshots

**ZIdentity**
Users, Groups (with members), API Clients (details and secrets)

**Admin (admin-only)**
User Management, Groups (local or SCIM-provisioned; membership, role mapping, tenant grants), Tenant Entitlements (multi-select grant), **Single Sign-On** (SAML 2.0 / OIDC with discovery lookup, test connection, auto-provisioning role and group claim), **SCIM Provisioning** (bearer token issue/revoke, group-to-role mapping, SCIM-managed account flags), System Settings (session timeout, idle timeout, login attempts, audit retention), SSL Certificate (upload or Let's Encrypt), Clear Data, Import Database, **Unowned Templates** (assign an orphaned template to an account that holds the user role, or delete it)

### Plugins

Optional plugins extend the web UI without being part of the core install. An admin installs a plugin and grants it to users or groups; users then run it from the plugin's page. Plugins are managed under **Admin → Plugins**, and install from a release channel (stable or dev). Portable exports are deliberately kept behind admin-installed plugins and per-plugin grants.

---

## Session Security

- Short-lived JWT (5 min) renewed silently against an httpOnly refresh cookie (60 min absolute, never extended)
- All tokens invalidated immediately on container restart
- Idle timeout: configurable inactivity threshold (default 15 min) triggers a 2-minute warning, then automatic logout
- Hardware security key support (WebAuthn/passkey) — register a YubiKey or platform authenticator from your profile page
- Roles are effective, not fixed — an account may hold several (its own plus any its groups map), but only one is live at a time. Sessions start at least privilege and switch explicitly, and a role revoked mid-session is not honoured from a stale token
- The two roles do not overlap. Tenant configuration — ZIA, ZPA, ZCC, ZDX, ZIdentity, and applying a template — is refused for an admin session whatever the account is entitled to; an admin who needs it switches roles, and the switch is audited
- Single sign-on via SAML 2.0 or OIDC — the JWT is handed off through a one-time code, so it never appears in the URL bar, browser history, or `Referer` headers
- IdP secrets (OIDC client secret, SAML SP private key, Cloudflare API token, SCIM bearer tokens) are write-only: encrypted at rest and never returned by the API. SCIM tokens are stored sha256-hashed and compared in constant time; the plaintext is shown once at creation

---

## Core Capabilities

- **Config Import** — ZPA, ZIA, and ZCC resource types are imported into a local cache with SHA-256 change detection; further ZIA and ZPA areas are imported read-only
- **Config Snapshots** — save, compare (field-level diff), restore with preview, and apply across tenants (wipe or delta, with stop and rollback)
- **Policy Templates** — portable, owned, shareable baselines, scoped to selected resources or individual settings
- **Scheduled Tasks** — cron-driven sync and import tasks with fan-out to multiple tenants
- **Policy & Traffic Path Simulator** and **Tenant Comparison** — see [Web UI Features](#web-ui-features)
- **Audit Log** — immutable record of every operation with full-text search
- **Encryption at rest** — full SQLite database encryption via SQLCipher (AES-256-CBC); tenant secrets additionally encrypted at the column level (Fernet/AES-256-GCM/ChaCha20); key rotation, FIPS mode, and auto-rotation available in Admin Settings
- **Update checks** — an hourly release check; the login screen shows the running version and flags a newer release

> [!IMPORTANT]
> **The legacy terminal interface (TUI) is deprecated as of v4.0.0.** It is unsupported: there is no guarantee that any TUI feature works as intended, and there are no plans to fix broken TUI features or develop new ones. SSO, SCIM, Let's Encrypt, scheduled tasks, the simulator, comparison, and plugins are web-only. The code remains in the repository for now but may be removed in a future release.

---

## Architecture

```
zs-config/
├── lib/               # Low-level API clients (no business logic, no DB)
├── db/                # SQLAlchemy models and session manager
├── services/          # Business logic — shared by the API and background jobs
├── cli/               # Legacy TUI (deprecated, unsupported)
├── api/               # FastAPI REST backend + static frontend
└── web/               # React + Vite + Tailwind frontend source
```

| Layer | Key files |
|---|---|
| API clients | `lib/zpa_client.py`, `zia_client.py`, `zcc_client.py`, `zdx_client.py`, `zidentity_client.py` |
| DB models | `db/models.py` — TenantConfig, ZPA/ZIA/ZCCResource, RestorePoint, AuditLog, SyncLog, WebUser, UserGroup, Setting, ScimToken, templates, scheduled tasks |
| Services | `zia_push_service.py`, `zpa_push_service.py`, `zia_import_service.py`, `traffic_sim_service.py`, `zia_compare_service.py`, `template_service.py`, `scheduled_sync_engine.py`, `sso_service.py`, `ssl_service.py`, `acme_service.py`, etc. |
| API routers | `api/routers/` — tenants, zia, zpa, zcc, zdx, zid, simulator, compare, templates, scheduled_tasks, jobs, plugins, auth, sso, scim, ssl, groups, admin, system |
| Frontend | `web/src/pages/` — TenantWorkspacePage, ComparePage, TemplatesPage, ScheduledTasksPage, PluginPage, AdminSettingsPage, AdminPluginsPage, AuditPage |

---

## Installation

The container deployment (see [Deploy](#deploy)) is the supported install.

> [!WARNING]
> **The `zs-config` package on PyPI is deprecated.** It is no longer published and stops at 3.3.3 — do not `pip install zs-config`.

### Dev setup

Running from source requires `libsqlcipher` on your system first:

| Platform | Command |
|---|---|
| macOS | `brew install sqlcipher` |
| Debian/Ubuntu | `sudo apt-get install libsqlcipher-dev` |
| Fedora/RHEL | `sudo dnf install sqlcipher-devel` |
| Arch | `sudo pacman -S sqlcipher` |
| openSUSE | `sudo zypper install sqlcipher-devel` |

```bash
git clone --branch dev https://github.com/mpreissner/zs-config.git
cd zs-config
pip install -e .

# backend
uvicorn api.main:app --reload

# frontend (separate terminal)
cd web && npm install && npm run dev
```

Frontend changes need `cd web && npm run build` (type-checks, then bundles) before a container rebuild. On first start an encryption key is generated next to the database and the database is created encrypted.

### Environment overrides

| Variable | Default | Purpose |
|---|---|---|
| `ZSCALER_SECRET_KEY` | auto-generated | Fernet key for secret encryption (legacy override) |
| `ZSCALER_DB_URL` | `~/.local/share/zs-config/zscaler.db` | SQLAlchemy DB URL |
| `ZSCALER_DB_PATH` | — | Path to the SQLite `.db` file; key file stored in the same directory |
| `ZS_TUI_ONLY` | `0` | Legacy, unsupported: set to `1` to launch the deprecated TUI instead of the web server |
| `ZS_PUBLIC_ORIGIN` | `https://<ssl-domain>:8443` | External origin (`https://host[:port]`) when published through a reverse proxy or ZPA Browser Access. Overrides the WebAuthn origin and the HTTPS redirect target, which otherwise assume direct access on 8443 |
| `REQUESTS_CA_BUNDLE` | system trust store | PEM CA bundle for outbound HTTPS |

**SSL inspection:** zs-config uses the OS native trust store via `truststore` (macOS Keychain, Windows Certificate Store), so corporate inspection certs are trusted without any configuration. Alternatively, drop a PEM file at `~/.config/zs-config/ca-bundle.pem`.

---

## Known Issues

### Smart Browser Isolation — cannot be enabled via API

**Symptom:** Pushing `browser_control_settings` with `enableSmartIsolation: true` appears to succeed (HTTP 200), but Smart Browser Isolation remains disabled.

**Cause:** The ZIA API accepts the payload but does not honour the toggle. This is a Zscaler platform limitation.

**Workaround:** Enable Smart Browser Isolation manually in the ZIA admin console after pushing a baseline. All other `browser_control_settings` fields push correctly.

**Rule ordering:** When the source tenant has Smart Isolation enabled (rule at order 1) but the target does not, the push renumbers remaining SSL Inspection rules to fill the gap.

---

### ZCC — not available on GovCloud

**Symptom:** ZCC does not appear for a GovCloud tenant in the web UI, and scheduled import tasks reject ZCC for a GovCloud source.

**Cause:** The FedRAMP OneAPI gateways (`api.zscalergov.us` / `.net`) authenticate a token but have no upstream for the `/zcc` service. Every path under `/zcc` answers HTTP 500 with a zero-length body, valid path or not, while `/zia` and `/zpa` behave normally.

**Workaround:** None — ZCC is deliberately hidden rather than offered as operations that can only fail. ZIA and ZPA are unaffected on GovCloud.

---

### Cross-Cloud Baseline Push — Commercial to GovCloud

**Symptom:** Pushing a commercial ZIA baseline to a GovCloud tenant produces significant errors.

**Cause:** API path differences, resource ID namespacing differences, and GovCloud-specific resource types. Under investigation.

**Workaround:** Use Import Config to populate the local DB from the GovCloud tenant directly, then use that as the snapshot source. Same-cloud pushes (commercial → commercial, GovCloud → GovCloud) are unaffected.

---

### SDK known issues (zscaler-sdk-python)

| Area | Issue | Workaround |
|---|---|---|
| ZIA — Browser Isolation | `list_profiles()` omits `profileSeq` | Direct HTTP against `/zia/api/v1/browserIsolation/profiles` |
| ZIA — URL Categories | No `/urlCategories/lite` equivalent | Direct HTTP |
| ZCC — Disable Reasons | Content-type validation rejects actual response format | Direct HTTP, raw bytes |
| ZCC — Entitlements | `update_zpa/zdx_group_entitlement()` sends empty body | Direct HTTP PUT with actual payload |
| ZIdentity — Password/MFA | `reset_password`, `update_password`, `skip_mfa` not in SDK | Direct HTTP against `/ziam/admin/api/v1/users/{id}:*` |
| ZDX — Device apps | Model deserializes array as single object (all fields `None`) | `resp.get_body()` to bypass broken model |
| ZDX — List methods | Returns wrapper object instead of item list | Unwrap via `result[0].devices` / `result[0].users` |
