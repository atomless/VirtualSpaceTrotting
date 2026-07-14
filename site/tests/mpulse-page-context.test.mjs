import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const scriptUrl = new URL('../static/mpulse-page-context.js', import.meta.url);

function executeFor(pathname) {
  assert.equal(existsSync(scriptUrl), true, 'mpulse-page-context.js must exist');
  const source = readFileSync(scriptUrl, 'utf8');
  const window = { location: { pathname } };
  window.window = window;
  vm.runInContext(source, vm.createContext({ window }), {
    filename: 'mpulse-page-context.js'
  });
  return window;
}

test('assigns stable page groups to every route family', () => {
  const examples = new Map([
    ['/', 'home'],
    ['/maps/', 'maps-index'],
    ['/maps/page/2/', 'maps-pagination'],
    ['/maps/asterfall-ring-terminal/', 'map-detail'],
    ['/categories/transport/', 'category'],
    ['/categories/transport/page/2/', 'category-pagination'],
    ['/blog/', 'blog']
  ]);

  for (const [pathname, expected] of examples) {
    assert.equal(executeFor(pathname).VST_MPULSE_PAGE_GROUP, expected, pathname);
  }
});

test('normalizes trailing slashes and assigns a bounded fallback group', () => {
  assert.equal(executeFor('/maps').VST_MPULSE_PAGE_GROUP, 'maps-index');
  assert.equal(executeFor('/unexpected/depth/').VST_MPULSE_PAGE_GROUP, 'other');
});

test('queues the page group before Boomerang loads', () => {
  const window = executeFor('/maps/example/');

  assert.deepEqual(Array.from(window.BOOMR_mq[0]), ['addVar', 'h.pg', 'map-detail']);
});
