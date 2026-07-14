# ADR 0002: Multi-Tenant mPulse Beacon Fanout

## Status

Accepted on 2026-07-13.

## Context

VirtualSpaceTrotting needs every completed beacon to be sent to every configured destination that is currently enabled, while keeping tenant configuration out of the public repository.

Boomerang owns global page state and its plugin lifecycle, so independently loading one runtime per tenant risks duplicate listeners, competing session state, and duplicate primary measurements. Current tenant-delivered Boomerang and Akamai's current source do not provide a supported multi-tenant secondary-beacon option. A repository registry would also expose inactive tenant inventory in a public project.

## Decision

The protected host registry uses schema `virtual-space-trotting.mpulse-profiles.v2`. It contains a root `primary` profile name and an explicit Boolean `enabled` value for every endpoint/key pair. At least one profile must be enabled and the primary must refer to an enabled profile.

Caddy serves a generated `/mpulse-config.js` with `Cache-Control: no-store`. It contains only enabled profiles and the primary name. Disabled profile inventory remains in `/etc/opt/virtual-space-trotting/mpulse-profiles.json` and is not sent to browsers. The static release contains an inert placeholder and no tenant data.

The browser loads exactly one Boomerang runtime from the primary profile. That runtime owns plugins, measurements, sessions, and the normal primary beacon. A same-origin classic script captures native Fetch before Boomerang instrumentation, obtains current `/api/config.json` data for each enabled secondary, and subscribes once to Boomerang's finalized `beacon` event.

For each secondary, fanout shallow-clones the completed payload and replaces only the tenant-specific `h.key`, `h.d`, `h.t`, `h.cr`, and `rt.si` fields. All timing, resource, error, custom, initiator, sequence, and session-start fields remain unchanged. Delivery first uses `navigator.sendBeacon()` with `sb=1`, then captured native Fetch with `keepalive` if necessary. Fanout never sends a duplicate to the primary.

Each secondary has independent state. Configuration requests are strictly validated, collector URLs must be HTTPS without credentials, query, or fragment, pre-configuration queues are FIFO-bounded to 25 beacons and 30 seconds, and configuration refreshes run every five minutes. A failed refresh retains the last valid value only within its advertised cache lifetime; expired configuration is not used and triggers another request. Diagnostics are frozen and redacted. ResourceTiming tracks every supported initiator type except `beacon`, preventing normal `sendBeacon` mirrors from entering later waterfalls; a keepalive-Fetch fallback remains observable as `fetch`.

Operators use `vst-mpulse enable`, `disable`, and `primary`; `list`, `verify`, `edit`, `history`, and snapshot `rollback` are also available. The registry is the complete runtime state. Mutations use a narrow sudo boundary, lock, validation, tenant probing, atomic publication, public verification, sanitized history, bounded backups, and automatic restoration after failed verification.

## Consequences

- Every enabled tenant receives a best-effort attempt for each finalized beacon without multiple Boomerang runtimes on the page.
- The primary tenant determines available plugins and which measurements exist. A secondary tenant's own build does not enrich the mirrored payload.
- Custom dimensions, metrics, and timers need compatible definitions across enabled tenants.
- Beacon and ingestion volume grow in proportion to the enabled profile count.
- Browser and network failures are destination-specific, so tenant counts are not guaranteed to match exactly.
- Enabling, disabling, or changing the primary affects newly loaded pages; already-open pages retain their loaded configuration.
- Enabled mPulse page keys are necessarily public browser configuration. Disabled inventory, backups, and operational history remain host-protected.

## Alternatives Considered

- Load one Boomerang runtime per tenant:
  - Rejected because the runtimes share globals, event listeners, session state, and page measurements.
- Use Boomerang's historical `secondary_beacons` behavior:
  - Rejected because it is not present in the current Akamai source or the verified tenant-delivered build.
- Relay primary beacons through a server-side fanout service:
  - Rejected because it adds a new public ingestion service, payload handling boundary, availability dependency, and mPulse protocol maintenance burden.
- Duplicate instrumentation at build time:
  - Rejected because it makes configuration workstation-dependent and still does not solve multiple-runtime ownership.

## Rollback

`vst-mpulse rollback` restores the immediately preceding complete registry snapshot and republishes its generated browser configuration.

The host installer snapshots the existing CLI, privileged helper, parser, sudoers, administrator configuration, registry, public browser configuration, and Caddy state before changing them, and restores that set after any setup failure. If one-shot deployment has already activated a new application release when mPulse setup fails, it also attempts the existing previous-release directory rollback.

## Verification

- Registry, mutation, rollback, CLI, installer, sudoers, and one-shot deployment behavior have focused Python tests.
- The classic fanout script is executed in isolated Node VM tests covering tenant configuration, payload preservation, native transport fallback, queue limits, refresh, failure isolation, event attachment, and redacted diagnostics.
- Static template tests require the host configuration and fanout ordering, primary loader selection, inert placeholder, and complete ResourceTiming initiator allowlist except `beacon`.
- `vst-mpulse verify` probes every enabled script/config pair and verifies the complete public browser configuration and public health endpoint.
