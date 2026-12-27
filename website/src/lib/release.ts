// The newest release, as scripts/prepare.mjs wrote it at build time.
import data from '../data/release.json';
import relay from '../data/relay.json';

export type File = {
  platform: string;
  arch: string;
  name: string;
  size: number;
  /** The mirror on this site when it has the file, else GitHub. */
  url: string;
  /** The same file on GitHub. */
  github: string;
  version: string;
  sha256: string | null;
  sig: string | null;
  downloads: number | null;
};

export const release = data as {
  version: string;
  published: string;
  page: string;
  releases: string;
  key: string;
  files: File[];
  built: string;
};

export const SITE = 'https://dannify-app.vercel.app';
export const HOST = 'dannify-app.vercel.app';
export const ISSUES = 'https://github.com/Riskraptor/Dannify/issues';
export const SPONSOR = 'https://github.com/sponsors/Riskraptor';
// The room service the apps use now (scripts/relay.mjs reads it from the
// signed live settings at every build).
export const RELAY: string = relay.url;
export const PACKAGE = 'app.dannify';

export const mb = (bytes: number) => (bytes > 0 ? `${Math.round(bytes / 1048576)} MB` : '');

const NEWS = '5.2.0';
const atLeast = (a: string, b: string) => {
  const pa = a.split(/[.-]/).map(Number), pb = b.split(/[.-]/).map(Number);
  for (let i = 0; i < 3; i++) if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0);
  return true;
};
/** The version the home page's "what's new" is about. Until the newest
 *  release reaches it, the page says it is coming rather than here. */
export const news = { version: NEWS, short: NEWS.replace(/\.0$/, ''), out: atLeast(release.version, NEWS) };

export function file(platform: string, arch?: string): File | undefined {
  return release.files.find((f) => f.platform === platform && (!arch || f.arch === arch));
}

/** What the download picker needs, small enough to hand to the browser. */
export const picks = {
  version: release.version,
  windows: file('windows'),
  macArm: file('macos', 'arm64'),
  macIntel: file('macos', 'x64'),
  linux: file('linux'),
  apkArm: file('android', 'arm64'),
  apkX86: file('android', 'x86_64'),
};
export type Picks = typeof picks;
