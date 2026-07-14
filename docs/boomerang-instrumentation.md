# Boomerang Instrumentation

## Purpose

This note records the mPulse Boomerang capabilities used by VirtualSpaceTrotting, the beacons the site can emit, and the extensions that remain possible. It is intentionally limited to measurements relevant to this static multi-page site.

One enabled host-managed profile is designated as primary. Its endpoint/key pair loads the only Boomerang runtime, and its plugin set can change independently of this repository. The site therefore prefers official primary-runtime plugins when present and installs only focused fallbacks for required behavior. Every completed beacon is then offered to every enabled profile: normally by Boomerang for the primary and by the site's fanout module for each secondary.

## Plugin Inventory

### Page-Load Enrichment

The primary tenant controls which Boomerang plugins are delivered. VirtualSpaceTrotting uses the following relevant plugin capabilities when they are present in that build:

| Plugin | Data added to beacons |
| --- | --- |
| `RT` | Navigation start, end, session, and round-trip timing context. |
| `NavigationTiming` | DNS, connection, TLS, request, response, DOM, and load timings exposed by the browser. |
| `PaintTiming` | Paint metrics such as FP, FCP, and LCP when supported. |
| `ResourceTiming` | Resource timing data used to describe the page's asset waterfall. |
| `Memory` | Supported browser memory, storage, and DOM measurements. |
| `EventTiming` | First-input and interaction timing, including FID and INP when available. |
| `Continuity` | Post-load interaction beacons, clicks, keys, scrolls, rage clicks, long tasks, frame rate, TTI, and interaction timelines. Requires a primary `.70` flavor. |
| `Errors` | JavaScript, promise, console, event-handler, timer, and supported network errors. Requires a primary `.70` flavor. |
| `PageParams` | Custom variables, dimensions, metrics, timers, and custom-beacon APIs. |
| `Akamai` | Akamai-specific delivery and mPulse integration metadata. |
| `ConfigOverride` | Applies tenant-delivered Boomerang configuration. |
| `LOGN` | Records loader and configuration diagnostics. |

Plugin presence does not mean every optional field is populated. Browser support, tenant configuration, page activity, and any site-defined variables determine which values appear on a particular beacon.

### Additional-Beacon Plugins And Fallbacks

| Capability | Primary runtime behavior | Site handling |
| --- | --- | --- |
| `AutoXHR` | Used when delivered | The official plugin takes precedence. If absent, the site observes Fetch and XHR batches and calls `BOOMR.responseEnd()` only when the request causes a relevant DOM mutation. Collector and mPulse requests are excluded. |
| `Errors` | Used when delivered | The official plugin takes precedence. If absent, the site reports uncaught errors, unhandled rejections, failed requests, `console.error`, and browser reports through `BOOMR.addError()` and `BOOMR.sendBeacon()`. Distinct errors are capped at ten and batched at most once per second. |
| `BFCache` | Used when delivered | The official plugin takes precedence. If absent, a persisted `pageshow` event produces a `bfcache` response beacon. |
| `CWV`-style unload | No named plugin required | Site code sends available CLS, FID, and INP data through `BOOMR.sendBeaconData()` on a non-persisted `pagehide`. |
| First input | No named plugin required | Site code sends one `api_custom_interaction` beacon through `BOOMR.sendBeaconData()` after the page-load beacon has completed. It does not depend on tenant custom-timer definitions. |

The head bootstrap captures the first input and up to ten errors before the main application initializes. This queue prevents early events from being lost, but it is not an implementation of Boomerang's `Early` plugin and does not send provisional pre-onload beacons.

### Navigation And Page Groups

All SvelteKit-owned links inherit full-document navigation. Every route therefore starts a fresh Boomerang lifecycle and produces an ordinary page-load beacon rather than an unmeasured client-side route change.

`/mpulse-page-context.js` runs before the loader and queues `h.pg` through `BOOMR_mq`. The stable groups are `home`, `maps-index`, `maps-pagination`, `map-detail`, `category`, `category-pagination`, and `blog`; unexpected paths use `other`. Tenant URL-pattern page groups are not required for this taxonomy.

### Required Primary Flavor

Every profile that may be selected as primary must use Akamai's `.70` `cutting-edge-errors` Boomerang flavor. It contains the relevant non-SPA combination of Continuity and Errors. The `.20` default flavor omits both plugins; JavaScript options cannot enable code that is absent from the delivered build. The site retains focused error fallbacks, but Continuity measurements require the `.70` primary runtime.

## Multi-Tenant Delivery

`/mpulse-config.js` exposes only the host registry's enabled profiles and names one as primary. The page loads Boomerang from that primary pair. Before Boomerang can instrument Fetch, `/mpulse-fanout.js` captures the native API and requests `/api/config.json` independently from every enabled secondary endpoint.

Fanout subscribes once to Boomerang's finalized `beacon` event. For each secondary it clones the payload, preserves timing, resource, error, custom, initiator, and sequence fields, and replaces only `h.key`, `h.d`, `h.t`, `h.cr`, and `rt.si` with the secondary tenant's current identity. It first uses `navigator.sendBeacon()` and falls back to the captured native Fetch with `keepalive`; it never sends an extra copy to the primary.

Configuration and delivery are best effort. Each destination has an independent bounded queue while its configuration loads, failed destinations do not block others, and a failed five-minute refresh retains the last valid tenant configuration only until its advertised `Cache-Control` lifetime expires. An expired configuration triggers a fresh request and is not used for sends. Diagnostics expose only state, queue depth, attempt count, and redacted result categories. Keys, crumbs, collector URLs, and beacon payloads are not included.

The primary runtime determines which values exist in the completed payload. Secondary tenants receive those values but do not run their own plugin builds. Custom dimensions, metrics, and timers must therefore use compatible definitions in every enabled tenant. Each additional enabled tenant adds another collector attempt and corresponding ingestion volume; browser/network failures can still produce different final counts between tenants.

## Beacon Inventory

| Beacon | Trigger | Principal contents |
| --- | --- | --- |
| Page load | A full document load | Standard mPulse page timing enriched by the available page-load plugins above. |
| First input | The first supported user input, after page-load beacon completion | `http.initiator=api_custom_interaction`, `c.ttfi`, and `et.fid`. Emitted at most once per document. |
| Continuity interaction | A post-load click, key, scroll, visibility, or orientation interaction when the primary `.70` plugin is delivered | Batched interaction log and timeline, delays, rage clicks, and applicable continuity metrics. |
| XHR | A consequential Fetch or XHR batch | Request URL, request type, request count, status, and request timing. Background requests without a relevant DOM change do not emit this fallback beacon. |
| Error | Post-load browser, promise, request, console, or Reporting API error | Normalized error message and source. Arbitrary objects and page data are not serialized. |
| Custom unload | A non-BFCache page exit when at least one metric is available | `http.initiator=api_custom_unload` plus available `c.cls`, `et.fid`, and `et.inp`. |
| BFCache | Restoration from the browser's back-forward cache | `http.initiator=bfcache`, restored URL, timestamp, and persisted state. |

All site-added instrumentation remains inert when `/mpulse-config.js` contains no valid enabled profile set and primary.

## Relevant Extensions

These are possible extensions, not current behavior:

1. **`Early`.** Enable only when provisional pre-onload beacons are needed to diagnose pages that may fail or stall before normal page-load collection.
2. **Async interaction coverage.** Revisit AutoXHR settings and action-level verification if the site later gains genuine user-triggered Fetch or XHR workflows.
3. **Additional custom dimensions.** Define only dimensions with a concrete testing purpose, and keep their definitions compatible across every enabled tenant.

## Deliberate Exclusions

- `SPA`, `History`, and framework adapters are not part of the intended instrumentation model because VirtualSpaceTrotting is a static multi-page site.
- `TPAnalytics` is not relevant while the site has no third-party analytics provider whose identifiers need correlation.
- No artificial requests or interactions should be introduced solely to manufacture additional beacons.
- Secondary tenants do not load additional Boomerang runtimes. The fanout transport posts finalized cloned payloads directly to their validated HTTPS collectors.
- ResourceTiming tracks every supported initiator type except `beacon`, preventing normal `sendBeacon` mirrors from appearing in later resource waterfalls. A keepalive-Fetch transport fallback remains a `fetch` resource and can appear.

After enabling, disabling, changing the primary, or editing tenant configuration, run `vst-mpulse verify`. Verify the primary's delivered plugin set and inspect representative page-load, interaction, error, unload, and BFCache beacons in every enabled tenant. Do not assume that a plugin available to a secondary tenant's own build affects the primary-generated payload.
