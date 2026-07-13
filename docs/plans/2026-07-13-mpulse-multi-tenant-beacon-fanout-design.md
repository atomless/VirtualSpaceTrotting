# mPulse Multi-Tenant Beacon Fanout Design

## Status

Validated on 2026-07-13.

## Goal

Send every Boomerang beacon produced by VirtualSpaceTrotting to every enabled mPulse profile while loading only one Boomerang runtime and preserving Akamai's per-tenant collector assignment.

## Context

The current host registry selects one endpoint and API-key pair. Caddy publishes that selection through `/mpulse-config.js`, and the static page loader uses it to load one tenant-specific Boomerang build. Switching profiles replaces the active pair for subsequent page loads.

VirtualGlobetrotting uses a related but different pattern. Its page loads one Boomerang runtime and one page key. The mPulse configuration service assigns different `*.akstat.io` beacon URLs to different sessions, distributing traffic across collectors. Boomerang retains the assigned collector for the session. It does not natively duplicate each beacon across multiple mPulse tenants.

VirtualSpaceTrotting needs tenant fanout rather than collector selection. One measured event must produce one delivery attempt for each enabled profile, with the tenant-specific key, configuration crumb, timestamp, session identity, and current collector URL required by that profile.

## Constraints

- Load exactly one Boomerang runtime per document.
- Keep the complete registry on the Linode and out of the public repository.
- Expose only enabled profile data to browsers.
- Preserve the visitor's network context by sending beacons from the browser.
- Never delay the page or the primary mPulse delivery while another tenant is unavailable.
- Do not persist queued telemetry in local storage, IndexedDB, the Linode, or another service.
- Preserve the registry across ordinary application deployments.
- Continue using the existing narrow privileged helper, lock, atomic-write, history, backup, and rollback boundaries.

## Decision

The registry will use schema `virtual-space-trotting.mpulse-profiles.v2`. It will name one primary profile and require an explicit `enabled` Boolean on every profile.

```json
{
  "schema": "virtual-space-trotting.mpulse-profiles.v2",
  "primary": "dev-alma",
  "profiles": {
    "dev-alma": {
      "description": "Primary development tenant",
      "script_base_url": "https://collector-a.example.com/boomerang/",
      "api_key": "AAAAA-BBBBB-CCCCC-DDDDD-EEEEE",
      "enabled": true
    },
    "tenant-b": {
      "description": "Secondary test tenant",
      "script_base_url": "https://collector-b.example.com/boomerang/",
      "api_key": "FFFFF-GGGGG-HHHHH-IIIII-JJJJJ",
      "enabled": false
    }
  }
}
```

The primary profile must exist and be enabled. At least one profile must remain enabled. New profiles should normally be added disabled and enabled only after their script and configuration endpoints pass validation.

The primary profile determines the Boomerang script, plugin set, and measurement configuration. Its native Boomerang send is the primary profile's delivery. A browser fanout module mirrors each completed beacon only to the other enabled profiles, so the primary does not receive a duplicate.

## Browser Configuration

The generated `/mpulse-config.js` will contain:

- the primary profile name;
- the name, script base URL, and page key of every enabled profile;
- no disabled profile names, endpoints, descriptions, or keys.

The page will validate this structure before starting any instrumentation. Invalid or missing configuration leaves Boomerang inert, matching the current fail-closed behavior.

Each enabled profile's configuration URL is derived from the HTTPS origin of its `script_base_url` with the path `/api/config.json`. Enabling and verification must probe this derived endpoint and reject profiles whose endpoint does not return a valid tenant configuration.

## Runtime Data Flow

1. The browser loads `/mpulse-config.js` with `Cache-Control: no-store`.
2. Configuration requests for all enabled secondary profiles begin immediately. Boomerang retains responsibility for the primary tenant's configuration request.
3. The existing asynchronous loader fetches one Boomerang script from the primary profile.
4. The primary tenant's normal mPulse configuration initializes Boomerang and its plugins.
5. The fanout module subscribes to Boomerang's completed-beacon event and clones the final beacon variables before later mutations can affect them.
6. Boomerang sends the original beacon to the primary profile's assigned collector.
7. For every enabled secondary profile, the fanout module replaces the tenant-specific fields with values from that profile's current configuration and sends the cloned payload to that profile's assigned collector.

Tenant-specific replacement includes the page key, domain, configuration timestamp, crumb, and session identity. Page, navigation, timing, resource, interaction, error, custom, and sequence fields remain the same so the destinations receive equivalent measurements of the same event.

The mirror transport will use an unload-safe browser send with an application-form payload. A keepalive-capable request may be used as a fallback when the browser cannot queue `navigator.sendBeacon`. Each destination is isolated so one failed send cannot prevent attempts to the remaining destinations.

## Configuration Lifetime And Queuing

A secondary profile has `loading`, `ready`, or `unavailable` state. Beacons produced while it is loading are copied into a bounded in-memory queue. The queue drains in order once a valid configuration arrives.

Each queue is limited to 25 beacons and 30 seconds. Expired or excess entries are discarded rather than persisted. If a profile is still loading during document unload, the browser cannot guarantee delivery of its queued entries.

Configuration is refreshed every five minutes because mPulse collector assignments may change and configuration crumbs expire. The current valid configuration remains active during refresh. If it expires before replacement succeeds, the destination becomes unavailable and new beacons enter the bounded queue.

The delivery contract is therefore: every beacon is attempted once for every enabled profile that has, or obtains within the queue window, a valid tenant configuration. Network failure cannot provide an absolute delivery guarantee and must not block the page or other destinations.

## Host Operations

The operator interface becomes:

```text
vst-mpulse list
vst-mpulse enable PROFILE
vst-mpulse disable PROFILE
vst-mpulse primary PROFILE
vst-mpulse edit
vst-mpulse verify
vst-mpulse history
vst-mpulse rollback
```

`list` shows the primary marker, enabled state, endpoint hostname, and a redacted key. `enable` validates and probes the profile before atomically publishing a new browser configuration. `disable` refuses to disable the primary or the final enabled profile. `primary` changes only which tenant supplies the Boomerang runtime; it does not change the enabled set.

The old `switch` and `current` concepts will be removed from the operator documentation and command surface. Registry installation, enablement changes, primary changes, and rollback will continue to use the mutation lock, independent privileged validation, atomic writes, sanitized history, and bounded backups. `rollback` restores the immediately preceding valid registry snapshot, including its primary profile and enabled set, then regenerates and verifies the public configuration.

## Live Migration

The host upgrade will atomically migrate the existing v1 registry and selected-profile state:

1. Back up the v1 registry and current generated configuration.
2. Set the currently selected profile as `primary` and `enabled: true`.
3. Set every other existing profile to `enabled: false`.
4. Validate and probe the resulting v2 registry.
5. Atomically write the v2 registry and regenerated browser configuration.
6. Verify the public configuration, primary script, enabled configuration service, and site health.
7. Restore the prior files automatically if validation or verification fails.

No secondary profile will begin receiving data merely because the tooling was upgraded.

## Failure Handling And Observability

The browser will expose a read-only diagnostic status describing each enabled profile's configuration state, last refresh result, queued count, attempted sends, and local failures. It must redact keys, crumbs, and full beacon payloads.

Host verification checks every enabled script endpoint, configuration response, assigned collector URL, generated public configuration, primary loader, cache policy, and public health path. Browser-level verification checks actual fanout behavior with controlled test destinations.

Failures in one secondary profile do not alter the primary profile, disable another destination, restart services, or mutate the host registry. Operators make enablement changes explicitly.

## Tenant Configuration

All enabled tenants receive the payload created by the primary tenant's Boomerang build. A secondary tenant's own script is probed but not loaded and therefore cannot independently enable plugins or collect additional fields.

Custom metrics, timers, dimensions, page groups, and related tenant definitions must be compatible across every destination where those values need to be usable. A beacon may reach a tenant successfully while tenant-side reporting omits or misclassifies custom values that are not defined there.

Beacon volume and mPulse ingestion volume increase in direct proportion to the number of enabled profiles. Enabling a destination also extends the set of tenants receiving visitor telemetry and must be treated as an intentional operational and privacy decision.

## Security

mPulse page keys for enabled profiles are necessarily public because browsers use them. Disabled profile inventory remains host-only. Registry values will continue to be serialized as JSON rather than interpolated into executable source.

Fanout remains browser-to-mPulse traffic. It does not open a Linode listener, add an application endpoint, weaken the host firewall, or place the Linode in the telemetry path. Configuration responses and collector URLs must be HTTPS and must pass the existing endpoint safety checks extended for fanout.

## Verification

Automated coverage will include:

- v2 schema parsing, exact fields, primary and enabled invariants, canonical rendering, and redaction;
- v1-to-v2 migration, backup, atomic failure recovery, and deployment preservation;
- enable, disable, primary, edit, history, rollback, locking, probing, and CLI authorization;
- deterministic public configuration containing only enabled profiles;
- beacon cloning and tenant-specific field replacement;
- primary non-duplication and exactly one local attempt per enabled secondary;
- loading queues, queue age and size limits, refresh, expiry, and destination isolation;
- page-load, first-input, XHR, error, custom unload, and BFCache beacons;
- unload-safe transport and fallback behavior;
- no sends to disabled profiles; and
- an integration fixture with fake configuration services and collectors.

Fresh completion verification will use the repository's `make test-code-quality`, `make test`, and `make build` targets, followed by host verification and representative browser beacon inspection during deployment.

## Alternatives Rejected

### Multiple Boomerang runtimes

Loading one runtime per tenant would create competing `window.BOOMR` globals, duplicate listeners, and repeated Fetch/XHR instrumentation. It would distort measurements and is not a supported isolation boundary.

### Linode fanout proxy

A server-side proxy would make the Linode part of the beacon critical path and could obscure the visitor network context used by mPulse. It would also add storage, forwarding, abuse, privacy, and firewall concerns without being required.

### Static collector URLs

Collector URLs and configuration crumbs are dynamic. Hard-coding collector hosts would bypass mPulse configuration refresh and eventually send invalid or incorrectly routed beacons.

## References

- [Akamai mPulse Beacons](https://techdocs.akamai.com/mpulse/reference/beacons)
- [Akamai Boomerang BOOMR API](https://akamai.github.io/boomerang/akamai/BOOMR.html)
- [What is in an mPulse beacon](https://techdocs.akamai.com/mpulse-boomerang/docs/whats-in-an-mpulse-beacon)
