import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../static/mpulse-fanout.js', import.meta.url), 'utf8');

const KEYS = {
  primary: 'AAAAA-BBBBB-CCCCC-DDDDD-EEEEE',
  secondary: 'FFFFF-GGGGG-HHHHH-IIIII-JJJJJ',
  third: 'KKKKK-LLLLL-MMMMM-NNNNN-OOOOO'
};

function profile(name, apiKey, origin) {
  return {
    apiKey,
    name,
    scriptBaseUrl: `${origin}/boomerang/`
  };
}

function registry(profiles = [
  profile('primary', KEYS.primary, 'https://primary.example'),
  profile('secondary', KEYS.secondary, 'https://secondary.example')
]) {
  return { primary: 'primary', profiles };
}

function tenantConfig(apiKey, overrides = {}) {
  return {
    'h.key': apiKey,
    'h.d': 'vst.example.com',
    'h.t': 12345,
    'h.cr': `crumb-${apiKey.slice(0, 5)}`,
    session_id: `session-${apiKey.slice(0, 5)}`,
    beacon_url: '//collector.example/collect',
    ...overrides
  };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, reject, resolve };
}

function jsonResponse(payload, { cacheControl = 'max-age=900', ok = true } = {}) {
  return {
    headers: {
      get(name) {
        return name.toLowerCase() === 'cache-control' ? cacheControl : null;
      }
    },
    ok,
    json: async () => payload
  };
}

async function settle() {
  await new Promise((resolve) => setImmediate(resolve));
}

function createFixture({ fetchImpl, sendBeacon = () => true } = {}) {
  const events = new Map();
  const fetchCalls = [];
  const sendCalls = [];
  const subscriptions = [];
  const timers = [];
  let now = 1_000;

  const nativeFetch = async (url, options = {}) => {
    fetchCalls.push([String(url), options]);
    if (fetchImpl) return fetchImpl(String(url), options);
    const key = new URL(String(url)).searchParams.get('key');
    return jsonResponse(tenantConfig(key));
  };

  const window = {
    Date: { now: () => now },
    Object,
    Promise,
    URL,
    URLSearchParams,
    addEventListener(name, callback) {
      const callbacks = events.get(name) || new Set();
      callbacks.add(callback);
      events.set(name, callbacks);
    },
    removeEventListener(name, callback) {
      events.get(name)?.delete(callback);
    },
    dispatchEvent(event) {
      for (const callback of events.get(event.type) || []) callback(event);
    },
    fetch: nativeFetch,
    location: { hostname: 'vst.example.com' },
    navigator: {
      sendBeacon(url, body) {
        sendCalls.push([String(url), body]);
        return sendBeacon(String(url), body);
      }
    },
    setTimeout(callback, delay) {
      timers.push({ callback, delay });
      return timers.length;
    },
    clearTimeout() {}
  };
  window.window = window;

  const context = vm.createContext({ window });
  vm.runInContext(source, context, { filename: 'mpulse-fanout.js' });

  function installBoomerang() {
    window.BOOMR = {
      version: '1.815.0',
      subscribe(name, callback) {
        subscriptions.push([name, callback]);
      }
    };
    return window.BOOMR;
  }

  return {
    advance(milliseconds) {
      now += milliseconds;
    },
    dispatchReady() {
      window.dispatchEvent({ type: 'vst:boomerang-ready' });
    },
    fetchCalls,
    installBoomerang,
    nativeFetch,
    sendCalls,
    subscriptions,
    timers,
    window
  };
}

function decodeBody(body) {
  return Object.fromEntries(new URLSearchParams(String(body)));
}

test('exports a frozen start-only browser API', () => {
  const fixture = createFixture();

  assert.deepEqual(Object.keys(fixture.window.VST_MPULSE_FANOUT), ['start']);
  assert.equal(typeof fixture.window.VST_MPULSE_FANOUT.start, 'function');
  assert.equal(Object.isFrozen(fixture.window.VST_MPULSE_FANOUT), true);
});

test('requests tenant configuration for secondary profiles only', async () => {
  const fixture = createFixture();
  fixture.installBoomerang();

  fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();

  assert.equal(fixture.fetchCalls.length, 1);
  const configUrl = new URL(fixture.fetchCalls[0][0]);
  assert.equal(configUrl.origin, 'https://secondary.example');
  assert.equal(configUrl.pathname, '/api/config.json');
  assert.equal(configUrl.searchParams.get('key'), KEYS.secondary);
  assert.equal(configUrl.searchParams.get('d'), 'vst.example.com');
  assert.equal(configUrl.searchParams.has('acao'), true);
  assert.equal(fixture.fetchCalls[0][1].credentials, 'omit');
});

test('mirrors a cloned beacon with only tenant identity fields replaced', async () => {
  const fixture = createFixture();
  fixture.installBoomerang();
  fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();

  const original = {
    'h.key': KEYS.primary,
    'h.d': 'vst.example.com',
    'h.t': 111,
    'h.cr': 'primary-crumb',
    'rt.si': 'primary-session-777',
    'rt.ss': 777,
    'http.initiator': 'xhr',
    'rt.start': 'manual',
    'restiming': 'resource-waterfall',
    'err': 'captured-error',
    'c.custom': 'value',
    n: 9
  };
  fixture.subscriptions[0][1](original);

  assert.deepEqual(original, {
    'h.key': KEYS.primary,
    'h.d': 'vst.example.com',
    'h.t': 111,
    'h.cr': 'primary-crumb',
    'rt.si': 'primary-session-777',
    'rt.ss': 777,
    'http.initiator': 'xhr',
    'rt.start': 'manual',
    restiming: 'resource-waterfall',
    err: 'captured-error',
    'c.custom': 'value',
    n: 9
  });
  assert.equal(fixture.sendCalls.length, 1);
  const mirrored = decodeBody(fixture.sendCalls[0][1]);
  assert.equal(mirrored['h.key'], KEYS.secondary);
  assert.equal(mirrored['h.d'], 'vst.example.com');
  assert.equal(mirrored['h.t'], '12345');
  assert.equal(mirrored['h.cr'], 'crumb-FFFFF');
  assert.equal(mirrored['rt.si'], 'session-FFFFF-777');
  assert.equal(mirrored['rt.ss'], '777');
  assert.equal(mirrored['http.initiator'], 'xhr');
  assert.equal(mirrored.restiming, 'resource-waterfall');
  assert.equal(mirrored.err, 'captured-error');
  assert.equal(mirrored['c.custom'], 'value');
  assert.equal(mirrored.n, '9');
  assert.equal(mirrored.sb, '1');
});

test('builds a missing tenant session suffix from base36 session-start seconds', async () => {
  const fixture = createFixture();
  fixture.installBoomerang();
  fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();

  const sessionStart = 1_512_086_400_000;
  fixture.subscriptions[0][1]({ 'rt.ss': sessionStart, n: 1 });

  const mirrored = decodeBody(fixture.sendCalls[0][1]);
  const expectedSuffix = Math.round(sessionStart / 1000).toString(36);
  assert.equal(mirrored['rt.si'], `session-FFFFF-${expectedSuffix}`);
  assert.equal(mirrored['rt.ss'], String(sessionStart));
});

test('falls back to captured native Fetch without calling an instrumented wrapper', async () => {
  const fixture = createFixture({ sendBeacon: () => false });
  fixture.installBoomerang();
  let wrappedCalls = 0;
  fixture.window.fetch = () => {
    wrappedCalls += 1;
    throw new Error('instrumented Fetch should not be used');
  };

  fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();
  fixture.subscriptions[0][1]({ 'rt.si': 'primary-10', n: 1 });
  await settle();

  assert.equal(wrappedCalls, 0);
  const post = fixture.fetchCalls.find(([, options]) => options.method === 'POST');
  assert.ok(post);
  assert.equal(post[1].keepalive, true);
  assert.equal(post[1].mode, 'no-cors');
  assert.equal(post[1].credentials, 'omit');
  assert.equal(decodeBody(post[1].body).sb, '1');
});

test('drains a bounded FIFO queue and discards expired entries', async () => {
  const pending = deferred();
  const fixture = createFixture({ fetchImpl: () => pending.promise });
  fixture.installBoomerang();
  const controller = fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);

  for (let sequence = 1; sequence <= 27; sequence += 1) {
    fixture.subscriptions[0][1]({ 'rt.si': `primary-${sequence}`, n: sequence });
  }
  assert.equal(controller.status.profiles[0].queued, 25);

  pending.resolve(jsonResponse(tenantConfig(KEYS.secondary)));
  await settle();

  assert.equal(fixture.sendCalls.length, 25);
  assert.equal(decodeBody(fixture.sendCalls[0][1]).n, '3');
  assert.equal(decodeBody(fixture.sendCalls.at(-1)[1]).n, '27');

  const staleConfig = deferred();
  const stale = createFixture({ fetchImpl: () => staleConfig.promise });
  stale.installBoomerang();
  stale.window.VST_MPULSE_FANOUT.start(registry(), stale.window);
  stale.subscriptions[0][1]({ 'rt.si': 'primary-1', n: 1 });
  stale.advance(30_001);
  staleConfig.resolve(jsonResponse(tenantConfig(KEYS.secondary)));
  await settle();
  assert.equal(stale.sendCalls.length, 0);
});

test('retains valid tenant configuration when a refresh fails', async () => {
  let request = 0;
  const fixture = createFixture({
    fetchImpl: async (url) => {
      request += 1;
      if (request === 1) return jsonResponse(tenantConfig(KEYS.secondary));
      throw new Error('refresh unavailable');
    }
  });
  fixture.installBoomerang();
  const controller = fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();

  assert.equal(fixture.timers[0].delay, 300_000);
  fixture.timers[0].callback();
  await settle();
  const refreshUrl = new URL(fixture.fetchCalls[1][0]);
  assert.equal(refreshUrl.searchParams.has('r'), true);
  assert.equal(refreshUrl.searchParams.get('bcn'), '//collector.example/collect');
  fixture.subscriptions[0][1]({ 'rt.si': 'primary-2', n: 2 });

  assert.equal(fixture.sendCalls.length, 1);
  assert.equal(controller.status.profiles[0].state, 'ready');
  assert.equal(controller.status.profiles[0].lastRefresh, 'failed');
});

test('stops using expired tenant configuration and refreshes queued beacons', async () => {
  const replacement = deferred();
  let request = 0;
  const fixture = createFixture({
    fetchImpl: async () => {
      request += 1;
      if (request === 1) {
        return jsonResponse(tenantConfig(KEYS.secondary), { cacheControl: 'private, max-age=1' });
      }
      return replacement.promise;
    }
  });
  fixture.installBoomerang();
  const controller = fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();

  fixture.advance(1_001);
  fixture.subscriptions[0][1]({ 'rt.si': 'primary-5', n: 5 });

  assert.equal(fixture.sendCalls.length, 0);
  assert.equal(request, 2);
  assert.equal(controller.status.profiles[0].state, 'loading');
  assert.equal(controller.status.profiles[0].queued, 1);

  replacement.resolve(jsonResponse(tenantConfig(KEYS.secondary)));
  await settle();

  assert.equal(fixture.sendCalls.length, 1);
  assert.equal(decodeBody(fixture.sendCalls[0][1]).n, '5');
  assert.equal(controller.status.profiles[0].state, 'ready');
});

test('rejects unsafe tenant configuration and isolates destinations', async () => {
  const profiles = [
    profile('primary', KEYS.primary, 'https://primary.example'),
    profile('secondary', KEYS.secondary, 'https://secondary.example'),
    profile('third', KEYS.third, 'https://third.example')
  ];
  const fixture = createFixture({
    fetchImpl: async (url) => {
      const key = new URL(url).searchParams.get('key');
      if (key === KEYS.secondary) {
        return jsonResponse(tenantConfig(key, { beacon_url: 'http://collector.example/collect' }));
      }
      return jsonResponse(tenantConfig(key, { beacon_url: '//third-collector.example/collect' }));
    }
  });
  fixture.installBoomerang();
  const controller = fixture.window.VST_MPULSE_FANOUT.start(registry(profiles), fixture.window);
  await settle();
  fixture.subscriptions[0][1]({ 'rt.si': 'primary-3', n: 3 });

  assert.equal(fixture.sendCalls.length, 1);
  assert.equal(fixture.sendCalls[0][0], 'https://third-collector.example/collect');
  assert.deepEqual(
    controller.status.profiles.map(({ name, state }) => [name, state]),
    [['secondary', 'unavailable'], ['third', 'ready']]
  );
});

test('attaches once after Boomerang readiness', async () => {
  const fixture = createFixture();
  fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();

  assert.equal(fixture.subscriptions.length, 0);
  fixture.installBoomerang();
  fixture.dispatchReady();
  fixture.dispatchReady();

  assert.equal(fixture.subscriptions.length, 1);
  assert.equal(fixture.subscriptions[0][0], 'beacon');
});

test('exposes only frozen redacted diagnostics', async () => {
  const fixture = createFixture();
  fixture.installBoomerang();
  const controller = fixture.window.VST_MPULSE_FANOUT.start(registry(), fixture.window);
  await settle();
  fixture.subscriptions[0][1]({ 'rt.si': 'primary-4', secret: 'payload-value' });

  const status = controller.status;
  const serialized = JSON.stringify(status);
  assert.equal(Object.isFrozen(controller), true);
  assert.equal(Object.isFrozen(status), true);
  assert.equal(Object.isFrozen(status.profiles), true);
  assert.equal(Object.isFrozen(status.profiles[0]), true);
  assert.equal(status.profiles[0].attemptedSends, 1);
  assert.equal(serialized.includes(KEYS.secondary), false);
  assert.equal(serialized.includes('crumb-'), false);
  assert.equal(serialized.includes('collector'), false);
  assert.equal(serialized.includes('payload-value'), false);
});
