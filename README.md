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

2. Prepare local state and add the Linode access token.

   ```bash
   make setup
   $EDITOR .env.local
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
   - Under `Boomerang Version`, enable the flavor override and select the `.70` `cutting-edge-errors` flavor. This is the non-SPA flavor that contains both `Continuity` and `Errors`.

   Apply the same flavor to every profile that may become primary. Secondary profiles receive the primary runtime's completed payload and do not need the plugin flavor until they are promoted.

   Akamai's mPulse API key is a public page instrumentation key, not a REST API secret. It identifies this site's beacons and is necessarily delivered to the browser.

4. Set up the remote and deploy the site.

   Use this exact instruction:

   > Run the project setup, create or update the Linode remote named `prod`, deploy the current committed `main` branch, and verify the public `/health` endpoint and a paginated maps page.

   The agent should run the project helper:

   ```bash
   make deploy-linode-one-shot DEPLOY_LINODE_ARGS="--remote-name prod --region gb-lon --profile small"
   ```

5. Initialize host-side mPulse administration from the safe example registry.

   ```bash
   cp deploy/mpulse/profiles.example.json .vst/mpulse-profiles.json
   $EDITOR .vst/mpulse-profiles.json
   chmod 600 .vst/mpulse-profiles.json
   make remote-install-mpulse-admin \
     MPULSE_REGISTRY_FILE=.vst/mpulse-profiles.json
   ```

   Replace the example endpoint and key with a paired mPulse endpoint/API-key value before installation. The registry declares which profiles are enabled and which enabled profile is primary. `.vst/` is gitignored; never put the real registry in this public repository.

   The setup creates the restricted `vst-mpulse-operators` group. Reconnect over SSH after first installation so the new group membership takes effect.

6. After the first deploy, ordinary code updates use:

   ```bash
   make remote-update
   ```

Release bundles are built from committed `HEAD`. Commit and push the work you want deployed before asking the agent to deploy or update the remote.

## Add An mPulse Profile

The authoritative profile registry lives on the Linode. The simplest way to add a named endpoint/API-key pair is to connect over SSH and run:

```bash
vst-mpulse edit
```

Add the new entry under `profiles`, separated from the existing entry by a comma, with `"enabled": false`. Then save and close the editor. The script URL must be the HTTPS base ending in `/boomerang/`; the API key is appended to that base when the page loads the tenant build.

```json
"qa": {
  "description": "QA tenant",
  "script_base_url": "https://qa-collector.example.com/boomerang/",
  "api_key": "YYYYY-YYYYY-YYYYY-YYYYY-YYYYY",
  "enabled": false
}
```

Enable and verify the new destination after the edited registry has been accepted:

```bash
vst-mpulse enable qa
vst-mpulse verify
```

The editor command uses a user-owned temporary copy from `$VISUAL` or `$EDITOR`; root never runs the editor. On save, the complete registry is validated and every changed profile that is already enabled is probed before atomic installation. Enabling the new profile performs its endpoint probes before any browser configuration changes. Use the same `edit` command to change a description, endpoint, or API key. A separate file can be checked without installing it with `vst-mpulse registry validate FILE`.

Registry snapshots are retained in a bounded backup rotation under `/var/opt/virtual-space-trotting/mpulse/state/registry-backups/`. The real registry must remain on the host or in gitignored local state; never commit it to this public repository.

Engineers should use individual limited Linux accounts with their own SSH keys and membership of `vst-mpulse-operators`. The shared `vst` account works, but its history entries can identify only that shared account.

## Control mPulse Delivery

Connect to the Linode over SSH and inspect the registry state:

```bash
vst-mpulse list
vst-mpulse verify
```

Every enabled profile receives an attempt for every completed beacon. Enable or disable destinations with:

```bash
vst-mpulse enable PROFILE
vst-mpulse disable PROFILE
vst-mpulse verify
```

One enabled profile is primary and supplies the page's Boomerang runtime and plugins. It is also a destination, while every enabled secondary receives a mirrored copy. Change it with:

```bash
vst-mpulse primary PROFILE
vst-mpulse verify
```

`primary` accepts only an enabled profile. The primary and final enabled profile cannot be disabled, so move the primary before disabling it when necessary. Each mutation validates the complete registry, probes affected enabled tenants, atomically regenerates `/mpulse-config.js`, and verifies the public result. It does not rebuild the site or restart Spin. Refreshed pages use the new set; pages already open retain the set they loaded.

Restore the preceding complete registry snapshot or inspect sanitized history with:

```bash
vst-mpulse rollback
vst-mpulse history
```

The same routine operations can be run from a configured engineering checkout:

```bash
make remote-mpulse-list
make remote-mpulse-enable MPULSE_PROFILE=PROFILE
make remote-mpulse-disable MPULSE_PROFILE=PROFILE
make remote-mpulse-primary MPULSE_PROFILE=PROFILE
make remote-mpulse-verify
```

If a probe or public verification fails, the helper automatically restores the preceding registry and browser configuration.

## How mPulse Fanout Works

VirtualSpaceTrotting uses origin-side mPulse tagging because the current launch target is a Linode-hosted Spin site. The committed page template permanently contains Akamai's non-blocking loader in the document `<head>`, after position-sensitive metadata and before the app's main scripts. Profile operations do not edit this HTML or replace the loader.

The committed page template loads a same-origin host configuration before the non-blocking loader:

```html
<script src="/mpulse-config.js"></script>
<script src="/mpulse-fanout.js"></script>
<script src="/mpulse-page-context.js"></script>
<script>
  var config = window.VST_MPULSE_CONFIG;
  // Fanout starts for secondaries; the loader uses the named primary profile.
</script>
```

The page uses Akamai's documented non-blocking loader snippet version 14. Caddy serves only enabled pairs from root-managed host state with `Cache-Control: no-store`; disabled profile inventory remains protected on the host. The committed placeholder contains no configuration, so a standalone static build remains inert.

On each page load, the unchanged loader reads the named primary, composes its paired Boomerang script URL, and loads that tenant's build. That one runtime supplies the plugins, measurements, and completed beacon payload. The fanout module obtains fresh collector configuration for each enabled secondary and mirrors the finalized payload with that tenant's key, domain, timestamp, crumb, and session identity. The primary is not duplicated by fanout.

Secondary delivery is best effort and isolated per destination: one unavailable tenant does not block the primary or other tenants. Tenant configuration is refreshed every five minutes while the last valid configuration remains usable within its advertised cache lifetime. An expired configuration is not used; fanout refreshes it and holds new beacons only in the bounded queue. Each enabled tenant must define compatible custom dimensions, metrics, and timers if those values are to have the same meaning everywhere. Network and browser delivery rules mean exact cross-tenant counts can differ, and beacon/ingestion volume grows with the number of enabled profiles.

SvelteKit-owned links perform full document navigation so every route produces an ordinary page-load beacon. Before Boomerang loads, `/mpulse-page-context.js` queues a stable page group for `home`, `maps-index`, `maps-pagination`, `map-detail`, `category`, `category-pagination`, or `blog`. That `h.pg` value is part of the primary payload and is preserved by fanout.

### Non-Page-Load Beacons

When a valid host configuration is present, the site also reproduces the consequential non-page-load triggers used by the reference site. Each resulting completed beacon is offered to every enabled tenant:

| Trigger | Beacon behavior |
| --- | --- |
| First click, pointer, touch, or key input | Sends one direct `api_custom_interaction` beacon with `c.ttfi` and `et.fid` after the page-load beacon. |
| XHR or Fetch work that changes the rendered page | Groups concurrent requests and sends one `xhr` response beacon. Background requests with no relevant DOM mutation are ignored. |
| Uncaught errors, unhandled promise rejections, console errors, and browser reports | Deduplicates and batches up to ten fallback error reports. |
| Leaving a page | Sends one unload-safe beacon when CLS, FID, or INP data is available. A page entering the back-forward cache is not treated as an unload. |
| Restoring a page from the back-forward cache | Sends a `bfcache` response beacon when the tenant's Boomerang build does not already provide the BFCache plugin. |

The instrumentation checks the Boomerang build delivered for the primary mPulse profile. Official `AutoXHR`, `Errors`, and `BFCache` plugins take precedence; the site's corresponding fallback is installed only when that plugin is absent. With the required `.70` flavor, `Continuity` records post-load clicks, keys, scrolls, rage clicks, long tasks, frame rate, and interaction timelines for up to 60 seconds. mPulse loader, configuration, collector, and Akamai mapping requests are always excluded from request instrumentation. Normal mirrored `sendBeacon` traffic is excluded from ResourceTiming waterfalls; a keepalive-Fetch transport fallback can still appear as a `fetch` resource. A missing or malformed host configuration leaves both the loader and these listeners inert.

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
