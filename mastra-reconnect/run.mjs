import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
import { chromium } from 'playwright';

const bundle = await build({
  entryPoints: [fileURLToPath(new URL('viewer.js', import.meta.url))],
  bundle: true, write: false, define: { 'process.env.NODE_ENV': '"production"' },
});
const chunk = (type, payload, runId = 'r1') => ({ type, payload, runId, from: 'AGENT' });
const history = (messages, hasMore = false) => chunk('thread-history', { messages, hasMore });
const message = (id, role, parts, metadata = {}) => ({
  id, role, createdAt: '2026-12-01T00:00:00Z', content: { format: 2, parts, metadata },
});
const user = id => message(id, 'user', [{ type: 'text', text: 'Ship parcel ' + id }]);
const call = { toolCallId: 'c1', toolName: 'ship', args: { parcel: 1 } };
const second = { toolCallId: 'c2', toolName: 'ship', args: { parcel: 2 } };
const invocation = toolInvocation => ({ type: 'tool-invocation', toolInvocation });
const other = message('m2', 'assistant', [invocation({ ...second, state: 'call' })], {
  runId: 'r1', pendingToolApprovals: { c2: { ...second, runId: 'r1' } },
});
const continuation = [
  chunk('start', { messageId: 'm3' }, 'r2'), chunk('step-start', { messageId: 'm3' }, 'r2'),
  chunk('text-start', { id: 'x' }, 'r2'), chunk('text-delta', { id: 'x', text: 'continued' }, 'r2'),
];
const send = (res, ...frames) => res.write(frames.map(f => 'data: ' + JSON.stringify(f) + '\n\n').join(''));
const state = page => page.locator('pre').evaluate(el => JSON.parse(el.textContent));
const waitFor = (page, expected) => page.waitForFunction(expected => {
  const text = document.querySelector('pre')?.textContent;
  if (!text) return false;
  const view = JSON.parse(text);
  return Object.keys(expected).every(k => JSON.stringify(view[k]) === JSON.stringify(expected[k]));
}, expected, { timeout: 5000 });

async function check(browser, name, store) {
  const connections = [];
  const errors = [];
  const server = createServer((req, res) => {
    if (req.method === 'GET' && req.url === '/') {
      return res.writeHead(200, { 'Content-Type': 'text/html' })
        .end('<div id="app"></div><script src="/viewer.js"></script>');
    }
    if (req.method === 'GET' && req.url === '/viewer.js') {
      return res.writeHead(200, { 'Content-Type': 'text/javascript' }).end(bundle.outputFiles[0].contents);
    }
    if (req.method === 'GET' && req.url === '/warehouse') {
      return res.writeHead(200, { 'Content-Type': 'text/html' }).end('<button>Approve shipment</button>');
    }
    if (req.method === 'POST' && req.url.endsWith('/threads/subscribe')) {
      req.resume();
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
      res.flushHeaders();
      connections.push(res);
      server.emit('stream', res);
      return;
    }
    res.writeHead(404).end();
  });
  const next = () => once(server, 'stream', { signal: AbortSignal.timeout(8000) }).then(([r]) => r);
  const context = await browser.newContext();
  try {
    server.listen(0, '127.0.0.1');
    await once(server, 'listening');
    const url = 'http://127.0.0.1:' + server.address().port;
    const tab = await context.newPage();
    tab.on('pageerror', error => errors.push(error));
    const [first] = await Promise.all([next(), tab.goto(url)]);
    send(first, history([user('old')], true));
    await waitFor(tab, { hasMore: true, ids: ['old'] });
    send(first, chunk('start', { messageId: 'm1' }), chunk('step-start', { messageId: 'm1' }),
      chunk('tool-call', call), chunk('tool-call-approval', call));
    await waitFor(tab, { waiting: true, ids: ['old', 'm1'] });
    const warehouse = await context.newPage();
    await warehouse.goto(url + '/warehouse');
    await warehouse.exposeFunction('approve', () =>
      store ? store.approve() : { tracking: 'test-73' });
    await warehouse.evaluate(() => {
      const button = document.querySelector('button');
      button.onclick = () => {
        button.disabled = true;
        window.approval = window.approve();
      };
    });
    const reconnect = next();
    first.end();
    const [resumed, reply] = await Promise.all([reconnect, (async () => {
      await warehouse.getByRole('button').click({ timeout: 3000 });
      return warehouse.evaluate(() => window.approval);
    })()]);
    const fresh = message('m1', 'assistant', [invocation({ ...call, state: 'result', result: reply })], { runId: 'r1' });
    const messages = { empty: [], page: [user('8'), user('9')], other: [fresh, other] }[name] ?? [fresh];
    send(resumed, history(messages, name === 'page'), ...(name === 'same-write' ? continuation : []));
    await tab.bringToFront();
    const ids = messages.map(m => m.id);
    if (name === 'same-write') ids.push('m3');
    await waitFor(tab, { ids, hasMore: name === 'page' });
    // Let effects from the history render settle before checking the flag.
    await tab.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(() => done()))));
    const view = await state(tab);
    if (ids.includes('m1')) {
      const results = view.parts.filter(p => p.toolInvocation?.state === 'result');
      assert.equal(results.length, 1);
      assert.deepEqual(results[0].toolInvocation.result, reply);
    }
    if (name === 'same-write') {
      assert.equal(view.parts.filter(p => p.text === 'continued').length, 1);
      assert.equal(view.run, 'r2');
    }
    // Record the pinned client's behavior. This is not an assertion about authorization.
    assert.equal(view.waiting, name !== 'same-write');
    console.log(name, { ids, hasMore: view.hasMore, waiting: view.waiting });
    if (name === 'result') {
      if (store) {
        // A deliberate host-side retry. The hook never sends this request by itself.
        await tab.exposeFunction('retryShipment', () => store.checkStaleRequest(reply));
        await tab.evaluate(() => window.retryShipment());
      }
      send(resumed, chunk('thread-run-status', { status: 'completed' }));
      await waitFor(tab, { waiting: false, ids });
      console.log('terminal status cleared the flag');
    }
    assert.equal(connections.length, 2);
    assert.deepEqual(errors, []);
  } finally {
    await context.close();
    for (const res of connections) res.end();
    server.close();
    server.closeAllConnections();
  }
}

const browser = await chromium.launch();
try {
  console.log('Chromium', browser.version());
  const store = process.argv.includes('--with-sdk') ? await (await import('./receipt.mjs')).shipment() : null;
  try {
    for (const name of ['result', 'empty', 'page', 'other', 'same-write']) {
      await check(browser, name, name === 'result' ? store : null);
    }
  } finally {
    await store?.close();
  }
} finally {
  await browser.close();
}
