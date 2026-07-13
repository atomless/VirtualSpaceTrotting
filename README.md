# VirtualSpaceTrotting

![VirtualSpaceTrotting paginated maps view](docs/assets/virtual-space-trotting-page-5.png)

VirtualSpaceTrotting exists first as a realistic test site for Akamai mPulse Boomerang real user monitoring. The fictional atlas gives Boomerang enough page depth, navigation variety, generated imagery, and static asset weight to exercise browse, category, detail, and content-heavy page views without relying on a production customer site.

The public browsing structure is a deep fictional atlas: map/category browsing, popular and latest lists, location detail pages, and lightweight editorial context. Every location, image, and place description in this project must be fictional and clearly treated as generated content.

The page template contains the origin-side Akamai mPulse Boomerang loader. Code deployments are tenant-neutral; the Linode publishes the enabled endpoint/API-key pairs and identifies one of them as the primary Boomerang runtime.

References:

- [Akamai mPulse origin setup](https://techdocs.akamai.com/mpulse/docs/set-up-behavior-options)
- [Akamai Boomerang implementation guide](https://techdocs.akamai.com/mpulse-boomerang/docs/implementation)
- [Akamai mPulse key concepts](https://techdocs.akamai.com/mpulse/docs/key-concepts-terms)
- [Current project status](docs/status/README.md)

## Setup And Deploy

The intended setup path is deliberately small:

1. Clone the repository.

   ```bash
   git clone https://github.com/atomless/VirtualSpaceTrotting.git
   cd VirtualSpaceTrotting
   ```

2. Add the local setup values.

   ```bash
   cp .env.example .env.local
   $EDITOR .env.local
   chmod 600 .env.local
   ```

   Fill in `LINODE_TOKEN`:

   ```bash
   LINODE_TOKEN=paste-your-linode-token-here
   ```

   `.env.local` is gitignored. Do not commit it.

3. Create the Akamai mPulse Boomerang app and get this site's API key when you are ready to collect mPulse data.

   - Make sure your Akamai account has mPulse App Administrator privileges.
   - Log in to mPulse.
   - Choose `New > App`.
   - Select `HTML5` for this static multi-page site.
   - Enter the deployed site domain or public URL.
   - Open the app's `General` tab and enable `Show JavaScript` next to the API key.
   - Record both the generated mPulse API key and the script base URL paired with it.

   Akamai's mPulse API key is a public page instrumentation key, not a REST API secret. It identifies this site's beacons and is necessarily delivered to the browser.

4. Set up the remote and deploy the site.

   Use this exact instruction:

   > Run the project setup, create or update the Linode remote named `prod`, deploy the current committed `main` branch, and verify the public `/health` endpoint and a paginated maps page.

   The agent should run the project helper:

   ```bash
   make deploy-linode-one-shot DEPLOY_LINODE_ARGS="--remote-name prod --region gb-lon --profile small"
   ```

5. Initialize host-side mPulse administration from an explicit gitignored registry.

   Create `.vst/mpulse-profiles.json` with one or more named profiles:

   ```json
   {
     "schema": "virtual-space-trotting.mpulse-profiles.v2",
     "primary": "dev-alma",
     "profiles": {
       "dev-alma": {
         "description": "Development Alma tenant",
         "script_base_url": "https://collector.example.com/boomerang/",
         "api_key": "XXXXX-XXXXX-XXXXX-XXXXX-XXXXX",
         "enabled": true
       }
     }
   }
   ```

   `.vst/` is gitignored. Never put the real profile registry in this public repository. The registry itself declares the enabled profiles and primary. Install it explicitly:

   ```bash
   chmod 600 .vst/mpulse-profiles.json
   make remote-install-mpulse-admin \
     MPULSE_REGISTRY_FILE=.vst/mpulse-profiles.json
   ```

   The setup creates the restricted `vst-mpulse-operators` group. Reconnect over SSH after first installation so the new group membership takes effect.

6. After the first deploy, ordinary code updates use:

   ```bash
   make remote-update
   ```

Release bundles are built from committed `HEAD`. Commit and push the work you want deployed before asking the agent to deploy or update the remote.

## Send Beacons To mPulse Profiles

Connect to the Linode over SSH and inspect the registry state:

```bash
vst-mpulse list
vst-mpulse verify
```

Every enabled profile receives an attempt for every completed beacon. Enable another destination and, when required, choose which enabled profile supplies the page's Boomerang runtime and plugins:

```bash
vst-mpulse enable PROFILE
vst-mpulse primary PROFILE
vst-mpulse verify
```

The primary is not an exclusive destination: it receives Boomerang's normal beacon and every enabled secondary receives a mirrored copy. `primary` accepts only an enabled profile. To stop sending to a destination, first move the primary elsewhere when necessary, then disable it:

```bash
vst-mpulse primary OTHER_PROFILE
vst-mpulse disable PROFILE
vst-mpulse verify
```

The primary and the final enabled profile cannot be disabled. Each mutation validates the complete registry, probes affected enabled tenants, atomically regenerates `/mpulse-config.js`, and verifies the public result. It does not rebuild the site or restart Spin. Refreshed pages use the new set; pages already open retain the set they loaded.

If an operator makes the wrong valid change, restore the preceding complete registry state and inspect the sanitized history:

```bash
vst-mpulse rollback
vst-mpulse history
```

The same operations can also be run from a configured engineering checkout:

```bash
make remote-mpulse-list
make remote-mpulse-enable MPULSE_PROFILE=PROFILE
make remote-mpulse-disable MPULSE_PROFILE=PROFILE
make remote-mpulse-primary MPULSE_PROFILE=PROFILE
make remote-mpulse-verify
```

If a probe or public verification fails, the helper automatically restores the preceding registry and browser configuration.

### Add or Edit Profiles

The authoritative profile registry lives on the Linode. Each named profile pairs one Boomerang script base URL with its associated API key:

```json
{
  "schema": "virtual-space-trotting.mpulse-profiles.v2",
  "primary": "dev-alma",
  "profiles": {
    "dev-alma": {
      "description": "Development Alma tenant",
      "script_base_url": "https://collector.example.com/boomerang/",
      "api_key": "XXXXX-XXXXX-XXXXX-XXXXX-XXXXX",
      "enabled": true
    },
    "qa": {
      "description": "QA tenant",
      "script_base_url": "https://qa-collector.example.com/boomerang/",
      "api_key": "YYYYY-YYYYY-YYYYY-YYYYY-YYYYY",
      "enabled": false
    }
  }
}
```

To add a profile or change an existing endpoint/key pair, connect over SSH and run:

```bash
vst-mpulse edit
```

The command opens a user-owned temporary copy in `$VISUAL` or `$EDITOR`. When the editor closes, it validates the complete registry and probes every changed profile that will be enabled before the privileged helper atomically installs it. Root never runs the editor. Prefer `enable`, `disable`, and `primary` for ordinary state changes; use `edit` for profile inventory or endpoint/key changes. A file can be checked without installing it with `vst-mpulse registry validate FILE`.

Previous registries are retained in a bounded backup rotation under `/var/opt/virtual-space-trotting/mpulse/state/registry-backups/`. The real registry must remain on the host or in gitignored local state; never commit it to this public repository.

Engineers should use individual limited Linux accounts with their own SSH keys and membership of `vst-mpulse-operators`. The shared `vst` account works, but its history entries can identify only that shared account.

## Boomerang Snippet

VirtualSpaceTrotting uses origin-side mPulse tagging because the current launch target is a Linode-hosted Spin site. The committed page template permanently contains Akamai's non-blocking loader in the document `<head>`, after position-sensitive metadata and before the app's main scripts. Profile operations do not edit this HTML or replace the loader.

The committed page template loads a same-origin host configuration before the non-blocking loader:

```html
<script src="/mpulse-config.js"></script>
<script src="/mpulse-fanout.js"></script>
<script>
  var config = window.VST_MPULSE_CONFIG;
  // Fanout starts for secondaries; the loader uses the named primary profile.
</script>
```

The page uses Akamai's documented non-blocking loader snippet version 14. Caddy serves only enabled pairs from root-managed host state with `Cache-Control: no-store`; disabled profile inventory remains protected on the host. The committed placeholder contains no configuration, so a standalone static build remains inert.

On each page load, the unchanged loader reads the named primary, composes its paired Boomerang script URL, and loads that tenant's build. That one runtime supplies the plugins, measurements, and completed beacon payload. The fanout module obtains fresh collector configuration for each enabled secondary and mirrors the finalized payload with that tenant's key, domain, timestamp, crumb, and session identity. The primary is not duplicated by fanout.

Secondary delivery is best effort and isolated per destination: one unavailable tenant does not block the primary or other tenants. Tenant configuration is refreshed every five minutes while the last valid configuration remains usable within its advertised cache lifetime. An expired configuration is not used; fanout refreshes it and holds new beacons only in the bounded queue. Each enabled tenant must define compatible custom dimensions, metrics, and timers if those values are to have the same meaning everywhere. Network and browser delivery rules mean exact cross-tenant counts can differ, and beacon/ingestion volume grows with the number of enabled profiles.

### Non-Page-Load Beacons

When a valid host configuration is present, the site also reproduces the consequential non-page-load triggers used by the reference site. Each resulting completed beacon is offered to every enabled tenant:

| Trigger | Beacon behavior |
| --- | --- |
| First click, pointer, touch, or key input | Sends one custom first-input beacon after the page-load beacon. |
| XHR or Fetch work that changes the rendered page | Groups concurrent requests and sends one `xhr` response beacon. Background requests with no relevant DOM mutation are ignored. |
| Uncaught errors, unhandled promise rejections, console errors, and browser reports | Deduplicates and batches up to ten fallback error reports. |
| Leaving a page | Sends one unload-safe beacon when CLS, FID, or INP data is available. A page entering the back-forward cache is not treated as an unload. |
| Restoring a page from the back-forward cache | Sends a `bfcache` response beacon when the tenant's Boomerang build does not already provide the BFCache plugin. |

The instrumentation checks the Boomerang build delivered for the primary mPulse profile. Official `AutoXHR`, `Errors`, and `BFCache` plugins take precedence; the site's corresponding fallback is installed only when that plugin is absent. mPulse loader, configuration, collector, and Akamai mapping requests are always excluded from request instrumentation. Normal mirrored `sendBeacon` traffic is excluded from ResourceTiming waterfalls; a keepalive-Fetch transport fallback can still appear as a `fetch` resource. A missing or malformed host configuration leaves both the loader and these listeners inert.

See [Boomerang instrumentation](docs/boomerang-instrumentation.md) for the plugin inventory, emitted beacon catalogue, deliberate exclusions, and possible extensions.

## Local Commands

```bash
make setup
make test
make test-code-quality
make build
```

Linode host setup and day-2 operations:

```bash
make deploy-linode-one-shot DEPLOY_LINODE_ARGS="--remote-name prod --region gb-lon --profile small"
make remote-use REMOTE=prod
make remote-status
make remote-update
```

`make deploy-linode-one-shot` and `make remote-update` ship committed `HEAD`; uncommitted changes are not included in the release bundle.

## Content Notes

The current launch seed is 64 fictional locations across 11 categories. The map index paginates at 12 locations per page, and category pages paginate once a category has enough depth. Images are procedural generated previews so the site can be built and reviewed without extra API credentials.

## Deployment Notes

The first-run Linode helper needs `LINODE_TOKEN` in `.env.local` and creates or attaches a host. Release bundles never contain an mPulse registry. Optional one-shot initialization accepts `--mpulse-registry-file` with an explicit HTTPS `--public-base-url`; the v2 registry itself declares its primary and enabled set. Ordinary deployments preserve `/etc/opt/virtual-space-trotting` and `/var/opt/virtual-space-trotting`. By default the basic helper serves Spin on port `3000`; production hosts should retain the documented Caddy, firewall, SSH, and systemd hardening.
