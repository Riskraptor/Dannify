// Runs before every build, after prepare.mjs: src/data/relay.json, the room
// service the apps use now. That is the first relay in the signed live
// settings (live.json, signed with the release key), so the status page and
// /relay/health (scripts/finish.mjs) follow a move without an edit here.
// When the settings cannot be read or do not verify, the last known one.

import { createHash, createPublicKey, verify } from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const LIVE_SETTINGS = 'https://dannify-live.onrender.com/live.json';
const FALLBACK = 'https://dannify-relay-2.onrender.com';
// The release key's public half (Backend/dannify/updates.py PUBLIC_KEY).
const RELEASE_KEY = 'e6946c1597fd9f26d2c0f87da91a5cf06e318ef92af3bca9899b72c8f905f5b8';
const SPKI_ED25519 = Buffer.from('302a300506032b6570032100', 'hex');

const say = (...a) => console.log('[relay]', ...a);

async function get(url) {
  const res = await fetch(url, { headers: { 'User-Agent': 'dannify-website-build' }, signal: AbortSignal.timeout(15000) });
  if (!res.ok) throw new Error(`${res.status} ${url}`);
  return Buffer.from(await res.arrayBuffer());
}

let url = FALLBACK;
try {
  const raw = await get(LIVE_SETTINGS);
  const sig = Buffer.from((await get(LIVE_SETTINGS + '.dsig')).toString('utf8').replace(/\s+/g, ''), 'hex');
  const data = JSON.parse(raw.toString('utf8'));
  // signing.statement in the app, kind "live".
  const digest = createHash('sha256').update(raw).digest('hex');
  const statement = Buffer.from(['dannify-release-v1', 'live', String(data.version), digest].join('\n'));
  const key = createPublicKey({ key: Buffer.concat([SPKI_ED25519, Buffer.from(RELEASE_KEY, 'hex')]), format: 'der', type: 'spki' });
  const first = Array.isArray(data.rooms?.servers) ? data.rooms.servers[0] : '';
  const host = /^wss:\/\/([A-Za-z0-9.-]+(?::\d+)?)\//.exec(typeof first === 'string' ? first : '');
  if (sig.length !== 64 || !verify(null, statement, key, sig)) say('live.json does not verify: keeping', url);
  else if (!host) say('live.json names no relay: keeping', url);
  else url = `https://${host[1]}`;
} catch (e) {
  say(`live settings not read (${e.message}): keeping`, url);
}
writeFileSync(join(ROOT, 'src/data/relay.json'), JSON.stringify({ url }) + '\n');
say('room service:', url);
