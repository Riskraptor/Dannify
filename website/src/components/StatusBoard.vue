<script setup lang="ts">
// The public status board: the room service checked live from the browser
// (its /health; never /stats, which is the owner's), how many apps are
// online when the service says, the latest version, the update manifest
// served by this site, and download counts (GitHub's, refreshed live).
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

const props = defineProps<{
  t: Record<string, string>;
  lang: string;
  relay: string;
  latest: { version: string; published: string; page: string };
  files: { platform: string; name: string; downloads: number | null }[];
  names: Record<string, string>;
  manifest: { version: string; expires: number } | null;
}>();

type State = 'checking' | 'up' | 'waking' | 'down';
const state = ref<State>('checking');
const ms = ref<number | null>(null);
const checkedAt = ref<Date | null>(null);
const apps = ref<number | null>(null);
const rooms = ref<number | null>(null);
const times = ref<number[]>([]);
const manifest = props.manifest;
const counts = ref<Record<string, number | null>>(Object.fromEntries(props.files.map((f) => [f.name, f.downloads])));
let timer = 0;

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const fill = (s: string, v: Record<string, string>) => s.replace(/\{(\w+)\}/g, (m, k) => v[k] ?? m);
const day = (d: Date) => new Intl.DateTimeFormat(props.lang, { dateStyle: 'medium' }).format(d);
const clock = (d: Date) => new Intl.DateTimeFormat(props.lang, { timeStyle: 'medium' }).format(d);

async function timed(url: string) {
  const t0 = performance.now();
  const res = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(12000) });
  return { res, ms: Math.round(performance.now() - t0) };
}

// The site keeps the service's answer a few seconds (scripts/finish.mjs), so
// many people watching cost the service one question. A kept answer says how
// old it is (Age); its time is when the service answered, and only an answer
// the service gave just now counts as its speed.
function kept(res: Response) {
  const cache = (res.headers.get('x-vercel-cache') || '').toUpperCase();
  const age = Number(res.headers.get('age') || 0);
  return { kept: cache === 'HIT' || cache === 'STALE', age: Number.isFinite(age) && age > 0 ? age : 0 };
}

async function check(fresh = false) {
  if (state.value !== 'up') state.value = 'checking';
  // On the site, /relay/health is the room service's /health passed through
  // by Vercel (same origin, so no CORS question); in dev, the service itself.
  // "Check again" asks the service itself, past the site's few seconds.
  const url = import.meta.env.DEV ? props.relay + '/health' : fresh ? `/relay/health?now=${Date.now()}` : '/relay/health';
  let got: { res: Response; ms: number } | null = null;
  let was = { kept: false, age: 0 };
  try {
    got = await timed(url);
    was = kept(got.res);
    if (got.res.ok) {
      const body = await got.res.json().catch(() => ({}));
      apps.value = num(body.apps) ?? num(body.apps?.online) ?? num(body.apps_online) ?? num(body.online);
      rooms.value = num(body.rooms) ?? num(body.rooms_open);
    }
  } catch {
    got = null;
  }
  checkedAt.value = new Date(Date.now() - was.age * 1000);
  if (!got) { state.value = 'down'; ms.value = null; return; }
  if (got.res.ok) {
    state.value = 'up';
    if (!was.kept) {
      ms.value = got.ms;
      times.value = [...times.value, got.ms].slice(-24);
    }
  } else {
    state.value = got.res.status >= 500 ? 'waking' : 'down';
    ms.value = null;
  }
}

// Download counts change slowly: GitHub is asked at most every ten minutes
// from this browser (the build's numbers show until then), and the answer is
// kept for the next visit.
const COUNTS_KEY = 'dannify-status-counts';
const COUNTS_FOR = 10 * 60 * 1000;

function useCounts(found: Record<string, number>) {
  const next = { ...counts.value };
  for (const [name, n] of Object.entries(found)) if (name in next && typeof n === 'number') next[name] = n;
  counts.value = next;
}

async function refreshCounts() {
  try {
    const saved = JSON.parse(localStorage.getItem(COUNTS_KEY) || 'null');
    if (saved && typeof saved.at === 'number' && Date.now() - saved.at < COUNTS_FOR && saved.counts) {
      useCounts(saved.counts);
      return;
    }
  } catch {
    /* nothing kept, or storage is off: ask */
  }
  try {
    const res = await fetch('https://api.github.com/repos/Riskraptor/Dannify/releases?per_page=10', { headers: { Accept: 'application/vnd.github+json' } });
    if (!res.ok) return;
    const found: Record<string, number> = {};
    for (const r of await res.json()) for (const a of r.assets || []) if (typeof a.download_count === 'number') found[a.name] = a.download_count;
    useCounts(found);
    try {
      localStorage.setItem(COUNTS_KEY, JSON.stringify({ at: Date.now(), counts: found }));
    } catch {
      /* storage full or off: asked again next time */
    }
  } catch {
    /* the build's numbers stay */
  }
}

function tick() {
  if (document.visibilityState === 'visible') check();
}
onMounted(() => {
  check();
  refreshCounts();
  timer = window.setInterval(tick, 30000);
});
onBeforeUnmount(() => clearInterval(timer));

const perPlatform = computed(() => {
  const sums: Record<string, number> = {};
  for (const f of props.files) sums[f.platform] = (sums[f.platform] || 0) + (counts.value[f.name] || 0);
  const max = Math.max(1, ...Object.values(sums));
  return Object.entries(sums)
    .sort((a, b) => b[1] - a[1])
    .map(([p, n]) => ({ name: props.names[p] || p, n, pct: Math.max(2, Math.round((n / max) * 100)) }));
});
const total = computed(() => perPlatform.value.reduce((s, x) => s + x.n, 0));

const spark = computed(() => {
  const v = times.value;
  if (v.length < 2) return null;
  const W = 300, H = 60, max = Math.max(...v) * 1.15, min = 0;
  const pts = v.map((y, i) => [(i / (v.length - 1)) * W, H - ((y - min) / (max - min || 1)) * H]);
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ');
  return { line, area: `${line} L${W} ${H} L0 ${H} Z` };
});
const label = computed(() => ({ checking: props.t.checking, up: props.t.up, waking: props.t.waking, down: props.t.down })[state.value]);
</script>

<template>
  <div class="board">
    <section class="stat wide" aria-live="polite">
      <div class="stat-label">{{ t.relay }} · {{ t.relaySub }}</div>
      <div class="stat-value state" :class="state"><span class="lamp" aria-hidden="true"></span>{{ label }}</div>
      <div class="stat-sub">
        <span v-if="ms !== null">{{ ms }} ms · </span>
        <span v-if="checkedAt">{{ fill(t.checked, { time: clock(checkedAt) }) }}</span>
        <span v-if="state === 'waking' || state === 'down'"> · {{ t.wakeNote }}</span>
      </div>
      <div><button class="btn btn-ghost btn-sm" type="button" @click="check(true)">{{ t.again }}</button></div>
    </section>

    <section class="stat">
      <div class="stat-label">{{ t.apps }}</div>
      <div class="stat-value">{{ apps === null ? '—' : apps.toLocaleString(lang) }}</div>
      <div class="stat-sub">{{ apps === null ? t.notShared : t.relaySub }}</div>
    </section>

    <section class="stat">
      <div class="stat-label">{{ t.rooms }}</div>
      <div class="stat-value">{{ rooms === null ? '—' : rooms.toLocaleString(lang) }}</div>
      <div class="stat-sub">{{ rooms === null ? t.notShared : t.relay }}</div>
    </section>

    <section class="stat">
      <div class="stat-label">{{ t.latest }}</div>
      <div class="stat-value">{{ latest.version }}</div>
      <div class="stat-sub"><a :href="latest.page" rel="noopener">{{ fill(t.published, { date: day(new Date(latest.published)) }) }}</a></div>
    </section>

    <section class="stat">
      <div class="stat-label">{{ t.manifest }}</div>
      <div class="stat-value" style="font-size:26px">{{ manifest ? manifest.version : '—' }}</div>
      <div class="stat-sub">
        {{ manifest ? fill(t.manifestOk, { v: manifest.version, date: day(new Date(manifest.expires * 1000)) }) : t.manifestNone }}
      </div>
    </section>

    <section class="stat wide">
      <div class="stat-label">{{ t.times }}</div>
      <svg v-if="spark" class="spark" viewBox="0 0 300 60" preserveAspectRatio="none" role="img" :aria-label="times.join(' ms, ') + ' ms'">
        <path class="area" :d="spark.area" /><path class="line" :d="spark.line" vector-effect="non-scaling-stroke" />
      </svg>
      <div v-else class="stat-value" aria-hidden="true">—</div>
      <div class="stat-sub">{{ t.auto }}</div>
    </section>

    <section class="stat full">
      <div class="stat-label">{{ t.downloads }} · {{ latest.version }}</div>
      <div class="stat-value">{{ total.toLocaleString(lang) }}</div>
      <ul class="bars">
        <li v-for="p in perPlatform" :key="p.name">
          <span>{{ p.name }}</span>
          <span class="track"><span class="fill" :style="{ width: p.pct + '%' }"></span></span>
          <span class="num">{{ p.n.toLocaleString(lang) }}</span>
        </li>
      </ul>
      <div class="stat-sub">{{ t.downloadsNote }}</div>
    </section>
  </div>
</template>
