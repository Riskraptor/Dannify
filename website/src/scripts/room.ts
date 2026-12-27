// A room link's page: "Open in Dannify" tries the app; if the page is still
// in front ~1.6 s later, nothing took it, so say so and point at Dannify.
// "Copy the code", and "Get Dannify" with this device's file.
import { detect, apkArch } from '../lib/detect';

function init() {
  const card = document.querySelector<HTMLElement>('[data-room]');
  if (!card || !card.dataset.room) return;
  const hint = card.querySelector<HTMLElement>('[data-hint]');
  const open = card.querySelector<HTMLAnchorElement>('[data-open]');

  open?.addEventListener('click', () => {
    let left = false;
    const away = () => { left = true; };
    window.addEventListener('blur', away, { once: true });
    document.addEventListener('visibilitychange', away, { once: true });
    window.setTimeout(() => {
      window.removeEventListener('blur', away);
      if (!left && document.visibilityState === 'visible' && hint) hint.hidden = false;
    }, 1600);
  });

  const copy = card.querySelector<HTMLButtonElement>('[data-copy-code]');
  copy?.addEventListener('click', async () => {
    const words = copy.querySelector('[data-copy-words]')!;
    const was = words.textContent;
    try { await navigator.clipboard.writeText(copy.dataset.copyCode || ''); } catch { return; }
    words.textContent = copy.dataset.copied || '✓';
    window.setTimeout(() => { words.textContent = was; }, 1800);
  });

  // Get Dannify: this device's own file.
  const get = card.querySelector<HTMLAnchorElement>('[data-room-get]');
  const json = document.querySelector('script[data-dl]');
  if (!get || !json) return;
  const data = JSON.parse(json.textContent || '{}');
  detect().then((d) => {
    const f = d.os === 'windows' ? data.windows
      : d.os === 'macos' ? (d.arch === 'x86_64' ? data.macIntel : data.macArm)
      : d.os === 'linux' ? data.linux
      : d.os === 'android' || d.os === 'tv' ? (apkArch(d) === 'x86_64' ? data.apkX86 : data.apkArm) : null;
    if (!f) return;
    const name = data.names[d.os] || '';
    get.href = f.url;
    get.querySelector('[data-room-get-words]')!.textContent = `${data.downloadFor.replace('{p}', name)} · ${f.size}`;
  });
}

document.addEventListener('astro:page-load', init);
