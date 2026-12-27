// The home page's big button: the file for the device it is opened on.
import { detect, apkArch } from '../lib/detect';

type F = { url: string; size: string; version: string } | null;

async function run() {
  const get = document.querySelector<HTMLAnchorElement>('[data-hero-get]');
  const json = document.querySelector('script[data-dl]');
  if (!get || !json) return;
  const data = JSON.parse(json.textContent || '{}');
  const d = await detect();
  let f: F = null;
  let name = '';
  if (d.os === 'windows') { f = data.windows; name = data.names.windows; }
  else if (d.os === 'macos') { f = d.arch === 'x86_64' ? data.macIntel : data.macArm; name = data.names.macos; }
  else if (d.os === 'linux') { f = data.linux; name = data.names.linux; }
  else if (d.os === 'android' || d.os === 'tv') { f = apkArch(d) === 'x86_64' ? data.apkX86 : data.apkArm; name = data.names[d.os]; }
  const meta = document.querySelector('[data-hero-meta]');
  if (d.os === 'ios' && meta) meta.textContent = data.ios;
  const chip = document.querySelector(`[data-os="${d.os === 'tv' ? 'tv' : d.os}"]`);
  chip?.classList.add('is-yours');
  if (!f) return;
  get.href = f.url;
  get.querySelector('[data-hero-words]')!.textContent = data.downloadFor.replace('{p}', name);
  if (meta) meta.textContent = data.versionSize.replace('{v}', f.version).replace('{size}', f.size);
}

document.addEventListener('astro:page-load', run);
