# mPulse Coverage Hardening Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Ensure normal browsing produces a page-view beacon for every route and that route taxonomy and first-input measurements do not depend on undeclared tenant custom timers.

**Architecture:** Keep VirtualSpaceTrotting as a static multi-page site by making SvelteKit-owned links perform full document navigation. Queue a stable `h.pg` value before Boomerang loads, send first-input data through the same direct custom-beacon path as unload data, and let the existing fanout mirror each finalized payload. Official `Continuity` and `Errors` remain primary-tenant capabilities and require Akamai's non-SPA `.70` flavor.

**Tech Stack:** SvelteKit static template, browser JavaScript, Node test runner, Python `unittest`, Akamai mPulse Boomerang, Spin, Caddy, Linode.

---

## Acceptance Criteria

1. All SvelteKit-owned links inherit `data-sveltekit-reload`, and a browser click causes a new document navigation and page-load beacon.
2. Home, map index, map detail, map pagination, category, category pagination, and blog routes receive stable `h.pg` values before Boomerang initializes.
3. First input sends one direct API beacon containing `http.initiator=api_custom_interaction`, `c.ttfi`, and `et.fid`, without using `sendAll()` or tenant custom timers.
4. Unload sends the existing direct CLS/FID/INP beacon without calling the undeclared `INPatUnload` custom timer.
5. The page explicitly enables official Continuity interaction monitoring and post-load Errors behavior when those plugins are present.
6. Operations documentation requires the primary mPulse app to use the `.70` cutting-edge-errors flavor and explains that another real profile is required before multi-backend delivery can be exercised.
7. `make test-code-quality`, `make test`, `make build`, and real-browser live checks pass before completion.

### Task 1: Full Navigation And Route Taxonomy

**Files:**
- Create: `site/static/mpulse-page-context.js`
- Create: `site/tests/mpulse-page-context.test.mjs`
- Modify: `scripts/tests/test_static_output_contract.py`
- Modify: `site/src/app.html`

**Steps:**

1. Add failing tests for the route-to-page-group mapping, queued `BOOMR.addVar` call, script ordering, and inherited full-page navigation attribute.
2. Run `pnpm --dir site test` and the focused Python static-output test; confirm they fail for the missing behavior.
3. Implement the synchronous page-context script and load it after host profile configuration but before Boomerang initialization.
4. Add `data-sveltekit-reload` to the document body.
5. Re-run the focused tests and confirm they pass.

### Task 2: Tenant-Independent Interaction Beacons

**Files:**
- Modify: `site/tests/boomerang-instrumentation.test.mjs`
- Modify: `site/src/lib/boomerang-instrumentation.js`

**Steps:**

1. Change the first-input tests to require a direct custom beacon and add an assertion that unload does not call `sendTimer()`.
2. Run `pnpm --dir site test`; confirm the tests fail against the current `sendAll()` and `INPatUnload` behavior.
3. Extract a shared API-beacon envelope, build the first-input beacon, and send it with `sendBeaconData()`.
4. Remove the redundant unload custom-timer call while preserving the direct unload beacon.
5. Re-run the site tests and confirm they pass.

### Task 3: Official Plugin And Operations Contract

**Files:**
- Modify: `site/src/app.html`
- Modify: `scripts/tests/test_static_output_contract.py`
- Modify: `README.md`
- Modify: `docs/boomerang-instrumentation.md`
- Modify: `docs/status/README.md`
- Modify: `docs/adr/README.md`
- Create: `docs/adr/0003-full-document-mpulse-navigation.md`

**Steps:**

1. Add failing static-contract assertions for explicit Continuity and post-load Errors configuration.
2. Configure the plugins for a bounded 60-second post-load interaction window and error batching when delivered by the primary tenant.
3. Document the `.70` primary flavor requirement, stable page groups, direct interaction beacons, deliberate plugin exclusions, and current single-profile limitation.
4. Record the full-document navigation decision and its performance/rollback implications.

### Task 4: Verification And Delivery

**Files:**
- Verify all changed files.

**Steps:**

1. Run `make test-code-quality`, `make test`, and `make build`.
2. Start the local site and use a real browser to verify a Home to Maps click creates a new navigation and second page-load beacon.
3. Verify representative routes expose the expected `h.pg` values and first input emits `api_custom_interaction`.
4. Review `git diff` and confirm no unrelated files changed.
5. Commit the validated slice to `main`, push `origin/main`, and run `make remote-update`.
6. Verify the live health endpoint, full-document navigation, route page groups, direct interaction and unload beacons, delivered plugin flavor, and enabled profile count.
