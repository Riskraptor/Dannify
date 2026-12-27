// Runs before every build (npm run build). It gathers what the pages show
// and serves, so the site needs no call to GitHub from a visitor's browser:
//
//   1. src/data/release.json  the newest release: each platform's file, its
//      size, SHA-256 and signature, and download counts per release (status).
//   2. public/latest.json     a copy of the download list, for anyone who asks.
//      The download list is GitHub Pages' latest.json, or the newest release
//      on GitHub when Pages has not caught up with it yet (from GitHub's API,
//      or from the release's own latest.json asset when the API refuses).
//   2b. public/dl/<tag>/      a mirror of the newest release's files (all but
//      latest.json), under their exact names, served from this site's CDN:
//      GitHub's file servers are slow on some networks. Each file is checked
//      against GitHub's size and the SHA-256 in the release's signed
//      update.json (or GitHub's digest); a file that fails keeps its GitHub
//      link. The site's links, /apk and latest.json point at the mirror.
//   3. public/screenshots/, public/thanks/  anything missing locally, fetched
//      once from the GitHub Pages site.
//   4. public/update.json(.dsig)  the signed update manifest, when a newer
//      valid one exists upstream than the one placed here (see README).
//
// Every source may fail: the build then uses what it has (the snapshot in
// src/data/release.fallback.json at worst) and says so, but never stops.

import { createPublicKey, createHash, verify } from 'node:crypto';
import { createReadStream, createWriteStream, existsSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const REPO = 'Riskraptor/Dannify';
const PAGES = 'https://riskraptor.github.io/Dannify/';
const SITE = 'https://dannify-app.vercel.app';
// The mirror: public/dl/<tag>/<asset name>, served at SITE/dl/<tag>/<asset name>.
const MIRROR_WORKERS = 4;
const MIRROR_TRIES = 4;
const MIRROR_STALL_MS = 60000;
// The release key's public half (Backend/dannify/updates.py PUBLIC_KEY).
const RELEASE_KEY = 'e6946c1597fd9f26d2c0f87da91a5cf06e318ef92af3bca9899b72c8f905f5b8';
// Where the signed update manifest is published besides this site.
const MANIFEST_SOURCES = [
  'https://dannify-live.onrender.com/update.json',
  `https://github.com/${REPO}/releases/latest/download/update.json`,
];
const SCREENSHOTS = ['home', 'search', 'lyrics-timing', 'year-in-music', 'albums', 'special-day']
  .flatMap((n) => [`${n}-800.webp`, `${n}-1440.webp`]).concat('art.webp').map((n) => `screenshots/${n}`)
  // The thank-you page PayPal returns to, kept as it is on GitHub Pages.
  .concat('thanks/index.html', 'thanks/dannify.svg');
const KINDS = [
  [/^Dannify-Setup-.*\.exe$/, 'windows', ''],
  [/^macos-.*-arm64\.dmg$/, 'macos', 'arm64'],
  [/^macos-.*-x64\.dmg$/, 'macos', 'x64'],
  [/^linux-.*_amd64\.deb$/, 'linux', 'amd64'],
  [/^android-.*-arm64\.apk$/, 'android', 'arm64'],
  [/^android-.*-x86_64\.apk$/, 'android', 'x86_64'],
];

const path = (...p) => join(ROOT, ...p);
const say = (...a) => console.log('[prepare]', ...a);

async function get(url, { json = true, binary = false, ms = 15000 } = {}) {
  const headers = { 'User-Agent': 'dannify-website-build' };
  if (url.startsWith('https://api.github.com/')) headers.Accept = 'application/vnd.github+json';
  const res = await fetch(url, { headers, signal: AbortSignal.timeout(ms), redirect: 'follow' });
  if (!res.ok) throw new Error(`${res.status} ${url}`);
  if (binary) return Buffer.from(await res.arrayBuffer());
  return json ? res.json() : res.text();
}

function kindOf(name) {
  const k = KINDS.find(([re]) => re.test(name));
  return k ? { platform: k[1], arch: k[2] } : null;
}

// --- 1 and 2: the release --------------------------------------------------------
async function release() {
  const fallback = JSON.parse(readFileSync(path('src/data/release.fallback.json'), 'utf8'));
  let latest;
  try {
    latest = await get(PAGES + 'latest.json');
    say(`latest.json: ${latest.version}, ${latest.files.length} files`);
  } catch (e) {
    say(`latest.json unavailable (${e.message}): using the snapshot`);
    latest = { version: fallback.version, published: fallback.published, page: fallback.page, files: fallback.files };
  }

  let releases = null;
  // True when GitHub's API refused (it allows 60 calls an hour per address)
  // and the newest release came from its own latest.json asset instead: that
  // has the files but no download counts or digests.
  let fromFeed = false;
  try {
    releases = await get(`https://api.github.com/repos/${REPO}/releases?per_page=20`);
  } catch (e) {
    say(`GitHub releases unavailable (${e.message}): trying the newest release's own latest.json`);
    try {
      const rel = await get(`https://github.com/${REPO}/releases/latest/download/latest.json`);
      if (!rel || typeof rel.tag_name !== 'string' || !Array.isArray(rel.assets)) throw new Error('not a release');
      rel.assets = rel.assets.map((a) => ({
        ...a,
        browser_download_url: a.browser_download_url || `https://github.com/${REPO}/releases/download/${rel.tag_name}/${a.name}`,
      }));
      releases = [rel];
      fromFeed = true;
      say(`the newest release is ${tagVersion(rel)} (its latest.json): checksums from its signed update.json`);
    } catch (e2) {
      say(`the newest release's latest.json unavailable too (${e2.message}): checksums from the snapshot`);
    }
  }

  // GitHub Pages' list can lag behind a release just published: the newest
  // published release on GitHub wins, with its own files.
  const published = (releases || []).filter((r) => !r.draft && !r.prerelease && typeof r.tag_name === 'string');
  const newest = published.reduce((a, r) => (!a || newer(tagVersion(r), tagVersion(a)) ? r : a), null);
  if (newest && newer(tagVersion(newest), latest.version)) {
    say(`the newest release is ${tagVersion(newest)}, newer than the download list's ${latest.version}: its files from GitHub`);
    latest = fromRelease(newest, latest);
  }

  // The signed update manifest placed here (step 4 runs first) has every
  // file's SHA-256 when it is for this version: the mirror checks against it,
  // and the download page shows it when GitHub gives no digest.
  manifestSums(latest.version);

  // The mirror of the release the download list is on.
  const current = published.find((r) => tagVersion(r) === latest.version);
  let mirrored = new Map();
  if (current) {
    try {
      mirrored = await mirror(current);
    } catch (e) {
      say(`mirror: failed (${e.message}): every link stays on GitHub`);
    }
  } else {
    say('mirror: no GitHub release data for this version: every link stays on GitHub');
  }
  const local = (name, url) => (mirrored.has(name) ? `${SITE}/dl/${mirrored.get(name)}/${name}` : url);

  const known = new Map(fallback.files.map((f) => [f.name, f]));
  const assets = new Map();
  for (const r of releases || []) for (const a of r.assets || []) assets.set(a.name, a);

  const files = latest.files.map((f) => {
    const a = assets.get(f.name);
    const before = known.get(f.name) || {};
    const digest = a && typeof a.digest === 'string' && a.digest.startsWith('sha256:') ? a.digest.slice(7) : signedSums.get(f.name) || before.sha256;
    const signed = releases ? assets.has(f.name + '.dsig') : Boolean(before.sig);
    return {
      platform: f.platform,
      arch: f.arch || '',
      name: f.name,
      size: f.size,
      url: local(f.name, f.url),
      github: f.url,
      version: f.version || latest.version,
      sha256: digest || null,
      sig: signed ? local(f.name + '.dsig', f.url + '.dsig') : null,
      downloads: a ? a.download_count ?? null : before.downloads ?? null,
    };
  });

  const history = releases && !fromFeed
    ? releases.filter((r) => !r.draft && !r.prerelease).slice(0, 12).map((r) => {
        const per = {};
        for (const a of r.assets || []) {
          const k = kindOf(a.name);
          if (k) per[k.platform] = (per[k.platform] || 0) + a.download_count;
        }
        return {
          version: String(r.tag_name).replace(/^v/i, ''),
          published: r.published_at,
          downloads: per,
          total: Object.values(per).reduce((s, n) => s + n, 0),
        };
      })
    : fallback.history;

  const data = {
    version: latest.version,
    published: latest.published || fallback.published,
    page: latest.page || `https://github.com/${REPO}/releases/tag/v${latest.version}`,
    releases: `https://github.com/${REPO}/releases`,
    key: RELEASE_KEY,
    files,
    history,
    built: new Date().toISOString(),
  };
  mkdirSync(path('src/data'), { recursive: true });
  writeFileSync(path('src/data/release.json'), JSON.stringify(data, null, 2) + '\n');
  // The same list for anyone who asks, with the mirror's address where it has the file.
  const served = {
    ...latest,
    files: latest.files.map((f) => (mirrored.has(f.name) ? { ...f, url: local(f.name, f.url), github: f.url } : f)),
  };
  writeFileSync(path('public/latest.json'), JSON.stringify(served, null, 2) + '\n');
  say(`release.json: ${data.version}, ${files.length} files, ${history.length} releases of history`);
}

const tagVersion = (r) => String(r.tag_name).replace(/^v/i, '');

/** A download list in latest.json's shape from a GitHub release: its files
 *  for each platform, and the older list's file where it has none (macOS). */
function fromRelease(rel, old) {
  const key = (f) => `${f.platform}/${f.arch || ''}`;
  const fresh = new Map();
  for (const a of rel.assets || []) {
    const k = kindOf(a.name);
    if (k) fresh.set(key(k), { platform: k.platform, arch: k.arch, name: a.name, size: a.size, url: a.browser_download_url });
  }
  const files = (old.files || []).map((f) => {
    const n = fresh.get(key(f));
    if (!n) return { ...f, version: f.version || old.version };
    fresh.delete(key(f));
    return n;
  });
  files.push(...fresh.values());
  return {
    version: tagVersion(rel),
    published: rel.published_at,
    page: rel.html_url || `https://github.com/${REPO}/releases/tag/${rel.tag_name}`,
    files,
  };
}

// --- 2b: the mirror ----------------------------------------------------------------
const SAFE = /^[A-Za-z0-9][A-Za-z0-9._+-]*$/;
// File name -> SHA-256 from the mirrored release's signed update.json, when it
// verifies: the checksums the download page shows when GitHub gives none.
const signedSums = new Map();

function sha256File(file) {
  return new Promise((resolve, reject) => {
    const h = createHash('sha256');
    createReadStream(file).on('error', reject).on('data', (c) => h.update(c)).on('end', () => resolve(h.digest('hex')));
  });
}

/** Downloads *url* to *to*, checking its size and SHA-256 (when known) on the
 *  way; nothing lands at *to* unless both match. Gives up on a stall. */
async function fetchChecked(url, to, size, sha256) {
  const part = to + '.part';
  const ctrl = new AbortController();
  let timer;
  const arm = () => {
    clearTimeout(timer);
    timer = setTimeout(() => ctrl.abort(new Error(`no data for ${MIRROR_STALL_MS / 1000} s`)), MIRROR_STALL_MS);
  };
  arm();
  try {
    const res = await fetch(url, { headers: { 'User-Agent': 'dannify-website-build' }, redirect: 'follow', signal: ctrl.signal });
    if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);
    const h = createHash('sha256');
    let got = 0;
    await pipeline(
      Readable.fromWeb(res.body),
      async function* (chunks) {
        for await (const c of chunks) {
          arm();
          got += c.length;
          h.update(c);
          yield c;
        }
      },
      createWriteStream(part),
    );
    if (got !== size) throw new Error(`size ${got}, GitHub says ${size}`);
    const sum = h.digest('hex');
    if (sha256 && sum !== sha256) throw new Error(`SHA-256 ${sum}, expected ${sha256}`);
    renameSync(part, to);
  } catch (e) {
    rmSync(part, { force: true });
    throw ctrl.signal.aborted && ctrl.signal.reason instanceof Error ? ctrl.signal.reason : e;
  } finally {
    clearTimeout(timer);
  }
}

/** One file of the mirror: kept when already here and right, else fetched,
 *  with retries. Throws with the reason when it cannot be had. */
async function mirrorFile(asset, dir, sha256) {
  const to = join(dir, asset.name);
  if (existsSync(to) && statSync(to).size === asset.size && (!sha256 || (await sha256File(to)) === sha256)) return 'already here, checked';
  rmSync(to, { force: true });
  let last;
  for (let i = 1; i <= MIRROR_TRIES; i++) {
    try {
      await fetchChecked(asset.browser_download_url, to, asset.size, sha256);
      return i > 1 ? `fetched and checked (try ${i})` : 'fetched and checked';
    } catch (e) {
      last = e;
      say(`mirror: ${asset.name} try ${i} of ${MIRROR_TRIES} failed (${e.message})`);
      if (i < MIRROR_TRIES) await new Promise((r) => setTimeout(r, 2000 * i * i));
    }
  }
  throw last;
}

/** Mirrors every file of *rel* but latest.json into public/dl/<tag>/.
 *  Returns name -> tag for each file that is here and checked. */
async function mirror(rel) {
  const tag = rel.tag_name;
  const done = new Map();
  if (!SAFE.test(tag)) {
    say(`mirror: unexpected tag ${JSON.stringify(tag)}: every link stays on GitHub`);
    return done;
  }
  const root = path('public/dl');
  const dir = join(root, tag);
  mkdirSync(dir, { recursive: true });
  // Only the current release is served; one left from an earlier build goes.
  for (const old of readdirSync(root)) if (old !== tag) rmSync(join(root, old), { recursive: true, force: true });

  const assets = (rel.assets || []).filter((a) => a.name !== 'latest.json');
  for (const a of assets) if (!SAFE.test(a.name)) say(`mirror: ${JSON.stringify(a.name)} skipped (unexpected name)`);
  const wanted = assets.filter((a) => SAFE.test(a.name) && Number.isInteger(a.size) && a.size > 0);
  const digest = (a) => (typeof a.digest === 'string' && a.digest.startsWith('sha256:') ? a.digest.slice(7).toLowerCase() : null);
  const started = Date.now();
  const failed = [];

  // First the release's signed update.json: the SHA-256 of every other file.
  const sums = signedSums;
  const head = ['update.json', 'update.json.dsig'].map((n) => wanted.find((a) => a.name === n));
  if (head.every(Boolean)) {
    try {
      for (const a of head) say(`mirror: ${a.name} ${await mirrorFile(a, dir, digest(a))}`);
      for (const a of head) done.set(a.name, tag);
      const raw = readFileSync(join(dir, 'update.json'));
      const v = believe(raw, readFileSync(join(dir, 'update.json.dsig'), 'utf8'));
      if (v && v.version === tagVersion(rel)) {
        for (const f of JSON.parse(raw.toString('utf8')).files || []) {
          if (f && typeof f.name === 'string' && typeof f.sha256 === 'string') sums.set(f.name, f.sha256.toLowerCase());
        }
        say(`mirror: the release's update.json (${v.version}) verifies: ${sums.size} signed SHA-256 sums`);
      } else {
        say("mirror: the release's update.json does not verify: checked against GitHub's digests only");
      }
    } catch (e) {
      for (const a of head) {
        done.delete(a.name);
        rmSync(join(dir, a.name), { force: true });
      }
      failed.push(`update.json and update.json.dsig (${e.message})`);
    }
  } else {
    say(sums.size
      ? "mirror: the release has no update.json: checked against the signed update.json here"
      : "mirror: the release has no update.json: checked against GitHub's digests only");
  }

  const queue = wanted.filter((a) => !head.includes(a)).sort((x, y) => y.size - x.size);
  const work = async () => {
    for (let a = queue.shift(); a; a = queue.shift()) {
      const signed = sums.get(a.name);
      const github = digest(a);
      if (signed && github && signed !== github) {
        failed.push(`${a.name} (update.json and GitHub disagree on its SHA-256)`);
        continue;
      }
      try {
        say(`mirror: ${a.name} ${await mirrorFile(a, dir, signed || github)}`);
        done.set(a.name, tag);
      } catch (e) {
        rmSync(join(dir, a.name), { force: true });
        failed.push(`${a.name} (${e.message})`);
      }
    }
  };
  await Promise.all(Array.from({ length: MIRROR_WORKERS }, work));

  const bytes = wanted.filter((a) => done.has(a.name)).reduce((s, a) => s + a.size, 0);
  const secs = ((Date.now() - started) / 1000).toFixed(0);
  say(`mirror: ${done.size} of ${wanted.length} files of ${tag} at /dl/${tag}/ (${(bytes / 1048576).toFixed(1)} MB, ${secs} s)`);
  for (const f of failed) say(`mirror: NOT MIRRORED ${f}: its link stays on GitHub`);
  return done;
}

// --- 3: screenshots and the thank-you page ---------------------------------------
async function screenshots() {
  for (const name of SCREENSHOTS) {
    const to = path('public', name);
    if (existsSync(to)) continue;
    try {
      mkdirSync(dirname(to), { recursive: true });
      writeFileSync(to, await get(PAGES + name, { binary: true }));
      say(`fetched ${name}`);
    } catch (e) {
      say(`${name} missing (${e.message})`);
    }
  }
}

// --- 4: the signed update manifest ---------------------------------------------
const SPKI_ED25519 = Buffer.from('302a300506032b6570032100', 'hex');

/** {version, expires} when *raw* is a well-formed, unexpired manifest the
 *  release key signed (signing.statement in the app); otherwise null. */
function believe(raw, sigText) {
  try {
    const data = JSON.parse(raw.toString('utf8'));
    const sig = Buffer.from(String(sigText).replace(/\s+/g, ''), 'hex');
    if (sig.length !== 64 || typeof data.version !== 'string') return null;
    if (!(data.expires > Date.now() / 1000)) return null;
    const digest = createHash('sha256').update(raw).digest('hex');
    const statement = Buffer.from(['dannify-release-v1', 'update', data.version, digest].join('\n'));
    const key = createPublicKey({ key: Buffer.concat([SPKI_ED25519, Buffer.from(RELEASE_KEY, 'hex')]), format: 'der', type: 'spki' });
    return verify(null, statement, key, sig) ? { version: data.version, expires: data.expires } : null;
  } catch {
    return null;
  }
}

const newer = (a, b) => {
  const pa = a.split(/[.-]/).map(Number), pb = b.split(/[.-]/).map(Number);
  for (let i = 0; i < 3; i++) if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0);
  return false;
};

async function manifest() {
  const here = path('public/update.json');
  let best = null;
  if (existsSync(here) && existsSync(here + '.dsig')) {
    const v = believe(readFileSync(here), readFileSync(here + '.dsig', 'utf8'));
    say(v ? `update.json placed here: ${v.version}, signature good` : 'update.json placed here does not verify (expired or unsigned)');
    if (v) best = { ...v, local: true };
  }
  for (const url of MANIFEST_SOURCES) {
    try {
      const raw = await get(url, { binary: true });
      const sig = await get(url + '.dsig', { json: false });
      const v = believe(raw, sig);
      if (!v) { say(`${url}: does not verify, ignored`); continue; }
      if (!best || newer(v.version, best.version)) best = { ...v, raw, sig, url };
    } catch (e) {
      say(`${url}: ${e.message}`);
    }
  }
  if (best && !best.local) {
    writeFileSync(here, best.raw);
    writeFileSync(here + '.dsig', best.sig);
    say(`update.json ${best.version} copied from ${best.url}`);
  } else if (!best) {
    say('no update manifest yet: /update.json will answer 404 until one is placed in public/');
  }
  // What the status page shows about it (read at build time, no 404 to fetch).
  writeFileSync(path('src/data/manifest.json'), JSON.stringify(best ? { version: best.version, expires: best.expires } : null) + '\n');
}

/** The SHA-256 of each file in public/update.json, into signedSums, when it
 *  verifies and is for *version*. */
function manifestSums(version) {
  const here = path('public/update.json');
  if (!existsSync(here) || !existsSync(here + '.dsig')) return;
  const raw = readFileSync(here);
  const v = believe(raw, readFileSync(here + '.dsig', 'utf8'));
  if (!v || v.version !== version) return;
  for (const f of JSON.parse(raw.toString('utf8')).files || []) {
    if (f && typeof f.name === 'string' && typeof f.sha256 === 'string') signedSums.set(f.name, f.sha256.toLowerCase());
  }
  say(`update.json here (${version}) verifies: ${signedSums.size} signed SHA-256 sums`);
}

// The manifest first: the release step reads its checksums.
await manifest();
await release().catch((e) => { console.error('[prepare] release data failed:', e); process.exitCode = 1; });
await screenshots();
