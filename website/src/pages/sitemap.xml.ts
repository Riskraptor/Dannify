import { LANGS, href } from '../i18n';
import { SITE } from '../lib/release';

const PAGES = ['/', '/download/', '/android/', '/rooms/', '/help/', '/status/'];

export function GET() {
  const urls = PAGES.flatMap((p) => LANGS.map((l) => {
    const alts = LANGS.map((a) => `<xhtml:link rel="alternate" hreflang="${a}" href="${SITE}${href(a, p)}"/>`).join('');
    return `<url><loc>${SITE}${href(l, p)}</loc>${alts}</url>`;
  }));
  const body = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">${urls.join('')}</urlset>\n`;
  return new Response(body, { headers: { 'Content-Type': 'application/xml; charset=utf-8' } });
}
