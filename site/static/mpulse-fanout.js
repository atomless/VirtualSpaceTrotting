(function installMPulseFanout(root) {
  "use strict";

  var CONFIG_REFRESH_MS = 5 * 60 * 1000;
  var MAX_QUEUE_AGE_MS = 30 * 1000;
  var MAX_QUEUE_LENGTH = 25;
  var API_KEY_PATTERN = /^[A-Za-z0-9]{5}(?:-[A-Za-z0-9]{5}){4}$/;
  var capturedFetch = typeof root.fetch === "function" ? root.fetch.bind(root) : null;
  var activeController = null;

  function frozen(value) {
    return root.Object.freeze(value);
  }

  function now() {
    return root.Date.now();
  }

  function validProfile(profile) {
    if (
      !profile ||
      typeof profile.name !== "string" ||
      !profile.name ||
      typeof profile.apiKey !== "string" ||
      !API_KEY_PATTERN.test(profile.apiKey) ||
      typeof profile.scriptBaseUrl !== "string"
    ) {
      return false;
    }

    try {
      var scriptUrl = new root.URL(profile.scriptBaseUrl);
      return (
        scriptUrl.protocol === "https:" &&
        !scriptUrl.username &&
        !scriptUrl.password &&
        !scriptUrl.search &&
        !scriptUrl.hash &&
        /\/boomerang\/$/.test(scriptUrl.pathname)
      );
    } catch (error) {
      return false;
    }
  }

  function secondaryProfiles(config) {
    if (
      !config ||
      typeof config.primary !== "string" ||
      !Array.isArray(config.profiles) ||
      !config.profiles.some(function isPrimary(profile) {
        return validProfile(profile) && profile.name === config.primary;
      })
    ) {
      return [];
    }

    return config.profiles.filter(function isSecondary(profile) {
      return validProfile(profile) && profile.name !== config.primary;
    });
  }

  function configUrl(profile, hostname, currentConfig) {
    var scriptUrl = new root.URL(profile.scriptBaseUrl);
    var url = new root.URL("/api/config.json", scriptUrl.origin);
    url.searchParams.set("key", profile.apiKey);
    url.searchParams.set("d", hostname);
    url.searchParams.set("acao", "");
    if (currentConfig) {
      url.searchParams.set("r", String(currentConfig.timestamp));
      url.searchParams.set("bcn", currentConfig.collector);
    }
    return url.toString();
  }

  function safeCollector(beaconUrl) {
    if (typeof beaconUrl !== "string" || !beaconUrl) return null;

    try {
      var collector = new root.URL(
        beaconUrl.indexOf("//") === 0 ? "https:" + beaconUrl : beaconUrl
      );
      if (
        collector.protocol !== "https:" ||
        !collector.hostname ||
        collector.username ||
        collector.password ||
        collector.search ||
        collector.hash
      ) {
        return null;
      }
      return collector.toString();
    } catch (error) {
      return null;
    }
  }

  function tenantConfig(payload, profile, hostname) {
    if (
      !payload ||
      payload["h.key"] !== profile.apiKey ||
      payload["h.d"] !== hostname ||
      typeof payload["h.t"] !== "number" ||
      !isFinite(payload["h.t"]) ||
      typeof payload["h.cr"] !== "string" ||
      !payload["h.cr"] ||
      typeof payload.session_id !== "string" ||
      !payload.session_id
    ) {
      return null;
    }

    var collector = safeCollector(payload.beacon_url);
    if (!collector) return null;

    return {
      apiKey: profile.apiKey,
      collector: collector,
      crumb: payload["h.cr"],
      domain: payload["h.d"],
      sessionId: payload.session_id,
      timestamp: payload["h.t"]
    };
  }

  function sessionSuffix(beacon) {
    if (typeof beacon["rt.si"] === "string") {
      var separator = beacon["rt.si"].lastIndexOf("-");
      if (separator >= 0) return beacon["rt.si"].slice(separator);
    }
    if (beacon["rt.ss"] !== undefined && beacon["rt.ss"] !== null) {
      return "-" + String(beacon["rt.ss"]);
    }
    return "";
  }

  function cloneForTenant(beacon, config) {
    var clone = {};
    root.Object.keys(beacon || {}).forEach(function copy(name) {
      clone[name] = beacon[name];
    });
    clone["h.key"] = config.apiKey;
    clone["h.d"] = config.domain;
    clone["h.t"] = config.timestamp;
    clone["h.cr"] = config.crumb;
    clone["rt.si"] = config.sessionId + sessionSuffix(beacon || {});
    clone.sb = 1;
    return clone;
  }

  function formBody(beacon) {
    var body = new root.URLSearchParams();
    root.Object.keys(beacon).forEach(function append(name) {
      var value = beacon[name];
      if (value !== undefined && value !== null) body.set(name, String(value));
    });
    return body;
  }

  function start(config, browserWindow) {
    if (activeController) return activeController;

    var target = browserWindow || root;
    var hostname = target.location && target.location.hostname;
    var profiles = typeof hostname === "string" && hostname
      ? secondaryProfiles(config)
      : [];
    var attached = false;
    var states = profiles.map(function createState(profile) {
      return {
        attemptedSends: 0,
        config: null,
        lastError: null,
        lastRefresh: "pending",
        name: profile.name,
        profile: profile,
        queue: [],
        state: "loading",
        timer: null
      };
    });

    function status() {
      var profileStatus = states.map(function summarize(state) {
        return frozen({
          attemptedSends: state.attemptedSends,
          lastError: state.lastError,
          lastRefresh: state.lastRefresh,
          name: state.name,
          queued: state.queue.length,
          state: state.state
        });
      });
      return frozen({ attached: attached, profiles: frozen(profileStatus) });
    }

    var controller = {};
    root.Object.defineProperty(controller, "status", {
      enumerable: true,
      get: status
    });
    activeController = frozen(controller);

    function send(state, beacon) {
      if (!state.config) return;

      state.attemptedSends += 1;
      var body = formBody(cloneForTenant(beacon, state.config));
      var accepted = false;
      try {
        if (target.navigator && typeof target.navigator.sendBeacon === "function") {
          accepted = target.navigator.sendBeacon(state.config.collector, body);
        }
      } catch (error) {
        accepted = false;
      }

      if (!accepted && capturedFetch) {
        try {
          capturedFetch(state.config.collector, {
            body: body,
            credentials: "omit",
            keepalive: true,
            method: "POST",
            mode: "no-cors"
          }).catch(function deliveryFailed() {
            state.lastError = "delivery";
          });
        } catch (error) {
          state.lastError = "delivery";
        }
      } else if (!accepted) {
        state.lastError = "delivery";
      }
    }

    function drain(state) {
      var cutoff = now() - MAX_QUEUE_AGE_MS;
      var queued = state.queue;
      state.queue = [];
      queued.forEach(function sendQueued(entry) {
        if (entry.queuedAt >= cutoff) send(state, entry.beacon);
      });
    }

    function queue(state, beacon) {
      if (state.queue.length >= MAX_QUEUE_LENGTH) state.queue.shift();
      var clone = {};
      root.Object.keys(beacon || {}).forEach(function copy(name) {
        clone[name] = beacon[name];
      });
      state.queue.push({ beacon: clone, queuedAt: now() });
    }

    function mirror(beacon) {
      states.forEach(function mirrorToProfile(state) {
        if (state.config) {
          send(state, beacon || {});
        } else if (state.state === "loading") {
          queue(state, beacon || {});
        }
      });
    }

    function attach() {
      if (
        attached ||
        !target.BOOMR ||
        typeof target.BOOMR.subscribe !== "function"
      ) {
        return;
      }
      target.BOOMR.subscribe("beacon", mirror);
      attached = true;
    }

    function scheduleRefresh(state) {
      state.timer = target.setTimeout(function refreshTenantConfig() {
        state.timer = null;
        load(state);
      }, CONFIG_REFRESH_MS);
    }

    function load(state) {
      if (!capturedFetch) {
        state.state = state.config ? "ready" : "failed";
        state.lastError = "configuration";
        state.lastRefresh = "failed";
        scheduleRefresh(state);
        return;
      }

      capturedFetch(configUrl(state.profile, hostname, state.config), {
        cache: "no-store",
        credentials: "omit",
        method: "GET",
        mode: "cors"
      })
        .then(function parseResponse(response) {
          if (!response || response.ok === false || typeof response.json !== "function") {
            throw new Error("invalid response");
          }
          return response.json();
        })
        .then(function acceptConfig(payload) {
          var parsed = tenantConfig(payload, state.profile, hostname);
          if (!parsed) throw new Error("invalid configuration");
          state.config = parsed;
          state.state = "ready";
          state.lastError = null;
          state.lastRefresh = "ok";
          drain(state);
        })
        .catch(function rejectConfig() {
          state.state = state.config ? "ready" : "failed";
          state.lastError = "configuration";
          state.lastRefresh = "failed";
        })
        .then(function scheduleNextRefresh() {
          scheduleRefresh(state);
        });
    }

    states.forEach(load);
    attach();
    target.addEventListener("vst:boomerang-ready", attach);

    return activeController;
  }

  root.VST_MPULSE_FANOUT = frozen({ start: start });
})(window);
