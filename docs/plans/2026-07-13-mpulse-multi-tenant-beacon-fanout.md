# mPulse Multi-Tenant Beacon Fanout Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace single-profile mPulse switching with one primary Boomerang runtime that mirrors every completed beacon to every enabled tenant profile.

**Architecture:** The Linode registry becomes schema v2 with a root `primary` name and an explicit `enabled` Boolean per profile. Caddy continues serving a generated, no-store browser configuration, while a testable classic browser script obtains each enabled secondary tenant's current mPulse collector configuration and mirrors finalized Boomerang payloads with tenant-specific identity fields. The protected host registry remains authoritative and all mutations retain locking, validation, atomic publication, history, backup, verification, and rollback.

**Tech Stack:** Python 3 standard library and `unittest`; browser JavaScript tested with Node's built-in test runner and `vm`; SvelteKit static output; Caddy; systemd host tooling; Makefile contributor commands.

---

### Task 1: Introduce The V2 Registry And Browser Contract

**Files:**
- Modify: `scripts/tests/test_mpulse_profiles.py`
- Modify: `scripts/mpulse_profiles.py`
- Modify: `deploy/mpulse/profiles.schema.json`
- Modify: `deploy/mpulse/profiles.example.json`

**Step 1: Write failing registry tests**

Add tests that require:

- schema `virtual-space-trotting.mpulse-profiles.v2`;
- top-level `primary`;
- explicit Boolean `enabled` on every profile;
- an existing, enabled primary and at least one enabled profile;
- deterministic `enabled_profiles` and `secondary_profiles` accessors;
- immutable registry transforms for enable, disable, and primary selection;
- rejection of disabling the primary or final enabled profile;
- deterministic browser output named `window.VST_MPULSE_CONFIG` containing only enabled profiles; and
- v1 migration that enables only the previously selected profile.

The expected public shape is:

```javascript
window.VST_MPULSE_CONFIG = Object.freeze({
  primary: "dev-alma",
  profiles: Object.freeze([
    Object.freeze({apiKey: "...", name: "dev-alma", scriptBaseUrl: "https://.../boomerang/"})
  ])
});
```

**Step 2: Run the focused test and verify RED**

Run: `make test-mpulse-profiles`

Expected: FAIL because schema v2, enablement invariants, transforms, migration, and the multi-profile renderer do not exist.

**Step 3: Implement the minimal registry model**

Update `Profile` with `enabled`, update `Registry` with `primary`, enabled-profile accessors and immutable transforms, add a strict v1 migration parser, and render the browser configuration exclusively through JSON serialization. Update the checked-in JSON Schema and example registry to v2.

**Step 4: Run the focused test and verify GREEN**

Run: `make test-mpulse-profiles`

Expected: all registry tests pass.

**Step 5: Commit**

```bash
git add scripts/mpulse_profiles.py scripts/tests/test_mpulse_profiles.py deploy/mpulse/profiles.schema.json deploy/mpulse/profiles.example.json
git commit -m "Add enabled mPulse profile registry"
```

### Task 2: Replace Privileged Switching With Atomic Registry State Transitions

**Files:**
- Modify: `scripts/tests/test_vst_mpulse_admin.py`
- Modify: `scripts/deploy/vst_mpulse_admin.py`

**Step 1: Write failing administrator tests**

Replace switching tests with tests for:

- initial publication of a valid v2 registry;
- enabling a disabled profile after probing it;
- disabling a non-primary profile;
- rejecting disabling the primary or final enabled profile;
- selecting an enabled profile as primary and rejecting a disabled one;
- generated public configuration containing every enabled profile;
- independent probing of every enabled candidate during registry installation;
- public verification against the complete rendered registry;
- failed probe or public verification restoring both registry and browser configuration;
- sanitized history containing old/new primary and enabled profile names but no keys;
- rollback restoring the immediately preceding complete registry snapshot;
- idempotent operations avoiding history churn;
- migration from v1 plus `active-profile`; and
- the existing non-blocking lock and bounded backup behavior.

**Step 2: Run the administrator test and verify RED**

Run: `make test-mpulse-admin`

Expected: FAIL because the administrator still owns `active-profile`, `previous-profile`, and `switch` operations.

**Step 3: Implement atomic registry publication**

Make the registry itself the complete runtime state. Add `enable`, `disable`, `primary`, `publish`, `migrate-v1`, `install-registry`, and snapshot-based `rollback` commands. A transition must:

1. validate the complete candidate;
2. probe every enabled profile required by the operation;
3. retain the old registry and public bytes;
4. back up the old registry;
5. atomically write the candidate registry and rendered browser configuration;
6. verify the public result;
7. restore both old files after any verification failure; and
8. record only sanitized state metadata.

Update the public verifier to compare against `render_browser_config(registry)` and retain the health and `Cache-Control: no-store` checks.

**Step 4: Run the administrator test and verify GREEN**

Run: `make test-mpulse-admin`

Expected: all administrator tests pass.

**Step 5: Commit**

```bash
git add scripts/deploy/vst_mpulse_admin.py scripts/tests/test_vst_mpulse_admin.py
git commit -m "Replace mPulse switching with enabled profile state"
```

### Task 3: Update The Operator And Host Installation Workflows

**Files:**
- Modify: `scripts/tests/test_vst_mpulse.py`
- Modify: `scripts/deploy/vst_mpulse.py`
- Modify: `scripts/tests/test_mpulse_host_setup.py`
- Modify: `scripts/deploy/mpulse_host_setup.py`
- Modify: `scripts/deploy/templates/vst-mpulse-sudoers`
- Modify: `Makefile`

**Step 1: Write failing CLI and host tests**

Require:

- `list` showing primary and enabled markers without raw keys;
- `verify` probing every enabled profile and verifying the complete public registry;
- `enable PROFILE`, `disable PROFILE`, and `primary PROFILE` invoking only fixed helper commands;
- direct `edit` plus `registry validate FILE`;
- history output describing old/new primary and enabled sets;
- removal of `current` and `switch` parsers;
- restricted sudoers entries for the new helper commands;
- installation preserving an existing host registry;
- installation invoking v1 migration when legacy state exists and publication otherwise;
- setup archives accepting only a v2 registry, with no separate initial-profile argument; and
- Make targets for remote list, enable, disable, primary, and verify.

**Step 2: Run the focused tests and verify RED**

Run: `make test-mpulse-cli && make test-mpulse-host`

Expected: FAIL because the CLI, installer, sudoers, and Make targets still expose switching.

**Step 3: Implement the new workflows**

Update read-only CLI operations to derive state from the v2 registry. Keep editing in a user-owned temporary file; probe changed enabled profiles before piping canonical JSON to the helper. Preserve the host registry during setup upgrades, use the active-profile file only as migration input, and never copy keys into command arguments or history.

**Step 4: Run the focused tests and verify GREEN**

Run: `make test-mpulse-cli && make test-mpulse-host`

Expected: all CLI and host setup tests pass.

**Step 5: Commit**

```bash
git add Makefile scripts/deploy/vst_mpulse.py scripts/deploy/mpulse_host_setup.py scripts/deploy/templates/vst-mpulse-sudoers scripts/tests/test_vst_mpulse.py scripts/tests/test_mpulse_host_setup.py
git commit -m "Update mPulse fanout operator workflow"
```

### Task 4: Build The Browser Fanout Module Test First

**Files:**
- Create: `site/tests/mpulse-fanout.test.mjs`
- Create: `site/static/mpulse-fanout.js`

**Step 1: Write failing browser unit tests**

Load the classic script in an isolated Node `vm` context and test real API behavior with controlled browser dependencies. Require:

- safe derivation of `/api/config.json` from a profile script origin;
- initial configuration requests for enabled secondary profiles only;
- strict validation of tenant response fields and HTTPS collector URLs;
- cloning without mutating the original beacon;
- replacement of `h.key`, `h.d`, `h.t`, `h.cr`, and tenant session identity;
- preserving all non-tenant timing, resource, error, custom, and sequence fields;
- one send attempt per ready secondary and no duplicate primary send;
- use of `navigator.sendBeacon` with a form payload and `sb=1`;
- fallback to the captured native Fetch with `keepalive` and no AutoXHR recursion;
- FIFO queue drain, 25-entry cap, and 30-second expiry;
- five-minute configuration refresh while retaining the previous valid configuration;
- isolation of failed destinations;
- attachment to the Boomerang `beacon` event after `vst:boomerang-ready`; and
- a frozen, redacted diagnostic status with no keys, crumbs, collector URLs, or payloads.

**Step 2: Run the browser test and verify RED**

Run: `pnpm --dir site test`

Expected: FAIL because `site/static/mpulse-fanout.js` does not exist.

**Step 3: Implement the minimal classic browser module**

Expose a frozen `window.VST_MPULSE_FANOUT` API. Capture native Fetch before Boomerang can instrument it, start secondary configuration requests immediately, attach exactly once to `BOOMR.subscribe("beacon", ...)`, mirror cloned payloads, and maintain bounded per-profile state. Use dependency injection through the `start(config, browserWindow)` boundary so tests exercise the production code without test-only methods.

**Step 4: Run the browser test and verify GREEN**

Run: `pnpm --dir site test`

Expected: all browser instrumentation and fanout tests pass.

**Step 5: Commit**

```bash
git add site/static/mpulse-fanout.js site/tests/mpulse-fanout.test.mjs
git commit -m "Add browser mPulse beacon fanout"
```

### Task 5: Wire Fanout Into The Primary Boomerang Loader

**Files:**
- Modify: `scripts/tests/test_static_output_contract.py`
- Modify: `site/src/app.html`
- Modify: `site/static/mpulse-config.js`

**Step 1: Write failing static contract tests**

Require:

- the inert placeholder to assign `window.VST_MPULSE_CONFIG = null`;
- `/mpulse-config.js` and `/mpulse-fanout.js` to load before Boomerang bootstrap;
- validation of one primary and an enabled profile array;
- the primary script URL to come from the named primary profile;
- `VST_MPULSE_FANOUT.start(...)` before primary script injection;
- ResourceTiming `trackedResourceTypes` to exclude only `beacon`, preventing mirrored collector requests from entering later waterfalls; and
- the existing early input/error capture and non-blocking loader behavior to remain present.

**Step 2: Run the static contract test and verify RED**

Run: `python3 -m unittest scripts.tests.test_static_output_contract -v`

Expected: FAIL because the template still reads `VST_MPULSE_PROFILE` and does not load or start fanout.

**Step 3: Implement the loader integration**

Load the classic fanout script immediately after the generated host configuration. Validate the public shape, select the primary profile, start fanout, and then configure and inject the primary Boomerang script. Keep the page inert on any invalid host configuration. Add the complete supported ResourceTiming initiator-type allowlist except `beacon` to `window.BOOMR_config`.

**Step 4: Run site and static tests and verify GREEN**

Run: `python3 -m unittest scripts.tests.test_static_output_contract -v && pnpm --dir site test`

Expected: all static and browser tests pass.

**Step 5: Commit**

```bash
git add site/src/app.html site/static/mpulse-config.js scripts/tests/test_static_output_contract.py
git commit -m "Wire mPulse fanout into page bootstrap"
```

### Task 6: Replace Switching Documentation And Record The Architecture Decision

**Files:**
- Modify: `README.md`
- Modify: `docs/boomerang-instrumentation.md`
- Modify: `docs/status/README.md`
- Modify: `docs/adr/0001-host-managed-mpulse-profiles.md`
- Create: `docs/adr/0002-mpulse-multi-tenant-beacon-fanout.md`
- Modify: `docs/adr/README.md`

**Step 1: Update the accepted operational documentation**

Organize the README by task with setup first, then enable/disable/primary operations, then adding or editing profiles. Include a v2 example with explicit `enabled`. Explain that:

- one primary runtime supplies plugins and measurements;
- every enabled tenant receives each beacon attempt;
- only enabled page keys appear in public browser configuration;
- custom tenant definitions must be aligned;
- configuration and delivery are best effort under network failure; and
- beacon and ingestion volume multiply with enabled tenants.

Update the instrumentation and status notes. Mark ADR 0001 superseded and add accepted ADR 0002 covering the new registry, browser trust boundary, tenant fanout, operational state, migration, alternatives, and rollback.

**Step 2: Verify stale switching language is absent from active documentation**

Run:

```bash
rg -n "vst-mpulse switch|remote-mpulse-current|VST_MPULSE_PROFILE|mpulse-profiles.v1" README.md docs/adr docs/status docs/boomerang-instrumentation.md deploy/mpulse Makefile
```

Expected: no active documentation, examples, schemas, or Make targets retain the old contract; historical implementation plans may still describe it.

**Step 3: Commit**

```bash
git add README.md docs/boomerang-instrumentation.md docs/status/README.md docs/adr
git commit -m "Document multi-tenant mPulse operations"
```

### Task 7: Run Full Verification And Prepare The Live Upgrade

**Files:**
- Modify only if verification exposes a defect.

**Step 1: Run static helper validation**

Run: `make test-code-quality`

Expected: exit 0.

**Step 2: Run the complete test suite**

Run: `make test`

Expected: all Python, browser, and Rust tests pass with no failures.

**Step 3: Build the complete release**

Run: `make build`

Expected: the SvelteKit static site, static-output verification, and Rust WebAssembly runtime all build successfully.

**Step 4: Audit the final diff and repository state**

Run:

```bash
git diff --check
git status --short --branch
rg -n "secondary_beacons" site scripts
```

Expected: no whitespace errors, no uncommitted implementation changes after the final commit, and no reliance on the removed historical Boomerang `secondary_beacons` option.

**Step 5: Commit any final verified adjustment**

Only create a final adjustment commit if the verification steps required a code or documentation change. Do not deploy to the Linode until the committed implementation and migration path have been reviewed in the final diff.
