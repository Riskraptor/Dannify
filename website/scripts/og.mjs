// Draws the link-preview pictures and the home-screen icon at build time
// (public/og/*.png, public/apple-touch-icon.png), so no picture has to be kept
// in the repository or uploaded by hand. A failure here never stops a build:
// the pages then simply have no preview picture.

import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const font = (w) => readFileSync(join(ROOT, `node_modules/@fontsource/plus-jakarta-sans/files/plus-jakarta-sans-latin-${w}-normal.woff`));
const logo = 'data:image/svg+xml;base64,' + readFileSync(join(ROOT, 'public/favicon.svg')).toString('base64');

const h = (type, style, ...children) => ({ type, props: { style, children: children.length === 1 ? children[0] : children } });
const img = (src, size, style = {}) => ({ type: 'img', props: { src, width: size, height: size, style } });

function card({ eyebrow, title, line, chips }) {
  return h('div', {
    width: '100%', height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'space-between',
    padding: '72px 80px', color: '#fff', fontFamily: 'Jakarta',
    backgroundColor: '#0b0c0d',
    backgroundImage: 'radial-gradient(900px 520px at 85% -10%, rgba(46,226,122,0.38), transparent 70%), radial-gradient(700px 500px at -10% 110%, rgba(18,205,160,0.22), transparent 70%)',
  },
    h('div', { display: 'flex', alignItems: 'center', gap: '22px' },
      img(logo, 76, { borderRadius: '18px' }),
      h('div', { fontSize: 44, fontWeight: 800, letterSpacing: '-1px' }, 'Dannify'),
    ),
    h('div', { display: 'flex', flexDirection: 'column', gap: '18px' },
      h('div', { fontSize: 26, fontWeight: 700, color: '#2ee27a', letterSpacing: '1px' }, eyebrow),
      h('div', { fontSize: 72, fontWeight: 800, lineHeight: 1.05, letterSpacing: '-2.5px', maxWidth: '900px' }, title),
      h('div', { fontSize: 32, fontWeight: 500, color: 'rgba(255,255,255,0.74)', maxWidth: '960px' }, line),
    ),
    h('div', { display: 'flex', gap: '14px' },
      ...chips.map((c) => h('div', {
        display: 'flex', padding: '12px 22px', borderRadius: '999px', fontSize: 24, fontWeight: 700,
        backgroundColor: 'rgba(255,255,255,0.08)', border: '1.5px solid rgba(255,255,255,0.16)', color: 'rgba(255,255,255,0.86)',
      }, c)),
    ),
  );
}

function icon(size) {
  return h('div', { width: '100%', height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: '#07120d' },
    img(logo, Math.round(size * 0.86)));
}

process.on('unhandledRejection', (e) => { console.warn('[og] pictures not drawn:', e && e.message); });

try {
  const { ImageResponse } = await import('@vercel/og');
  const fonts = [
    { name: 'Jakarta', data: font(500), weight: 500, style: 'normal' },
    { name: 'Jakarta', data: font(700), weight: 700, style: 'normal' },
    { name: 'Jakarta', data: font(800), weight: 800, style: 'normal' },
  ];
  const draw = async (element, width, height, to) => {
    const res = new ImageResponse(element, { width, height, fonts });
    mkdirSync(dirname(join(ROOT, to)), { recursive: true });
    writeFileSync(join(ROOT, to), Buffer.from(await res.arrayBuffer()));
    console.log('[og]', to);
  };
  await draw(card({
    eyebrow: 'FREE, WITH NO ADS',
    title: 'Every song. Every screen.',
    line: 'Name the song around you, live radio and podcasts, and listening rooms. Free, with no ads.',
    chips: ['Windows', 'macOS', 'Linux', 'Android', 'TV'],
  }), 1200, 630, 'public/og/site.png');
  await draw(card({
    eyebrow: 'LISTEN TOGETHER',
    title: 'Join my Dannify room.',
    line: 'The same song at the same moment on every device, with live chat.',
    chips: ['Open in Dannify', 'Free', 'No account needed'],
  }), 1200, 630, 'public/og/room.png');
  await draw(icon(180), 180, 180, 'public/apple-touch-icon.png');
  await draw(icon(512), 512, 512, 'public/icon-512.png');
} catch (e) {
  console.warn('[og] pictures not drawn:', e && e.message);
}
