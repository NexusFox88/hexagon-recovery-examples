import { DatabaseSync } from 'node:sqlite';
import { Hexagon } from '@hexagon_ai/sdk';

const [id, file] = process.argv.slice(2);
const client = await Hexagon.local();
const job = await client.tracked(id);
const db = new DatabaseSync(file, { readOnly: true });
try {
  const result = await job.operation('reserve').recover('seat12B_v1', op => {
    const stop = db.prepare('SELECT stop_id FROM stopped WHERE generation=?').get(op.generation);
    const rows = db.prepare('SELECT receipt FROM bookings').all();
    if (!stop || !rows.length) return null;
    if (rows.length !== 1) throw new Error('Ambiguous receipt');
    const row = JSON.parse(rows[0].receipt);
    if (row.reply.seat !== '12B' || row.reply.status !== 'booked') throw new Error('Unexpected booking');
    return { ...row, stop_id: stop.stop_id };
  });
  if (result.outcome !== 'applied') throw new Error('Hold for reconciliation');
  if ((await client.externalRun(id)).state === 'running') await job.finish('completed');
  console.log(JSON.stringify(result.reply));
} finally {
  db.close();
}
