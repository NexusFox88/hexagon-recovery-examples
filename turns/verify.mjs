// Run only against an empty, migrated local test database.
import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const [plane, project, python, checker] = process.argv.slice(2).map(p => resolve(p));
const root = pathToFileURL(plane + '/');
const load = file => import(new URL(file, root));
const { openDatabase } = await load('modules/storage/database.js');
const { initializeOwner } = await load('modules/credentials/api-auth.js');
const { createServer } = await load('apps/control-plane/server.js');
const { Runs } = await load('modules/execution/runs.js');
const url = new URL(process.env.TEST_DATABASE_URL);
assert.ok(['127.0.0.1', 'localhost'].includes(url.hostname));
if (url.search) assert.match(url.search, /^\?host=\/tmp\/hxdp\.[a-zA-Z0-9]+$/);
const pool = openDatabase(url.toString());
const app = createServer(pool);
const folder = await mkdtemp(join(tmpdir(), 'hexagon-turns-'));
try {
  assert.equal((await pool.query('SELECT 1 FROM tenants LIMIT 1')).rowCount, 0);
  const owner = await initializeOwner(pool);
  const { tenant } = owner;
  const session = randomUUID();
  const address = await app.listen({ host: '127.0.0.1', port: 0 });
  await writeFile(join(folder, 'owner.json'), JSON.stringify(owner), { mode: 0o600 });
  await writeFile(join(folder, 'connection.json'), JSON.stringify({
    version: 1, data_directory: folder, base_url: address,
  }), { mode: 0o600 });
  await pool.query(`INSERT INTO connections(tenant_id,id,kind,provider,name,status,enabled)
    VALUES($1,'box','sandbox','fixture','fixture','ready',true),
          ($1,'lm','model','fixture','fixture','ready',true)`, [tenant]);
  await pool.query("INSERT INTO agents(tenant_id,id,name,definition) VALUES($1,'shop','fixture','{}')", [tenant]);
  await pool.query(`INSERT INTO sessions(tenant_id,id,agent_id,sandbox_connection_id,model_connection_id,definition)
    VALUES($1,$2,'shop','box','lm','{}')`, [tenant, session]);

  const runs = new Runs(pool);
  async function turn(amount) {
    const input = 'How much is delivery at ' + amount + '?';
    const row = await runs.submit(tenant, session, randomUUID(), input, { channel: 'private-room' });
    const lease = await runs.claim('fixture-worker');
    await runs.advance(lease, 'provisioning');
    await runs.advance(lease, 'running');
    const fee = amount >= 500 ? 0 : 6;
    await runs.advance(lease, 'completed', {
      role: 'assistant', text: 'The delivery fee for this order is ' + fee + '.',
      artifacts: ['private-file'],
    });
    return row.id;
  }
  const ids = [await turn(499), await turn(500)];
  const child = spawn(python, [checker ?? fileURLToPath(new URL('verify.py', import.meta.url)), ...ids], {
    cwd: project, stdio: 'inherit',
    env: { HEXAGON_DATA_DIR: folder, PATH: process.env.PATH, HOME: folder,
      NO_PROXY: '127.0.0.1,localhost', FUSEKI_PORT: process.env.FUSEKI_PORT },
  });
  const [status] = await once(child, 'exit');
  assert.equal(status, 0);
} finally {
  await app.close();
  await pool.end();
  await rm(folder, { recursive: true, force: true });
}
