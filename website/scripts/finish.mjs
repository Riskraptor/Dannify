// Runs after `astro build`: adds to Vercel's route table (.vercel/output/
// config.json) what Astro has no words for:
//   - headers: JSON types and short caching for /update.json, its .dsig,
//     /latest.json and /.well-known/assetlinks.json; a few safety headers;
//   - /dl/<tag>/*: the mirror of the release's files (scripts/prepare.mjs):
//     cached for good (a tag's files never change), each with its own type;
//     Vercel's CDN answers byte ranges (206), which Windows updates need;
//   - /apk: a redirect to the newest arm64 APK (what a TV's Downloader opens),
//     on the mirror when it has it;
//   - /relay/health: the room service's /health (the one the apps use, from
//     src/data/relay.json), passed through so the status page can read it
//     from this origin. Vercel keeps each answer 10 seconds (20 more while
//     it asks again), so however many people watch the page, the service is
//     asked about once every 10 seconds; the page tells a kept answer from a
//     fresh one by X-Vercel-Cache and Age, and "Check again" asks past it.
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const CONFIG = join(ROOT, '.vercel/output/config.json');
const RELAY = (() => {
  try {
    return JSON.parse(readFileSync(join(ROOT, 'src/data/relay.json'), 'utf8')).url || 'https://dannify-relay-2.onrender.com';
  } catch {
    return 'https://dannify-relay-2.onrender.com';
  }
})();

if (!existsSync(CONFIG)) {
  console.warn('[finish] no .vercel/output/config.json: nothing to add');
  process.exit(0);
}
const config = JSON.parse(readFileSync(CONFIG, 'utf8'));
const release = JSON.parse(readFileSync(join(ROOT, 'src/data/release.json'), 'utf8'));
const apk = release.files.find((f) => f.platform === 'android' && f.arch === 'arm64') || release.files.find((f) => f.platform === 'android');

const json = (cache) => ({ 'content-type': 'application/json; charset=utf-8', 'cache-control': cache, 'access-control-allow-origin': '*' });
const added = [
  {
    src: '^/(.*)$',
    headers: {
      'x-content-type-options': 'nosniff',
      'referrer-policy': 'strict-origin-when-cross-origin',
      'permissions-policy': 'camera=(), microphone=(), geolocation=()',
      'x-frame-options': 'SAMEORIGIN',
    },
    continue: true,
  },
  { src: '^/\\.well-known/assetlinks\\.json$', headers: json('public, max-age=3600'), continue: true },
  { src: '^/update\\.json$', headers: json('public, max-age=0, s-maxage=300, must-revalidate'), continue: true },
  {
    src: '^/update\\.json\\.dsig$',
    headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'public, max-age=0, s-maxage=300, must-revalidate', 'access-control-allow-origin': '*' },
    continue: true,
  },
  { src: '^/latest\\.json$', headers: json('public, max-age=0, s-maxage=300, must-revalidate'), continue: true },
  // The mirror. A tag's files never change.
  { src: '^/dl/(.*)$', headers: { 'cache-control': 'public, max-age=31536000, immutable', 'access-control-allow-origin': '*' }, continue: true },
  ...[
    ['apk', 'application/vnd.android.package-archive', true],
    ['exe', 'application/octet-stream', true],
    ['zip', 'application/zip', true],
    ['deb', 'application/vnd.debian.binary-package', true],
    ['dsig', 'text/plain; charset=utf-8', false],
    ['json', 'application/json; charset=utf-8', false],
  ].map(([ext, type, attachment]) => ({
    src: `^/dl/[^/]+/[^/]+\\.${ext}$`,
    headers: attachment ? { 'content-type': type, 'content-disposition': 'attachment' } : { 'content-type': type },
    continue: true,
  })),
  {
    src: '^/relay/health/?$',
    dest: `${RELAY}/health`,
    headers: {
      'x-vercel-enable-rewrite-caching': '1',
      'cdn-cache-control': 'max-age=10, stale-while-revalidate=20',
      'cache-control': 'no-store',
    },
  },
];
if (apk) added.push({ src: '^/apk/?$', status: 302, headers: { Location: apk.url, 'cache-control': 'public, max-age=300' } });

// Before the filesystem: headers apply to static files too.
const at = config.routes.findIndex((r) => r.handle === 'filesystem');
config.routes.splice(at < 0 ? 0 : at, 0, ...added);
writeFileSync(CONFIG, JSON.stringify(config, null, '\t') + '\n');
console.log(`[finish] ${added.length} routes added (apk → ${apk ? apk.name : 'none'}; relay → ${RELAY})`);
