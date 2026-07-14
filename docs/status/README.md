# VirtualSpaceTrotting Project Status

Last updated: 2026-07-14.

## Product Status

VirtualSpaceTrotting is a pre-launch static site for exercising Akamai mPulse Boomerang real user monitoring across a deep, realistic browsing experience. All locations, descriptions, coordinates, and satellite-style images are fictional generated content.

The current launch seed contains 64 locations across 11 categories. The map index displays 12 locations per page, and category pages paginate when they contain enough entries.

## Application Status

- SvelteKit statically prerenders the public site.
- The browsing structure includes the home page, map index, paginated map listings, location details, category listings, and editorial content.
- Reusable components provide navigation, location lists, pagination, metadata, and sidebars.
- Deterministic generated preview imagery includes provenance metadata and can be rebuilt without additional API credentials.
- A Rust Spin component serves the static output and provides `/health`.

## Implemented mPulse Functionality

- The document head contains Akamai's non-blocking Boomerang loader snippet version 14.
- Enabled endpoint/API-key pairs and the named primary come from a host-managed v2 profile registry rather than the release build.
- Operators can list, enable, disable, select the primary, verify, edit, and roll back complete registry states over SSH with `vst-mpulse`.
- The primary tenant supplies the one Boomerang runtime and its page-load plugins.
- Every finalized page-load and non-page-load beacon is offered to the primary and every enabled secondary tenant. Secondary configuration and delivery are best effort and isolated per destination.
- Internal links use full document navigation so each browsed route produces a normal page-load beacon.
- Stable site-defined page groups distinguish home, map index, map detail, map pagination, categories, category pagination, and blog pages.
- Site instrumentation covers consequential Fetch/XHR activity, post-load errors, a tenant-independent direct first-input beacon, unload metrics, and back-forward cache restoration where the tenant build does not already provide the corresponding behavior.
- The page configures official Continuity interaction monitoring and post-load Errors collection when the primary tenant delivers the required `.70` flavor.
- Normal mirrored `sendBeacon` traffic is excluded from ResourceTiming waterfalls; a keepalive-Fetch fallback can still appear as a `fetch` resource.
- SPA instrumentation is deliberately excluded because the intended instrumentation model is a static multi-page site.

See [Boomerang instrumentation](../boomerang-instrumentation.md) for the plugin and beacon inventory.

## Deployment Status

- The production site runs on Linode as a systemd-managed Spin service behind Caddy.
- Spin listens only on `127.0.0.1:3000`; Caddy provides public HTTP-to-HTTPS redirection and TLS termination.
- UFW, the Linode cloud firewall, SSH restrictions, and Fail2ban protect the host.
- Release bundles are built from committed `HEAD` and remain independent of the host's mPulse registry.
- Profile configuration and state live under `/etc/opt/virtual-space-trotting` and `/var/opt/virtual-space-trotting`, so ordinary application deployments preserve them.
- Deployment and profile mutations share an exclusive lock and automatically roll back on failed verification.
- The live host runs the fanout implementation with `dev-alma` as its only configured and enabled primary profile.

The live site is [https://172.239.117.12.sslip.io](https://172.239.117.12.sslip.io).

## Remaining Work

- Add individual limited Linux accounts and SSH keys for team members so profile audit history identifies each operator rather than the shared `vst` account.
- Change every profile that may become primary to Akamai's `.70` `cutting-edge-errors` flavor; the current `dev-alma` tenant still delivers `.20`, which omits Continuity and official Errors.
- Add further authorised mPulse endpoint/key profiles as testing requires them.
- Reassess the launch content target and generated image corpus before public launch.
- Repeat representative browser-level beacon checks whenever the primary tenant's delivered plugin set or any enabled tenant definition changes.
