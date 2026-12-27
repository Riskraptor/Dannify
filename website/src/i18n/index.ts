import en, { type Words } from './en';
import fr from './fr';
import es from './es';
import pt from './pt';
import de from './de';
import sw from './sw';

export const LANGS = ['en', 'fr', 'es', 'pt', 'de', 'sw'] as const;
export type Lang = (typeof LANGS)[number];
export const LANG_NAMES: Record<Lang, string> = {
  en: 'English', fr: 'Français', es: 'Español', pt: 'Português', de: 'Deutsch', sw: 'Kiswahili',
};

type Deep<T> = { [K in keyof T]?: T[K] extends readonly unknown[] ? T[K] : T[K] extends object ? Deep<T[K]> : T[K] };
export type Partial = Deep<Words>;

const OVERLAYS: Record<Lang, Partial> = { en: {}, fr, es, pt, de, sw };

function merge<T>(base: T, over: unknown): T {
  if (!over || typeof over !== 'object' || Array.isArray(over)) return (over ?? base) as T;
  const out: Record<string, unknown> = { ...(base as Record<string, unknown>) };
  for (const [k, v] of Object.entries(over as Record<string, unknown>)) {
    out[k] = v && typeof v === 'object' && !Array.isArray(v) ? merge(out[k], v) : v;
  }
  return out as T;
}

const cache = new Map<Lang, Words>();
export function words(lang: Lang): Words {
  if (!cache.has(lang)) cache.set(lang, merge(en, OVERLAYS[lang]));
  return cache.get(lang)!;
}

export const isLang = (s: unknown): s is Lang => typeof s === 'string' && (LANGS as readonly string[]).includes(s);

/** The address of *path* (always starting with /) in *lang*. */
export function href(lang: Lang, path = '/'): string {
  const p = path.startsWith('/') ? path : '/' + path;
  return lang === 'en' ? p : `/${lang}${p === '/' ? '/' : p}`;
}

/** The same page in another language. Room links (/r/CODE) and the pair
 *  page (/pair/) have one address for every language, so they take ?lang=
 *  instead. */
export function langHref(lang: Lang, path: string): string {
  return path.startsWith('/r/') || path === '/pair/' ? `${path}?lang=${lang}` : href(lang, path);
}

/** The page's path without its language prefix. */
export function unprefixed(pathname: string): string {
  const m = pathname.match(/^\/(fr|es|pt|de|sw)(\/.*)?$/);
  return m ? m[2] || '/' : pathname;
}

/** Fill {name} placeholders. */
export function fmt(text: string, values: Record<string, string | number>): string {
  return text.replace(/\{(\w+)\}/g, (m, k) => (k in values ? String(values[k]) : m));
}

/** The best language for an Accept-Language header (or a ?lang= value). */
export function pick(header: string | null | undefined, wanted?: string | null): Lang {
  if (isLang(wanted)) return wanted;
  for (const part of String(header || '').split(',')) {
    const code = part.trim().slice(0, 2).toLowerCase();
    if (isLang(code)) return code;
  }
  return 'en';
}
