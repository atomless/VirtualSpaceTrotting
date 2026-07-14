# ADR 0003: Full-Document mPulse Navigation

## Status

Accepted on 2026-07-14.

## Context

VirtualSpaceTrotting is statically prerendered, but SvelteKit intercepts links owned by the application and performs client-side route changes. The mPulse integration intentionally uses ordinary multi-page page-load beacons rather than SPA and History plugins. As a result, direct route loads produce beacons while normal internal navigation can change the visible route without producing another page-view beacon.

The site also needs route-family page groups that are consistent across enabled mPulse tenants. Tenant-side regular expressions are currently too coarse and can differ between destinations.

## Decision

The document body carries `data-sveltekit-reload`, causing all owned links beneath it to use full browser navigation. Each route therefore creates a fresh document, Boomerang runtime, tenant configuration request, and page-load beacon.

A synchronous same-origin page-context script runs before the Boomerang loader. It classifies the current pathname into a stable route-family page group and queues `BOOMR.addVar("h.pg", value)` through `BOOMR_mq`. The primary runtime adds that value to its finalized payload, and the existing fanout preserves it for all enabled secondary destinations.

The site does not add SPA, History, framework adapters, or artificial asynchronous activity. Official Continuity and Errors instrumentation remains a primary-tenant flavor decision.

## Consequences

- Normal browsing produces one ordinary page-view beacon per route.
- Page groups no longer depend on tenant-specific URL regular expressions.
- Internal navigation performs full document loads and gives up SvelteKit's client-router transition speed and code reuse.
- Browser history, accessibility focus behavior, and no-JavaScript navigation remain native.
- Every enabled tenant receives the same site-defined `h.pg` value through finalized-beacon fanout.

## Alternatives Considered

- Enable SPA and History plugins:
  - Rejected because the product is a static multi-page site and the user explicitly excluded irrelevant SPA instrumentation.
- Manually instrument SvelteKit route events:
  - Rejected because it would recreate part of Boomerang's SPA lifecycle and complicate page timing semantics.
- Keep tenant-only page-group regular expressions:
  - Rejected because they are currently coarse and would have to remain synchronized across every enabled destination.

## Rollback

Remove `data-sveltekit-reload` to restore SvelteKit client routing. Remove the page-context script reference and its static asset to return page grouping entirely to tenant configuration.

## Verification

- Static contract tests require full-navigation inheritance and page-context script ordering.
- Browser-script tests cover every route-family classification and queued `h.pg` assignment.
- A real-browser smoke test clicks between routes and confirms a new document navigation and page-load beacon.
